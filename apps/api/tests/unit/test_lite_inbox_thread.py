"""Spec 030 — el hilo de una conversación (Requisito 8).

``GET /console/lite/inbox/conversations/{id}`` y ``…/messages``. Lo que fija
este archivo:

- mensajes y eventos van intercalados en el orden en que pasaron, y se
  pagina hacia atrás sin repetir;
- de un archivo llegan su tipo, su nombre y su transcripción —nunca la clave
  de almacenamiento—, y se descarga por su ruta;
- un envío fallido dice que falló y por qué;
- una conversación de otro cliente o del Playground no existe.
"""

from __future__ import annotations

import copy
import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import sqlalchemy as sa

from nexus_api.db.models import (
    Conversation,
    ConversationEvent,
    Message,
    MessageDirection,
    MessageStatus,
)
from tests.conftest import make_inbox

pytestmark = pytest.mark.asyncio

BASE = "/console/lite/inbox/conversations"


async def _first_message_at(db_session, conversation_id) -> datetime:
    return (
        await db_session.execute(
            sa.select(sa.func.min(Message.created_at)).where(
                Message.conversation_id == conversation_id
            )
        )
    ).scalar_one()


async def test_messages_and_events_interleave_in_order(client, db_session, console_world) -> None:
    w = console_world["a"]
    inbox = await make_inbox(db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"])
    c0 = inbox["conversations"][0]
    at = await _first_message_at(db_session, c0)
    db_session.add(
        ConversationEvent(
            tenant_id=w["tenant_id"],
            conversation_id=c0,
            kind="escalated",
            actor="agent",
            payload={"reason": "Pide un reembolso", "customer_summary": "Cliente habitual"},
            created_at=at + timedelta(seconds=2),
        )
    )
    await db_session.commit()

    r = await client.get(f"{BASE}/{c0}/messages", headers=inbox["headers"]())
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    assert [(i["type"], i["direction"] or i["kind"]) for i in items] == [
        ("message", "inbound"),
        ("event", "escalated"),
        ("message", "outbound"),
    ]
    assert items[0]["author"]["kind"] == "contact"
    assert items[1]["detail"] == "Pide un reembolso"
    assert items[1]["author"]["kind"] == "agent"
    assert items[2]["author"]["kind"] == "agent"
    assert items[2]["delivery"] == "sent"
    assert r.json()["next_before"] is None

    detail = (await client.get(f"{BASE}/{c0}", headers=inbox["headers"]())).json()
    assert detail["summary"] == "Cliente habitual"
    assert detail["activity"][0]["kind"] == "escalated"


async def test_pages_backwards_without_repeats(client, db_session, console_world) -> None:
    w = console_world["a"]
    inbox = await make_inbox(db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"])
    c0 = inbox["conversations"][0]
    at = await _first_message_at(db_session, c0)
    for i in range(3):
        db_session.add(
            Message(
                tenant_id=w["tenant_id"],
                conversation_id=c0,
                direction=MessageDirection.INBOUND,
                status=MessageStatus.DELIVERED,
                content=f"seguimiento {i}",
                created_at=at + timedelta(seconds=10 + i),
            )
        )
    await db_session.commit()

    seen: list[str] = []
    before: str | None = None
    for _ in range(6):
        params = {"limit": "2", **({"before": before} if before else {})}
        body = (
            await client.get(f"{BASE}/{c0}/messages", headers=inbox["headers"](), params=params)
        ).json()
        # Cada página sale en orden y va antes que la anterior.
        seen = [i["id"] for i in body["items"]] + seen
        before = body["next_before"]
        if before is None:
            break
    assert len(seen) == len(set(seen)) == 5
    texts = [
        i["text"]
        for i in (await client.get(f"{BASE}/{c0}/messages", headers=inbox["headers"]())).json()[
            "items"
        ]
    ]
    assert texts[-3:] == ["seguimiento 0", "seguimiento 1", "seguimiento 2"]


async def test_files_say_what_they_are_and_never_where_they_live(
    client, db_session, console_world
) -> None:
    w = console_world["a"]
    inbox = await make_inbox(db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"])
    c0 = inbox["conversations"][0]
    at = await _first_message_at(db_session, c0)
    key = f"tenants/{w['tenant_id']}/inbound/secreto-s3.jpg"
    db_session.add_all(
        [
            Message(
                tenant_id=w["tenant_id"],
                conversation_id=c0,
                direction=MessageDirection.INBOUND,
                status=MessageStatus.DELIVERED,
                content="",
                media_kind="image",
                media_s3_key=key,
                media_mime="image/jpeg",
                media_filename="foto.jpg",
                created_at=at + timedelta(seconds=20),
            ),
            Message(
                tenant_id=w["tenant_id"],
                conversation_id=c0,
                direction=MessageDirection.INBOUND,
                status=MessageStatus.DELIVERED,
                content="",
                media_kind="audio",
                media_s3_key=key.replace(".jpg", ".ogg"),
                media_mime="audio/ogg",
                media_transcript="Quería saber si abren el sábado",
                created_at=at + timedelta(seconds=21),
            ),
        ]
    )
    await db_session.commit()

    r = await client.get(f"{BASE}/{c0}/messages", headers=inbox["headers"]())
    assert "secreto-s3" not in r.text
    assert "s3" not in r.text.lower()
    image, audio = r.json()["items"][-2:]
    # Spec 103 (5.2): solo se añaden campos.
    assert image["media"] == {
        "kind": "image",
        "filename": "foto.jpg",
        "transcript": None,
        "mime": "image/jpeg",
        "size_bytes": None,
        "stored": True,
    }
    assert audio["media"]["transcript"] == "Quería saber si abren el sábado"


async def test_a_failed_send_says_why(client, db_session, console_world) -> None:
    w = console_world["a"]
    inbox = await make_inbox(db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"])
    c0 = inbox["conversations"][0]
    await db_session.execute(
        sa.update(Message)
        .where(Message.conversation_id == c0, Message.direction == MessageDirection.OUTBOUND)
        .values(status=MessageStatus.FAILED, last_error="Fuera de la ventana de 24 h")
    )
    await db_session.commit()
    items = (await client.get(f"{BASE}/{c0}/messages", headers=inbox["headers"]())).json()["items"]
    out = next(i for i in items if i["direction"] == "outbound")
    assert out["delivery"] == "failed"
    assert out["failure_reason"] == "Fuera de la ventana de 24 h"
    inbound = next(i for i in items if i["direction"] == "inbound")
    assert inbound["delivery"] is None


async def test_detail_tells_the_window_and_the_channel(client, db_session, console_world) -> None:
    w = console_world["a"]
    inbox = await make_inbox(db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"])
    c0, c1 = inbox["conversations"]
    await db_session.execute(
        sa.update(Conversation)
        .where(Conversation.id == c1)
        .values(last_inbound_at=datetime.now(UTC) - timedelta(hours=25))
    )
    await db_session.commit()

    open_ = (await client.get(f"{BASE}/{c0}", headers=inbox["headers"]())).json()
    assert open_["window"]["open"] is True
    assert open_["channel"] == {"kind": "whatsapp", "connected": True}
    assert open_["state"] == "agent"
    assert open_["summary"] is None
    assert open_["waiting_reason"] is None
    assert open_["contact"]["conversations"] == 1
    closed = (await client.get(f"{BASE}/{c1}", headers=inbox["headers"]())).json()
    assert closed["window"]["open"] is False


async def test_another_clients_or_playground_conversation_does_not_exist(
    client, db_session, console_world
) -> None:
    a, b = console_world["a"], console_world["b"]
    mine = await make_inbox(db_session, partner_id=a["partner_id"], tenant_id=a["tenant_id"])
    theirs = await make_inbox(db_session, partner_id=b["partner_id"], tenant_id=b["tenant_id"])
    foreign = theirs["conversations"][0]
    for path in (f"{BASE}/{foreign}", f"{BASE}/{foreign}/messages"):
        assert (await client.get(path, headers=mine["headers"]())).status_code == 404
    assert (
        await client.post(f"{BASE}/{foreign}/read", headers=mine["headers"]())
    ).status_code == 404
    pg = mine["playground_conversation"]
    assert (await client.get(f"{BASE}/{pg}", headers=mine["headers"]())).status_code == 404


# ── Spec 103: cada mensaje como lo que es (T003) ──────────────────────────────


def _msg(w, conv, at, seconds: int, **kw) -> Message:
    direction = kw.pop("direction", MessageDirection.INBOUND)
    return Message(
        tenant_id=w["tenant_id"],
        conversation_id=conv,
        direction=direction,
        status=MessageStatus.DELIVERED
        if direction == MessageDirection.INBOUND
        else MessageStatus.SENT,
        created_at=at + timedelta(seconds=seconds),
        **kw,
    )


async def _thread(client, inbox, conv) -> list[dict]:
    r = await client.get(f"{BASE}/{conv}/messages", headers=inbox["headers"]())
    assert r.status_code == 200, r.text
    assert "[" not in "".join(i["text"] or "" for i in r.json()["items"])
    return r.json()["items"]


async def test_each_message_says_its_format_and_reads_without_marks(
    client, db_session, console_world
) -> None:
    w = console_world["a"]
    inbox = await make_inbox(db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"])
    c0 = inbox["conversations"][0]
    at = await _first_message_at(db_session, c0)
    db_session.add_all(
        [
            _msg(
                w,
                c0,
                at,
                20,
                content="[media:image]así lo quiero",
                kind="image",
                media_kind="image",
                media_s3_key="k1",
                media_mime="image/jpeg",
                media_size_bytes=2048,
            ),
            _msg(
                w,
                c0,
                at,
                21,
                content="[location:lat=10.492600,lon=-66.852800]Casa",
                kind="location",
                details={"lat": 10.4926, "lon": -66.8528, "name": "Casa", "address": None},
            ),
            # Una fila de antes de la 102: sin columnas.
            _msg(w, c0, at, 22, content="[unsupported:unsupported]"),
            _msg(
                w,
                c0,
                at,
                23,
                direction=MessageDirection.OUTBOUND,
                content="[image]",
                actor_kind="agent",
                media_kind="image",
                media_s3_key=None,
                media_mime="image/png",
            ),
        ]
    )
    await db_session.commit()

    items = await _thread(client, inbox, c0)
    first_in, first_out, image, location, legacy, agent_file = items
    assert (first_in["format"], first_out["format"]) == ("text", "text")
    assert first_in["text"] == "Hola, soy el contacto 0"
    # Texto y adjunto: los dos (1.3).
    assert (image["format"], image["text"]) == ("image", "así lo quiero")
    assert image["media"]["stored"] is True
    assert image["media"]["size_bytes"] == 2048
    assert location["format"] == "location"
    assert location["text"] == "Ubicación: Casa"
    assert location["details"]["map_url"].startswith("https://www.google.com/maps/search/")
    assert "lat" not in location["details"]
    assert (legacy["format"], legacy["details"]) == (
        "unsupported",
        {"what": "Mensaje no compatible"},
    )
    # Un archivo del agente sin pie: sin texto debajo (2.3), y sin archivo guardado.
    assert (agent_file["format"], agent_file["text"]) == ("image", None)
    assert agent_file["media"]["stored"] is False
    for item in items:
        assert item["quote"] is None
        assert item["reactions"] == []
        assert item["edited"] is False and item["deleted"] is False


async def test_reactions_sit_on_their_message(client, db_session, console_world) -> None:
    w = console_world["a"]
    inbox = await make_inbox(db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"])
    c0 = inbox["conversations"][0]
    at = await _first_message_at(db_session, c0)
    db_session.add_all(
        [
            _msg(w, c0, at, 20, content="¿Hay hueco el lunes?", provider_message_id="wamid.T1"),
            _msg(w, c0, at, 21, content="otro", provider_message_id="wamid.T2"),
            # El contacto cambia de ❤ a 👍: manda la última.
            _msg(
                w,
                c0,
                at,
                22,
                content="[reaction:❤:on=wamid.T1]",
                kind="reaction",
                reaction_emoji="❤",
                reaction_target_wamid="wamid.T1",
                no_reply_reason="reaction",
            ),
            _msg(
                w,
                c0,
                at,
                23,
                content="[reaction:👍:on=wamid.T1]",
                kind="reaction",
                reaction_emoji="👍",
                reaction_target_wamid="wamid.T1",
            ),
            # El agente también reacciona.
            _msg(
                w,
                c0,
                at,
                24,
                direction=MessageDirection.OUTBOUND,
                actor_kind="agent",
                content="[reaction:🙏:on=wamid.T1]",
                reaction_emoji="🙏",
                reaction_target_wamid="wamid.T1",
            ),
            # Una reacción que se quitó no sale (fila de antes: sin columnas de la 102).
            _msg(
                w,
                c0,
                at,
                25,
                content="[reaction:😂:on=wamid.T2]",
                reaction_emoji="😂",
                reaction_target_wamid="wamid.T2",
            ),
            _msg(
                w,
                c0,
                at,
                26,
                content="[reaction:(removed):on=wamid.T2]",
                reaction_emoji="",
                reaction_target_wamid="wamid.T2",
            ),
        ]
    )
    await db_session.commit()

    # Una página corta: la reacción vive en otra página y aun así va sobre su mensaje.
    r = await client.get(
        f"{BASE}/{c0}/messages", headers=inbox["headers"](), params={"limit": "100"}
    )
    items = r.json()["items"]
    target = next(i for i in items if i["text"] == "¿Hay hueco el lunes?")
    assert sorted((x["emoji"], x["author"]["kind"]) for x in target["reactions"]) == [
        ("👍", "contact"),
        ("🙏", "agent"),
    ]
    other = next(i for i in items if i["text"] == "otro")
    assert other["reactions"] == []
    # Las filas de reacción siguen en el hilo, legibles, para la app 1.3.1 (5.2).
    rows = [i for i in items if i["format"] == "reaction"]
    assert [i["text"] for i in rows] == [
        "Reaccionó ❤ a un mensaje",
        "Reaccionó 👍 a un mensaje",
        "Reaccionó 🙏 a un mensaje",
        "Reaccionó 😂 a un mensaje",
        "Quitó su reacción a un mensaje",
    ]
    assert rows[0]["no_reply_reason"] == "reaction"
    assert "wamid" not in r.text

    # Las reacciones que mandan (👍 y 🙏) caen en otra página que su mensaje.
    page = await client.get(
        f"{BASE}/{c0}/messages", headers=inbox["headers"](), params={"limit": "4"}
    )
    assert [i["format"] for i in page.json()["items"]] == ["reaction"] * 4
    older = await client.get(
        f"{BASE}/{c0}/messages",
        headers=inbox["headers"](),
        params={"limit": "3", "before": page.json()["next_before"]},
    )
    older_items = older.json()["items"]
    assert [i["text"] for i in older_items][:2] == ["¿Hay hueco el lunes?", "otro"]
    assert {x["emoji"] for x in older_items[0]["reactions"]} == {"👍", "🙏"}


async def test_a_reply_shows_what_it_quotes(client, db_session, console_world) -> None:
    w = console_world["a"]
    inbox = await make_inbox(db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"])
    c0 = inbox["conversations"][0]
    at = await _first_message_at(db_session, c0)
    now = datetime.now(UTC)
    db_session.add_all(
        [
            _msg(
                w,
                c0,
                at,
                20,
                direction=MessageDirection.OUTBOUND,
                actor_kind="agent",
                content="Tenemos el lunes a las 10:00",
                provider_message_id="wamid.A1",
            ),
            _msg(
                w,
                c0,
                at,
                21,
                content="",
                kind="text",
                provider_message_id="wamid.GONE",
                deleted_at=now,
            ),
            _msg(w, c0, at, 22, content="sí, esa", context_message_id="wamid.A1"),
            _msg(w, c0, at, 23, content="¿y esto?", context_message_id="wamid.GONE"),
            _msg(w, c0, at, 24, content="¿y aquello?", context_message_id="wamid.NUNCA"),
        ]
    )
    await db_session.commit()

    items = await _thread(client, inbox, c0)
    by_text = {i["text"]: i for i in items}
    assert by_text["sí, esa"]["quote"] == {
        "text": "Tenemos el lunes a las 10:00",
        "author": {"kind": "agent", "name": None, "is_me": False},
        "missing": False,
        "deleted": False,
    }
    # El citado está borrado: se dice, sin su texto.
    deleted_quote = by_text["¿y esto?"]["quote"]
    assert deleted_quote["deleted"] is True and deleted_quote["text"] is None
    assert by_text["¿y aquello?"]["quote"]["missing"] is True
    gone = next(i for i in items if i["deleted"])
    # Sin texto: cada cliente pone su propia frase con ``unsent``/``deleted``, y la
    # app ya instalada la pondría dos veces (spec 030, `bubble.tsx`).
    assert gone["text"] is None
    assert gone["unsent"] is True


async def test_reasons_edits_and_deletes_come_through(client, db_session, console_world) -> None:
    w = console_world["a"]
    inbox = await make_inbox(db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"])
    c0 = inbox["conversations"][0]
    at = await _first_message_at(db_session, c0)
    now = datetime.now(UTC)
    db_session.add_all(
        [
            _msg(
                w,
                c0,
                at,
                20,
                content="hola, ¿abren el domingo?",
                kind="text",
                edited_at=now,
                previous_content="hola, ¿abren el sábado?",
            ),
            _msg(
                w,
                c0,
                at,
                21,
                content="",
                kind="edit",
                no_reply_reason="edit",
                details={"target_provider_id": "m_1", "has_target": True},
            ),
            _msg(w, c0, at, 22, content="gracias, adiós", no_reply_reason="closing"),
            _msg(w, c0, at, 23, content="ok", no_reply_reason="paused"),
            # Un borrado de antes (Instagram): la marca ``unsent``.
            _msg(w, c0, at, 24, content="", interactive_payload={"unsent": True}),
        ]
    )
    await db_session.commit()

    items = (await _thread(client, inbox, c0))[2:]
    edited, change, closing, paused, unsent = items
    assert edited["edited"] is True and edited["text"] == "hola, ¿abren el domingo?"
    assert "sábado" not in str(items)
    assert (change["format"], change["text"], change["no_reply_reason"]) == (
        "edit",
        "El cliente editó un mensaje",
        "edit",
    )
    assert change["details"] is None
    assert closing["no_reply_reason"] == "closing"
    assert paused["no_reply_reason"] == "paused"
    assert unsent["deleted"] is True and unsent["unsent"] is True
    assert unsent["text"] is None


# ── Spec 103 (6.1, D8): la historia sin copia ────────────────────────────────

_KINDS_102 = Path(__file__).resolve().parents[3] / "channels/tests/fixtures/kinds_102"
_SOCIAL: dict[str, Any] = json.loads((_KINDS_102 / "meta_social.json").read_text())
_LOOKASIDE = "https://lookaside.fbsbx.com/ig_messaging_cdn/?asset_id="


def _from_adapter(name: str, url: str | None = None, said: str | None = None) -> dict[str, Any]:
    """Las columnas que guarda el camino de verdad para un evento de ``kinds_102``:
    el adaptador, ``_render_content`` del webhook y los ``details`` por el stream."""
    from nexus_channels.message_kinds import details_from_stream, details_to_stream
    from nexus_channels.meta_social.webhook_adapter import iter_events

    from nexus_api.api.webhooks.meta_social import _render_content

    case = copy.deepcopy(_SOCIAL[name])
    message = case["message"]
    if url is not None:
        if "reply_to" in message:
            message["reply_to"]["story"]["url"] = url
        else:
            message["attachments"][0]["payload"]["url"] = url
    if said is not None:
        message["text"] = said
    payload = {"object": "instagram", "entry": [{"id": "IGACC1", "messaging": [case]}]}
    (event,) = iter_events(payload)
    inbound = event.inbound
    return {
        "content": _render_content(inbound),
        "kind": inbound.kind.value,
        "details": details_from_stream(details_to_stream(inbound.details)),
    }


async def test_a_story_without_its_copy_says_the_file_could_not_be_downloaded(
    client, db_session, console_world
) -> None:
    """La copia de una historia que no se pudo descargar (o de antes de guardarla):
    ``media`` con ``stored=false`` y ``kind="document"``, el tipo que la 1.3.1 ya
    pinta sin pedir nada al abrir el hilo. La marca es ``details.url``, la misma
    regla con la que el adaptador ofrece la copia: ``https`` y un host de Meta."""
    w = console_world["a"]
    inbox = await make_inbox(db_session, partner_id=w["partner_id"], tenant_id=w["tenant_id"])
    c0 = inbox["conversations"][0]
    at = await _first_message_at(db_session, c0)
    erased = {"content": "[borrado]", "kind": "story", "details": None}
    rows: dict[str, dict[str, Any]] = {
        "mention": _from_adapter("story_mention"),
        "reply": _from_adapter("story_reply"),
        "kept": {
            **_from_adapter("story_mention", url=f"{_LOOKASIDE}kept"),
            "media_kind": "image",
            "media_s3_key": "tenant/story.jpg",
            "media_mime": "image/jpeg",
            "media_size_bytes": 4096,
        },
        # Lo que el adaptador nunca ofrece para descargar (T008a).
        "outside": _from_adapter("story_mention", url="https://evil.example.com/story.jpg"),
        "plain_http": _from_adapter(
            "story_reply", url="http://lookaside.fbsbx.com/ig_messaging_cdn/?asset_id=1"
        ),
        "suffix_trick": _from_adapter(
            "story_mention", url="https://lookaside.fbsbx.com.evil.example/x"
        ),
        "userinfo": _from_adapter(
            "story_mention", url="https://scontent.cdninstagram.com@evil.example/x.jpg"
        ),
        # El cliente la borró: no queda nada que enseñar.
        "unsent": {**_from_adapter("story_mention"), "interactive_payload": {"unsent": True}},
        # La retención de Instagram (049, 5.3) vacía el texto y los datos.
        "erased": erased,
        # De antes de la 102: sin tipo ni datos.
        "legacy": {"content": "[unsupported:story_mention]"},
        # Una publicación compartida desde un host de Meta no es una historia.
        "shared": _from_adapter("share", url=f"{_LOOKASIDE}post"),
    }
    ids = {name: uuid.uuid4() for name in rows}
    db_session.add_all(
        [
            _msg(w, c0, at, 20 + i, id=ids[name], **cols)
            for i, (name, cols) in enumerate(rows.items())
        ]
    )
    await db_session.commit()

    by_id = {i["id"]: i for i in await _thread(client, inbox, c0)}
    item = {name: by_id[str(ids[name])] for name in rows}

    for name in ("mention", "reply"):
        assert item[name]["format"] == "story"
        assert item[name]["media"] == {
            "kind": "document",
            "filename": None,
            "transcript": None,
            "mime": None,
            "size_bytes": None,
            "stored": False,
        }, name
    # El texto y los datos de la 102 no cambian: la tarjeta y lo que dijo el cliente.
    assert item["mention"]["text"] == "Te mencionó en una historia"
    assert item["reply"]["text"] == "¡qué lindo!"
    assert item["mention"]["details"]["relation"] == "mention"
    # Con copia, la de siempre.
    assert item["kept"]["media"]["kind"] == "image"
    assert item["kept"]["media"]["stored"] is True
    for name in (
        "outside",
        "plain_http",
        "suffix_trick",
        "userinfo",
        "unsent",
        "erased",
        "legacy",
        "shared",
    ):
        assert item[name]["media"] is None, name
