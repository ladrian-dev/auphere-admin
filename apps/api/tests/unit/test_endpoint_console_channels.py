"""Functional tests of the console ``channels`` lane (CP-17..CP-19).

Isolation (opaque 404 across partners, no tenant ids, no bodies) is
pinned structurally in ``tests/isolation/test_console_scope.py``. Here:

- overview + channel quota (``partners.max_channels_per_client``): the
  409 fires BEFORE Meta is called and leaves nothing behind;
- signup happy path with the orchestrator stubbed;
- roles: the routing refusal rule surfaces as ``roles_required`` and the
  PATCH writes ``config.role`` + audit;
- templates: Meta list stubbed, ``whatsapp_template_status.reason`` shows
  up as ``rejection_reason`` with a ``suggested_action``;
- diagnostics: composed rows without credentials are red, never 500;
  ``compose_rows`` unit-tested with fixtures.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

import pytest
import respx
import sqlalchemy as sa
from nexus_channels.whatsapp_meta.credentials import MetaCredentials
from nexus_channels.whatsapp_meta.exceptions import MetaAPIError, MetaTransientError
from nexus_channels.whatsapp_meta.meta_client import META_GRAPH_BASE_URL
from nexus_channels.whatsapp_meta.signup import SignupResult

from nexus_api.api.console import channels as ch_router
from nexus_api.api.console import diagnostics as diag
from nexus_api.api.console import templates as tpl_router
from nexus_api.api.console import whatsapp as wa_router
from nexus_api.config import get_settings
from nexus_api.db.models import (
    AuditLog,
    Channel,
    ChannelStatus,
    ChannelType,
    TenantCredentials,
)
from nexus_api.db.models.conversation import WhatsAppTemplateStatus
from nexus_api.services.meta_signup_service import SignupServiceResult
from nexus_api.services.whatsapp_templates import TemplateOut


def _channel(tenant_id: uuid.UUID, *, role: str | None = None, **cfg: object) -> Channel:
    config: dict[str, object] = {"phone_number_id": "PN", **cfg}
    if role:
        config["role"] = role
    return Channel(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        type=ChannelType.WHATSAPP,
        provider="meta",
        provider_identifier=f"+3460000{uuid.uuid4().int % 10000:04d}",
        config=config,
        status=ChannelStatus.ACTIVE,
    )


async def _seed_creds(db_session, tenant_id: uuid.UUID, *, waba_id: str = "WABA_C") -> None:
    creds = MetaCredentials(
        bisuat="EAA-console",
        waba_id=waba_id,
        phone_number_id="PN_C",
        business_id="BIZ_C",
        display_phone_number="+34600000001",
        verify_token="v" * 32,
    )
    async with db_session.begin():
        await db_session.execute(
            sa.text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant_id)}
        )
        await db_session.execute(sa.text("SET LOCAL ROLE nexus_app"))
        db_session.add(
            TenantCredentials(
                tenant_id=tenant_id,
                integration="meta_whatsapp",
                encrypted_payload=creds.to_payload(),
                needs_reauth=False,
            )
        )


# ── overview + quota ───────────────────────────────────────────────────


async def test_overview_empty_client(client, console_world) -> None:
    a = console_world["a"]
    r = await client.get(f"/console/clients/{a['ref']}/channels/overview", headers=a["headers"]())
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["channels"] == []
    assert body["used_channels"] == 0
    assert body["max_channels"] == 2
    assert body["can_connect"] is True
    assert body["roles_required"] is False
    assert body["meta_connected"] is False


async def test_signup_quota_409_before_meta_and_no_side_effects(
    client, console_world, db_session, monkeypatch
) -> None:
    a = console_world["a"]
    db_session.add(_channel(a["tenant_id"]))
    db_session.add(_channel(a["tenant_id"]))
    await db_session.commit()

    async def _boom(**_kw):
        raise AssertionError("complete_meta_signup must not be called when quota is full")

    monkeypatch.setattr(wa_router, "complete_meta_signup", _boom)
    audit_before = await db_session.scalar(sa.select(sa.func.count()).select_from(AuditLog))
    r = await client.post(
        f"/console/clients/{a['ref']}/channels/whatsapp/signup",
        headers=a["headers"](),
        json={"code": "abc", "waba_id": "W1", "mode": "cloud_api"},
    )
    assert r.status_code == 409, r.text
    assert "2 of 2" in r.json()["detail"]
    audit_after = await db_session.scalar(sa.select(sa.func.count()).select_from(AuditLog))
    assert audit_after == audit_before
    channels = await db_session.scalar(sa.select(sa.func.count()).select_from(Channel))
    assert channels == 2

    ov = await client.get(f"/console/clients/{a['ref']}/channels/overview", headers=a["headers"]())
    assert ov.json()["can_connect"] is False
    assert ov.json()["used_channels"] == 2


async def test_signup_happy_path_uses_shared_orchestrator(
    client, console_world, monkeypatch
) -> None:
    a = console_world["a"]
    seen: dict[str, object] = {}
    channel_id = uuid.uuid4()

    async def _fake(**kw):
        seen.update(kw)
        return SignupServiceResult(
            result=SignupResult(
                channel_id=channel_id,
                waba_id=kw["payload"].waba_id,
                phone_number_id="PN",
                display_phone_number="+34600000009",
                mode=kw["payload"].mode,
                bisuat_expires_at=None,
            ),
            audit_log_id=uuid.uuid4(),
        )

    monkeypatch.setattr(wa_router, "complete_meta_signup", _fake)
    r = await client.post(
        f"/console/clients/{a['ref']}/channels/whatsapp/signup",
        headers=a["headers"](),
        json={"code": "abc", "waba_id": "W1", "phone_number_id": "PN", "mode": "coexistence"},
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["status"] == "connected"
    assert body["channel_id"] == str(channel_id)
    assert body["display_phone_number"] == "+34600000009"
    assert body["max_channels"] == 2
    assert "tenant_id" not in body
    # The orchestrator got the SCOPED tenant and the console actor.
    assert seen["tenant_id"] == a["tenant_id"]
    assert seen["audit_action"] == "console.channel.connect"
    assert "@" in str(seen["actor"]) or str(seen["actor"])


async def test_signup_requires_channels_write(client, console_world, db_session) -> None:
    from tests.conftest import add_console_member

    a = console_world["a"]
    analyst = await add_console_member(db_session, partner_id=a["partner_id"], role="analyst")
    r = await client.post(
        f"/console/clients/{a['ref']}/channels/whatsapp/signup",
        headers=analyst["headers"](),
        json={"code": "abc", "waba_id": "W1"},
    )
    assert r.status_code == 403


# ── roles ──────────────────────────────────────────────────────────────


async def test_roles_required_and_patch_role_writes_config_and_audit(
    client, console_world, db_session
) -> None:
    a, b = console_world["a"], console_world["b"]
    c1, c2 = _channel(a["tenant_id"]), _channel(a["tenant_id"])
    other = _channel(b["tenant_id"])
    db_session.add_all([c1, c2, other])
    await db_session.commit()

    ov = await client.get(f"/console/clients/{a['ref']}/channels/overview", headers=a["headers"]())
    assert ov.json()["roles_required"] is True

    r = await client.patch(
        f"/console/clients/{a['ref']}/channels/{c1.id}/role",
        headers=a["headers"](),
        json={"role": "agent"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["role"] == "agent"
    r = await client.patch(
        f"/console/clients/{a['ref']}/channels/{c2.id}/role",
        headers=a["headers"](),
        json={"role": "notifications"},
    )
    assert r.status_code == 200, r.text
    ov = await client.get(f"/console/clients/{a['ref']}/channels/overview", headers=a["headers"]())
    assert ov.json()["roles_required"] is False
    roles = {c["id"]: c["role"] for c in ov.json()["channels"]}
    assert roles == {str(c1.id): "agent", str(c2.id): "notifications"}

    cfg = await db_session.scalar(sa.select(Channel.config).where(Channel.id == c1.id))
    assert cfg is not None and cfg["role"] == "agent"
    assert cfg["phone_number_id"] == "PN"  # untouched
    audit = (
        (
            await db_session.execute(
                sa.select(AuditLog).where(AuditLog.action == "console.channel.role")
            )
        )
        .scalars()
        .all()
    )
    assert len(audit) == 2
    assert audit[0].tenant_id == a["tenant_id"]

    # Clearing the role.
    r = await client.patch(
        f"/console/clients/{a['ref']}/channels/{c2.id}/role",
        headers=a["headers"](),
        json={"role": None},
    )
    assert r.status_code == 200 and r.json()["role"] is None
    # Bad role → 422; someone else's channel → 404 (RLS).
    r = await client.patch(
        f"/console/clients/{a['ref']}/channels/{c2.id}/role",
        headers=a["headers"](),
        json={"role": "sales"},
    )
    assert r.status_code == 422
    r = await client.patch(
        f"/console/clients/{a['ref']}/channels/{other.id}/role",
        headers=a["headers"](),
        json={"role": "agent"},
    )
    assert r.status_code == 404


async def test_overview_lifts_only_descriptive_config_keys(
    client, console_world, db_session
) -> None:
    a = console_world["a"]
    db_session.add(
        _channel(
            a["tenant_id"],
            quality_rating="GREEN",
            messaging_tier="TIER_1K",
            verified_name="Demo",
            waba_id="W-SECRET",
            access_token="SECRET",
        )
    )
    await db_session.commit()
    r = await client.get(f"/console/clients/{a['ref']}/channels/overview", headers=a["headers"]())
    ch = r.json()["channels"][0]
    assert ch["quality_rating"] == "GREEN"
    assert ch["messaging_tier"] == "TIER_1K"
    assert ch["verified_name"] == "Demo"
    assert "config" not in ch
    assert "SECRET" not in r.text
    assert "PN" not in r.text.split('"provider_identifier"')[0]


# ── templates ──────────────────────────────────────────────────────────


async def test_templates_409_without_meta_credentials(client, console_world) -> None:
    a = console_world["a"]
    r = await client.get(
        f"/console/clients/{a['ref']}/channels/whatsapp/templates", headers=a["headers"]()
    )
    assert r.status_code == 409, r.text
    r = await client.post(
        f"/console/clients/{a['ref']}/channels/whatsapp/templates",
        headers=a["headers"](),
        json={"name": "recordatorio", "body_text": "Hola {{1}}"},
    )
    assert r.status_code == 409


async def test_templates_join_meta_list_with_literal_rejection_reason(
    client, console_world, db_session, monkeypatch
) -> None:
    a = console_world["a"]
    await _seed_creds(db_session, a["tenant_id"], waba_id="WABA_C")
    db_session.add(
        WhatsAppTemplateStatus(
            waba_id="WABA_C",
            template_name="promo_verano",
            language="es",
            category="MARKETING",
            status="rejected",
            reason="INVALID_FORMAT",
            last_event_at=datetime.now(UTC),
        )
    )
    db_session.add(
        WhatsAppTemplateStatus(
            waba_id="WABA_C",
            template_name="hello_world",
            language="en_US",
            status="approved",
            reason="OLD_REASON_MUST_NOT_SHOW",
            # Spec 050: the webhook's quality and an announced recategorisation.
            quality="YELLOW",
            pending_category="MARKETING",
        )
    )
    await db_session.commit()

    async def _fake_fetch(session, *, use_cache=True):
        return (
            [
                TemplateOut(id="1", name="hello_world", language="en_US", status="APPROVED"),
                TemplateOut(
                    id="2",
                    name="promo_verano",
                    language="es",
                    category="MARKETING",
                    status="REJECTED",
                    quality_score="UNKNOWN",
                ),
                TemplateOut(id="3", name="nueva", language="es", status="PENDING"),
            ],
            "WABA_C",
        )

    monkeypatch.setattr(tpl_router, "fetch_templates", _fake_fetch)
    r = await client.get(
        f"/console/clients/{a['ref']}/channels/whatsapp/templates", headers=a["headers"]()
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["approved"], body["rejected"], body["pending"]) == (1, 1, 1)
    by_name = {t["name"]: t for t in body["items"]}
    assert by_name["promo_verano"]["rejection_reason"] == "INVALID_FORMAT"
    assert by_name["promo_verano"]["suggested_action"] == "fix_format"
    assert by_name["hello_world"]["rejection_reason"] is None
    assert by_name["hello_world"]["suggested_action"] == "none"
    assert by_name["nueva"]["suggested_action"] == "wait_review"
    assert "reason" not in r.text.replace("rejection_reason", "")
    # Meta's live list has no quality for hello_world: the webhook's shows.
    assert by_name["hello_world"]["quality_score"] == "YELLOW"
    assert by_name["hello_world"]["pending_category"] == "MARKETING"
    assert by_name["promo_verano"]["pending_category"] is None


async def test_template_create_and_delete_hit_meta_and_audit(
    client, console_world, db_session
) -> None:
    a = console_world["a"]
    await _seed_creds(db_session, a["tenant_id"], waba_id="WABA_C")
    async with respx.mock(base_url=META_GRAPH_BASE_URL) as mock:
        created = mock.post("/WABA_C/message_templates").respond(
            200, json={"id": "T1", "status": "PENDING", "category": "UTILITY"}
        )
        r = await client.post(
            f"/console/clients/{a['ref']}/channels/whatsapp/templates",
            headers=a["headers"](),
            json={
                "name": "cita_recordatorio",
                "language": "es",
                "category": "UTILITY",
                "header_text": "Recordatorio",
                "body_text": "Hola {{1}}, tu cita es el {{2}}.",
                "footer_text": "Auphere",
                "buttons": [{"type": "QUICK_REPLY", "label": "Confirmar"}],
            },
        )
        assert r.status_code == 201, r.text
        assert r.json() == {
            "id": "T1",
            "name": "cita_recordatorio",
            "status": "PENDING",
            "category": "UTILITY",
        }
        import json as _json

        sent = _json.loads(created.calls.last.request.content)
        types = [c["type"] for c in sent["components"]]
        assert types == ["HEADER", "BODY", "FOOTER", "BUTTONS"]

        mock.delete("/WABA_C/message_templates").respond(200, json={"success": True})
        r = await client.delete(
            f"/console/clients/{a['ref']}/channels/whatsapp/templates/cita_recordatorio",
            headers=a["headers"](),
        )
        assert r.status_code == 200, r.text
        assert r.json() == {"name": "cita_recordatorio", "deleted": True}

    actions = (
        (
            await db_session.execute(
                sa.select(AuditLog.action).where(AuditLog.action.like("console.template.%"))
            )
        )
        .scalars()
        .all()
    )
    assert sorted(actions) == ["console.template.create", "console.template.delete"]

    r = await client.delete(
        f"/console/clients/{a['ref']}/channels/whatsapp/templates/Bad-Name",
        headers=a["headers"](),
    )
    assert r.status_code == 400


async def test_template_variables_travel_with_their_examples(
    client, console_world, db_session
) -> None:
    """Spec 025: Meta reviews a template with variables only when each one
    carries an example; named variables also need ``parameter_format``."""
    import json as _json

    a = console_world["a"]
    await _seed_creds(db_session, a["tenant_id"], waba_id="WABA_N")
    async with respx.mock(base_url=META_GRAPH_BASE_URL) as mock:
        created = mock.post("/WABA_N/message_templates").respond(
            200, json={"id": "T2", "status": "PENDING", "category": "UTILITY"}
        )
        r = await client.post(
            f"/console/clients/{a['ref']}/channels/whatsapp/templates",
            headers=a["headers"](),
            json={
                "name": "pago_confirmado",
                "body_text": "Hola {{nombre}}, tu pedido sale el {{entrega}}. Gracias {{nombre}}.",
                "examples": {"nombre": "Camila", "entrega": "viernes 3 de octubre"},
            },
        )
        assert r.status_code == 201, r.text
        sent = _json.loads(created.calls.last.request.content)
        assert sent["parameter_format"] == "NAMED"
        body = next(c for c in sent["components"] if c["type"] == "BODY")
        assert body["example"] == {
            "body_text_named_params": [
                {"param_name": "nombre", "example": "Camila"},
                {"param_name": "entrega", "example": "viernes 3 de octubre"},
            ]
        }

        positional = await client.post(
            f"/console/clients/{a['ref']}/channels/whatsapp/templates",
            headers=a["headers"](),
            json={
                "name": "aviso",
                "body_text": "Hola {{1}}, tu cita es el {{2}}.",
                "examples": {"2": "lunes", "1": "Ana"},
            },
        )
        assert positional.status_code == 201, positional.text
        sent = _json.loads(created.calls.last.request.content)
        assert "parameter_format" not in sent
        body = next(c for c in sent["components"] if c["type"] == "BODY")
        assert body["example"] == {"body_text": [["Ana", "lunes"]]}


@pytest.mark.parametrize(
    ("status_value", "reason", "expected"),
    [
        ("APPROVED", None, "none"),
        ("PENDING", None, "wait_review"),
        ("REJECTED", "INVALID_FORMAT", "fix_format"),
        ("REJECTED", "TAG_CONTENT_MISMATCH", "change_category"),
        ("REJECTED", "INCORRECT_CATEGORY", "change_category"),
        ("REJECTED", "PROMOTIONAL", "remove_promotional"),
        ("REJECTED", "ABUSIVE_CONTENT", "rewrite_content"),
        ("REJECTED", "SCAM", "rewrite_content"),
        ("REJECTED", "Variable parameter missing sample", "add_variables_samples"),
        ("REJECTED", "something new from meta", "contact_support"),
        ("PAUSED", None, "contact_support"),
    ],
)
def test_suggested_action_mapping(status_value: str, reason: str | None, expected: str) -> None:
    assert tpl_router.suggested_action_for(status_value, reason) == expected


# ── diagnostics ────────────────────────────────────────────────────────


async def test_diagnostics_without_credentials_is_red_not_500(client, console_world) -> None:
    a = console_world["a"]
    r = await client.get(
        f"/console/clients/{a['ref']}/channels/diagnostics", headers=a["headers"]()
    )
    assert r.status_code == 200, r.text
    body = r.json()
    rows = {row["key"]: row for row in body["rows"]}
    assert body["healthy"] is False
    assert rows["credentials"] == {
        "key": "credentials",
        "state": "fail",
        "what_to_do": "connect_whatsapp",
        "detail": None,
        "link": None,
    }
    assert rows["channel"]["state"] == "fail"
    assert rows["billing"]["state"] == "unknown"
    assert rows["billing"]["link"].startswith("https://business.facebook.com/")
    assert set(rows) == {
        "credentials",
        "channel",
        "roles",
        "webhook",
        "health_check",
        "quality",
        "messaging_tier",
        "templates",
        "billing",
    }


async def test_diagnostics_with_credentials_probes_meta_and_degrades_to_unknown(
    client, console_world, db_session
) -> None:
    a = console_world["a"]
    await _seed_creds(db_session, a["tenant_id"], waba_id="WABA_C")
    db_session.add(_channel(a["tenant_id"], quality_rating="YELLOW", messaging_tier="TIER_1K"))
    await db_session.commit()
    async with respx.mock(base_url=META_GRAPH_BASE_URL) as mock:
        mock.get("/WABA_C/subscribed_apps").respond(
            200,
            json={
                "data": [
                    {"whatsapp_business_api_data": {"id": "957213733862330", "name": "Auphere"}}
                ]
            },
        )
        mock.get("/WABA_C/message_templates").respond(500, json={"error": {"message": "x"}})
        r = await client.get(
            f"/console/clients/{a['ref']}/channels/diagnostics", headers=a["headers"]()
        )
    assert r.status_code == 200, r.text
    rows = {row["key"]: row for row in r.json()["rows"]}
    assert rows["credentials"]["state"] == "ok"
    assert rows["webhook"]["state"] == "ok"
    assert rows["templates"]["state"] == "unknown"  # probe failed → unknown, not 500
    assert rows["quality"] == {
        "key": "quality",
        "state": "warn",
        "what_to_do": "improve_quality",
        "detail": "YELLOW",
        "link": "https://business.facebook.com/wa/manage/home/?waba_id=WABA_C",
    }
    assert rows["messaging_tier"]["detail"] == "TIER_1K"
    assert rows["health_check"]["state"] == "unknown"


def _snapshot(**over: object) -> diag.DiagnosticsSnapshot:
    base: dict[str, object] = {
        "now": datetime(2026, 8, 15, 12, tzinfo=UTC),
        "has_credentials": True,
        "needs_reauth": False,
        "bisuat_expires_at": None,
        "channels": [
            diag.ChannelFacts(
                status="active",
                role=None,
                quality_rating="GREEN",
                messaging_tier="TIER_1K",
                last_health_check_at=datetime(2026, 8, 15, 10, tzinfo=UTC),
                identifier="+34600000001",
            )
        ],
        "webhook_subscribed": True,
        "templates_approved": 2,
        "templates_rejected": 0,
        "templates_pending": 0,
        "waba_id": "W",
    }
    base.update(over)
    return diag.DiagnosticsSnapshot(**base)  # type: ignore[arg-type]


def test_compose_rows_all_green() -> None:
    rows = {r.key: r for r in diag.compose_rows(_snapshot())}
    assert all(r.state == "ok" for k, r in rows.items() if k != "billing"), rows
    assert rows["billing"].state == "unknown"


def test_compose_rows_two_untagged_channels_fail_roles() -> None:
    ch = _snapshot().channels[0]
    two = [ch, diag.ChannelFacts(**{**ch.__dict__, "identifier": "+34600000002"})]
    rows = {r.key: r for r in diag.compose_rows(_snapshot(channels=two))}
    assert rows["roles"].state == "fail"
    assert rows["roles"].what_to_do == "assign_roles"
    tagged = [
        diag.ChannelFacts(**{**two[0].__dict__, "role": "agent"}),
        diag.ChannelFacts(**{**two[1].__dict__, "role": "notifications"}),
    ]
    assert {r.key: r for r in diag.compose_rows(_snapshot(channels=tagged))}["roles"].state == "ok"


def test_compose_rows_reauth_expiry_and_stale_health() -> None:
    now = datetime(2026, 8, 15, 12, tzinfo=UTC)
    rows = {r.key: r for r in diag.compose_rows(_snapshot(needs_reauth=True))}
    assert (rows["credentials"].state, rows["credentials"].what_to_do) == (
        "fail",
        "reconnect_whatsapp",
    )
    rows = {
        r.key: r for r in diag.compose_rows(_snapshot(bisuat_expires_at=now + timedelta(days=2)))
    }
    assert rows["credentials"].state == "warn"
    stale = diag.ChannelFacts(
        **{**_snapshot().channels[0].__dict__, "last_health_check_at": now - timedelta(days=3)}
    )
    rows = {r.key: r for r in diag.compose_rows(_snapshot(channels=[stale]))}
    assert (rows["health_check"].state, rows["health_check"].what_to_do) == (
        "warn",
        "wait_health_check",
    )
    rows = {r.key: r for r in diag.compose_rows(_snapshot(webhook_subscribed=False))}
    assert rows["webhook"].state == "fail" and rows["webhook"].link
    rows = {r.key: r for r in diag.compose_rows(_snapshot(templates_rejected=1))}
    assert (rows["templates"].state, rows["templates"].what_to_do) == ("warn", "review_templates")
    rows = {
        r.key: r
        for r in diag.compose_rows(
            _snapshot(templates_approved=0, templates_rejected=0, templates_pending=0)
        )
    }
    assert rows["templates"].what_to_do == "create_template"


def test_webhook_subscribed_parser() -> None:
    assert diag.webhook_subscribed(
        {"data": [{"whatsapp_business_api_data": {"id": "1", "name": "x"}}]}, app_id="1"
    )
    assert not diag.webhook_subscribed({"data": []}, app_id="1")
    assert not diag.webhook_subscribed({"data": [{"id": "2"}]}, app_id="1")
    assert not diag.webhook_subscribed({}, app_id="1")


async def test_test_send_409_without_credentials_and_sends_with(
    client, console_world, db_session
) -> None:
    a = console_world["a"]
    r = await client.post(
        f"/console/clients/{a['ref']}/channels/diagnostics/test-send",
        headers=a["headers"](),
        json={"to": "+34600111222"},
    )
    assert r.status_code == 409
    await _seed_creds(db_session, a["tenant_id"])
    db_session.add(_channel(a["tenant_id"]))
    await db_session.commit()
    async with respx.mock(base_url=META_GRAPH_BASE_URL) as mock:
        mock.post("/PN_C/messages").respond(200, json={"messages": [{"id": "wamid.X"}]})
        r = await client.post(
            f"/console/clients/{a['ref']}/channels/diagnostics/test-send",
            headers=a["headers"](),
            json={"to": "+34600111222"},
        )
    assert r.status_code == 200, r.text
    assert r.json() == {"status": "sent", "wamid": "wamid.X", "to": "+34600111222"}
    n = await db_session.scalar(
        sa.select(sa.func.count())
        .select_from(AuditLog)
        .where(AuditLog.action == "console.channel.test_send")
    )
    assert n == 1


async def test_internal_qa_channel_is_neither_listed_nor_counted(
    client, console_world, db_session
) -> None:
    a = console_world["a"]
    db_session.add(
        Channel(
            id=uuid.uuid4(),
            tenant_id=a["tenant_id"],
            type=ChannelType.WEB,
            provider="qa_playground",
            provider_identifier="qa_playground:x",
            config={"qa_playground": True},
            status=ChannelStatus.ACTIVE,
        )
    )
    await db_session.commit()
    r = await client.get(f"/console/clients/{a['ref']}/channels/overview", headers=a["headers"]())
    assert r.status_code == 200, r.text
    assert r.json()["channels"] == []
    assert r.json()["used_channels"] == 0


async def test_overview_counts_with_the_quota_service(
    client, console_world, db_session, monkeypatch
) -> None:
    """Spec 086 (8.3): Canales del cliente cuenta los números con el servicio común
    de la cuota, no con una copia de su regla. Con WhatsApp (uno conectado y uno
    desconectado), Instagram, Messenger y el canal interno del probador, la pantalla
    dice lo mismo que ``count_connected_channels``; y es él quien lo dice."""
    from nexus_channels.meta_social import PROVIDER_INSTAGRAM, PROVIDER_MESSENGER

    from nexus_api.core.tenant_context import tenant_scoped_session
    from nexus_api.services.channel_quota import count_connected_channels

    a = console_world["a"]
    tenant_id = a["tenant_id"]
    gone = _channel(tenant_id)
    gone.status = ChannelStatus.DISCONNECTED
    others = [
        (ChannelType.INSTAGRAM, PROVIDER_INSTAGRAM, "17841400000000001", {}),
        (ChannelType.MESSENGER, PROVIDER_MESSENGER, "100000000000001", {}),
        (ChannelType.WEB, "qa_playground", "qa_playground:x", {"qa_playground": True}),
    ]
    db_session.add_all(
        [
            _channel(tenant_id),
            gone,
            *(
                Channel(
                    id=uuid.uuid4(),
                    tenant_id=tenant_id,
                    type=kind,
                    provider=provider,
                    provider_identifier=ident,
                    config=config,
                    status=ChannelStatus.ACTIVE,
                )
                for kind, provider, ident, config in others
            ),
        ]
    )
    await db_session.commit()
    async with tenant_scoped_session(db_session, tenant_id):
        expected = await count_connected_channels(db_session)
    assert expected == 1

    url = f"/console/clients/{a['ref']}/channels/overview"
    r = await client.get(url, headers=a["headers"]())
    assert r.status_code == 200, r.text
    assert r.json()["used_channels"] == expected

    # Lo pregunta al servicio: si la regla cambia allí, la pantalla la sigue.
    asked: list[object] = []

    async def quota(session) -> int:
        asked.append(session)
        return 2

    monkeypatch.setattr(ch_router, "count_connected_channels", quota)
    r = await client.get(url, headers=a["headers"]())
    assert r.status_code == 200, r.text
    assert asked, "Canales no pregunta al servicio de la cuota"
    assert r.json()["used_channels"] == 2 and r.json()["can_connect"] is False


# ── spec 016 · el número activa al cliente; el fallo no deja nada (R1.2-R1.6) ───


def _signup_stub(*, channel: Channel | None = None, then=None):
    """Orquestador falso que escribe en la MISMA sesión del endpoint, como el
    real: un canal (y credenciales) y, si ``then`` viene, falla después."""

    async def _fake(**kw):
        session = kw["session"]
        if channel is not None:
            channel.tenant_id = kw["tenant_id"]
            session.add(channel)
            await session.flush()
        if then is not None:
            await then(session, kw["tenant_id"])
        assert channel is not None
        return SignupServiceResult(
            result=SignupResult(
                channel_id=channel.id,
                waba_id=kw["payload"].waba_id,
                phone_number_id="PN",
                display_phone_number="+34600000009",
                mode=kw["payload"].mode,
                bisuat_expires_at=None,
            ),
            audit_log_id=uuid.uuid4(),
        )

    return _fake


async def _provisioning_with_agent(db_session, world, *, agent: bool) -> None:
    from nexus_api.db.models import AgentConfig, AgentConfigStatus, Partner, Tenant, TenantStatus

    partner = await db_session.get(Partner, world["partner_id"])
    assert partner is not None
    partner.auto_activate = True
    tenant = await db_session.get(Tenant, world["tenant_id"])
    assert tenant is not None
    tenant.status = TenantStatus.PROVISIONING
    if agent:
        db_session.add(
            AgentConfig(
                tenant_id=world["tenant_id"],
                version=1,
                status=AgentConfigStatus.ACTIVE,
                system_prompt_rendered="x",
                tools=[],
            )
        )
    await db_session.commit()


async def _rows_for(db_session, tenant_id: uuid.UUID) -> tuple[int, int]:
    channels = await db_session.scalar(
        sa.select(sa.func.count()).select_from(Channel).where(Channel.tenant_id == tenant_id)
    )
    creds = await db_session.scalar(
        sa.select(sa.func.count())
        .select_from(TenantCredentials)
        .where(TenantCredentials.tenant_id == tenant_id)
    )
    return int(channels or 0), int(creds or 0)


async def test_signup_activates_a_provisioning_client_with_a_published_agent(
    client, console_world, db_session, monkeypatch
) -> None:
    from nexus_api.db.models import ConsoleNotification

    a = console_world["a"]
    # Spec 033 (R5.1): a served client needs RECHARGED balance.
    from tests.conftest import give_recharged_balance

    await give_recharged_balance(a["partner_id"])
    await _provisioning_with_agent(db_session, a, agent=True)
    monkeypatch.setattr(
        wa_router, "complete_meta_signup", _signup_stub(channel=_channel(a["tenant_id"]))
    )
    r = await client.post(
        f"/console/clients/{a['ref']}/channels/whatsapp/signup",
        headers=a["headers"](),
        json={"code": "abc", "waba_id": "W1", "phone_number_id": "PN", "mode": "cloud_api"},
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["client_status"] == "active"
    assert body["health"]["ready"] is True
    assert body["health"]["missing"] == []
    assert body["health"]["whatsapp_connected"] is True
    assert "tenant_id" not in body

    detail = (await client.get(f"/console/clients/{a['ref']}", headers=a["headers"]())).json()
    assert detail["status"] == "active"
    assert detail["health"]["ready"] is True
    # CP-29 keeps working from this path: the «activated» notice exists and
    # says the client can serve.
    notice = await db_session.scalar(
        sa.select(ConsoleNotification).where(
            ConsoleNotification.partner_id == a["partner_id"],
            ConsoleNotification.kind == "client.activated",
        )
    )
    assert notice is not None
    assert notice.payload["can_serve"] is True


async def test_signup_without_a_published_agent_leaves_the_client_provisioning(
    client, console_world, db_session, monkeypatch
) -> None:
    a = console_world["a"]
    # Spec 033 (R5.1): a served client needs RECHARGED balance.
    from tests.conftest import give_recharged_balance

    await give_recharged_balance(a["partner_id"])
    await _provisioning_with_agent(db_session, a, agent=False)
    monkeypatch.setattr(
        wa_router, "complete_meta_signup", _signup_stub(channel=_channel(a["tenant_id"]))
    )
    r = await client.post(
        f"/console/clients/{a['ref']}/channels/whatsapp/signup",
        headers=a["headers"](),
        json={"code": "abc", "waba_id": "W1", "mode": "cloud_api"},
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["client_status"] == "provisioning"
    assert body["health"]["ready"] is False
    assert body["health"]["missing"] == ["agent", "activation"]


async def test_a_number_that_belongs_to_another_client_is_409_and_changes_nothing(
    client, console_world, db_session, monkeypatch
) -> None:
    """R1.4: la UNIQUE(type, provider_identifier) de ``channels`` habla como
    409 ``number_in_use``; el otro cliente no cambia y éste no gana nada."""
    a, b = console_world["a"], console_world["b"]
    taken = _channel(b["tenant_id"])
    taken_id, taken_number = taken.id, taken.provider_identifier
    db_session.add(taken)
    await db_session.commit()
    dup = _channel(a["tenant_id"])
    dup.provider_identifier = taken_number
    monkeypatch.setattr(wa_router, "complete_meta_signup", _signup_stub(channel=dup))
    r = await client.post(
        f"/console/clients/{a['ref']}/channels/whatsapp/signup",
        headers=a["headers"](),
        json={"code": "abc", "waba_id": "W1", "mode": "cloud_api"},
    )
    assert r.status_code == 409, r.text
    assert r.json()["detail"] == {"code": "number_in_use"}
    assert await _rows_for(db_session, a["tenant_id"]) == (0, 0)
    still = (
        await db_session.execute(
            sa.select(Channel.tenant_id, Channel.status).where(Channel.id == taken_id)
        )
    ).one()
    assert still.tenant_id == b["tenant_id"]
    assert still.status is ChannelStatus.ACTIVE


async def test_a_failure_after_the_code_leaves_no_channel_and_no_credentials(
    client, console_world, db_session, monkeypatch
) -> None:
    """R1.5: el orquestador ya escribió canal y credenciales cuando Meta falla
    en ``subscribe_app``. Nada queda, y el segundo intento entra."""
    from fastapi import HTTPException

    a = console_world["a"]

    async def _write_creds_then_fail(session, tenant_id):
        creds = MetaCredentials(
            bisuat="EAA-partial",
            waba_id="W1",
            phone_number_id="PN",
            business_id="BIZ",
            display_phone_number="+34600000009",
            verify_token="v" * 32,
        )
        session.add(
            TenantCredentials(
                tenant_id=tenant_id,
                integration="meta_whatsapp",
                encrypted_payload=creds.to_payload(),
                needs_reauth=False,
            )
        )
        await session.flush()
        raise HTTPException(status_code=502, detail="Meta unreachable during subscribe_app")

    monkeypatch.setattr(
        wa_router,
        "complete_meta_signup",
        _signup_stub(channel=_channel(a["tenant_id"]), then=_write_creds_then_fail),
    )
    first = await client.post(
        f"/console/clients/{a['ref']}/channels/whatsapp/signup",
        headers=a["headers"](),
        json={"code": "abc", "waba_id": "W1", "mode": "cloud_api"},
    )
    assert first.status_code == 502, first.text
    assert "subscribe_app" in first.json()["detail"]
    assert await _rows_for(db_session, a["tenant_id"]) == (0, 0)

    monkeypatch.setattr(
        wa_router, "complete_meta_signup", _signup_stub(channel=_channel(a["tenant_id"]))
    )
    second = await client.post(
        f"/console/clients/{a['ref']}/channels/whatsapp/signup",
        headers=a["headers"](),
        json={"code": "abc2", "waba_id": "W1", "mode": "cloud_api"},
    )
    assert second.status_code == 201, second.text
    assert await _rows_for(db_session, a["tenant_id"]) == (1, 0)


# ── Spec 021 · desvincular deshace en Meta ─────────────────────────────


def _subscribed(callback: str | None, *, app_id: str | None = None) -> dict:
    """Lo que contesta ``GET /{waba}/subscribed_apps``: nuestra app suscrita,
    con el ``override_callback_uri`` que dejó el alta (o sin él)."""
    entry: dict[str, object] = {
        "whatsapp_business_api_data": {
            "id": app_id or get_settings().meta_app_id,
            "name": "Auphere",
        }
    }
    if callback is not None:
        entry["override_callback_uri"] = callback
    return {"data": [entry]}


class _MetaSim:
    """Meta simulado para desvincular: registra lo que se le pide y falla
    a la carta. ``down`` = todo falla como si Meta no contestara.

    ``calls`` son las escrituras (lo que cambia algo en Meta); ``reads``, las
    lecturas. Por defecto la suscripción es **de este entorno**: emite a su
    ``meta_webhook_callback_url``, como la deja el alta."""

    def __init__(
        self,
        *,
        down: bool = False,
        fail_steps: set[str] | None = None,
        subscription: dict | None = None,
    ) -> None:
        self.down = down
        self.fail_steps = fail_steps or set()
        self.subscription = subscription
        self.calls: list[tuple[str, dict]] = []
        self.reads: list[tuple[str, dict]] = []

    async def _step(self, name: str, **kw):
        self.calls.append((name, kw))
        if self.down or name in self.fail_steps:
            raise MetaTransientError(f"{name} unavailable", status_code=503, code=None)
        return {"success": True}

    async def deregister_phone(self, **kw):
        return await self._step("deregister_phone", **kw)

    async def unsubscribe_app(self, **kw):
        return await self._step("unsubscribe_app", **kw)

    async def list_subscribed_apps(self, **kw):
        self.reads.append(("list_subscribed_apps", kw))
        if self.down or "list_subscribed_apps" in self.fail_steps:
            raise MetaTransientError("list_subscribed_apps unavailable", status_code=503, code=None)
        if self.subscription is not None:
            return self.subscription
        return _subscribed(get_settings().meta_webhook_callback_url)

    async def close(self) -> None:
        pass


def _sim(monkeypatch, **kw) -> _MetaSim:
    sim = _MetaSim(**kw)
    monkeypatch.setattr(ch_router, "build_meta_client", lambda: sim)
    return sim


async def _seed_channel_creds(db_session, channel: Channel, *, waba_id: str) -> None:
    channel.config_encrypted = MetaCredentials(
        bisuat="EAA-canal",
        waba_id=waba_id,
        phone_number_id=str(channel.config.get("phone_number_id")),
        business_id="BIZ",
        display_phone_number=channel.provider_identifier,
        verify_token="v" * 32,
    ).to_payload()


async def _reload(db_session, channel_id):
    db_session.expunge_all()
    return (
        await db_session.execute(sa.select(Channel).where(Channel.id == channel_id))
    ).scalar_one()


async def test_disconnect_marks_the_channel_and_leaves_its_row(
    client, console_world, db_session, monkeypatch
) -> None:
    _sim(monkeypatch)
    """Soltar un número: el agente deja de atender por él, y nada más.

    Conectar era autoservicio y desconectar no existía — el partner que se
    equivocaba de número tenía que escribirnos para que alguien lo cambiara
    desde el panel interno.

    La fila **se queda** a propósito: el número se puede volver a conectar
    (el alta de Meta hace upsert sobre ella) y las conversaciones que
    pasaron por ese canal siguen teniendo a qué apuntar.
    """
    a, b = console_world["a"], console_world["b"]
    mio, ajeno = _channel(a["tenant_id"]), _channel(b["tenant_id"])
    db_session.add_all([mio, ajeno])
    await db_session.commit()

    r = await client.post(
        f"/console/clients/{a['ref']}/channels/{mio.id}/disconnect", headers=a["headers"]()
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "disconnected"

    fila = await db_session.get(Channel, mio.id)
    await db_session.refresh(fila)
    assert fila is not None, (
        "la fila se borró: el número no se podrá reconectar ni la historia apuntará a nada"
    )
    assert fila.status is ChannelStatus.DISCONNECTED
    assert fila.provider_identifier == mio.provider_identifier

    audit = (
        (
            await db_session.execute(
                sa.select(AuditLog).where(AuditLog.action == "console.channel.disconnect")
            )
        )
        .scalars()
        .all()
    )
    assert len(audit) == 1 and audit[0].tenant_id == a["tenant_id"]

    # Pulsar dos veces no es un error.
    r = await client.post(
        f"/console/clients/{a['ref']}/channels/{mio.id}/disconnect", headers=a["headers"]()
    )
    assert r.status_code == 200 and r.json()["status"] == "disconnected"

    # El canal de otro tenant no existe para quien llama (RLS).
    r = await client.post(
        f"/console/clients/{a['ref']}/channels/{ajeno.id}/disconnect", headers=a["headers"]()
    )
    assert r.status_code == 404


async def test_disconnect_costs_nothing_the_meter_sees(client, console_world, db_session) -> None:
    """T-MET (spec 021, T003): desvincular no gasta modelo, reloj ni herramienta
    de pago, así que **no escribe** ningún evento de consumo. Las llamadas a
    Meta que llegarán con la iteración 2 tampoco: son la contraria del alta,
    que tampoco se mide."""
    a = console_world["a"]
    canal = _channel(a["tenant_id"])
    db_session.add(canal)
    await db_session.commit()

    antes = await db_session.scalar(
        sa.text("SELECT count(*) FROM usage_events WHERE tenant_id = :t"),
        {"t": str(a["tenant_id"])},
    )
    r = await client.post(
        f"/console/clients/{a['ref']}/channels/{canal.id}/disconnect", headers=a["headers"]()
    )
    assert r.status_code == 200, r.text
    despues = await db_session.scalar(
        sa.text("SELECT count(*) FROM usage_events WHERE tenant_id = :t"),
        {"t": str(a["tenant_id"])},
    )
    assert despues == antes, "desvincular escribió consumo"


async def test_meta_down_still_disconnects_and_says_what_is_pending(
    client, console_world, db_session, monkeypatch
) -> None:
    """T012 · R3.1 — **el modo de fallo, primero.** Con Meta caído, el canal queda
    desvinculado igual (el agente deja de atender, que es lo que el partner
    pidió) y ``unlink_pending`` dice qué faltó. Nada se queda a medias en
    silencio."""
    a = console_world["a"]
    sim = _sim(monkeypatch, down=True)
    canal = _channel(a["tenant_id"], waba_id="W1")
    db_session.add(canal)
    await db_session.commit()
    await _seed_creds(db_session, a["tenant_id"], waba_id="W1")

    r = await client.post(
        f"/console/clients/{a['ref']}/channels/{canal.id}/disconnect", headers=a["headers"]()
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "disconnected"
    assert body["unlink_pending"] == ["deregister", "unsubscribe"]
    assert body["agent_enabled"] is False
    assert [c[0] for c in sim.calls] == ["deregister_phone"], "tras fallar deregister no se sigue"

    fila = await _reload(db_session, canal.id)
    assert fila.status is ChannelStatus.DISCONNECTED
    assert fila.config["unlink_pending"] == ["deregister", "unsubscribe"]


async def test_last_number_of_the_waba_deregisters_unsubscribes_and_drops_credentials(
    client, console_world, db_session, monkeypatch
) -> None:
    """T013 · R2.1, R2.2."""
    a = console_world["a"]
    sim = _sim(monkeypatch)
    canal = _channel(a["tenant_id"], waba_id="W1")
    await _seed_channel_creds(db_session, canal, waba_id="W1")
    db_session.add(canal)
    await db_session.commit()
    await _seed_creds(db_session, a["tenant_id"], waba_id="W1")

    r = await client.post(
        f"/console/clients/{a['ref']}/channels/{canal.id}/disconnect", headers=a["headers"]()
    )
    assert r.status_code == 200, r.text
    assert r.json()["unlink_pending"] == []
    pasos = [c[0] for c in sim.calls]
    assert pasos == ["deregister_phone", "unsubscribe_app"]
    assert sim.calls[0][1]["phone_number_id"] == "PN"
    assert sim.calls[1][1]["waba_id"] == "W1"

    fila = await _reload(db_session, canal.id)
    assert fila.config_encrypted is None, "la credencial del canal sigue guardada"
    assert "unlink_pending" not in fila.config
    quedan = await db_session.scalar(
        sa.select(sa.func.count())
        .select_from(TenantCredentials)
        .where(
            TenantCredentials.tenant_id == a["tenant_id"],
            TenantCredentials.integration == "meta_whatsapp",
        )
    )
    assert quedan == 0, "la credencial del tenant sigue guardada"


# ── bug desconectar-respeta-el-otro-entorno ─────────────────────────────
#
# La suscripción a una cuenta de WhatsApp es de la **app**, y la app de Meta es
# la misma en staging y producción: cada entorno marca la suya con su
# ``override_callback_uri``. El 2026-10-22 producción desconectó el número de
# pruebas de staging (+34672138367) y, por ser el último de la cuenta **en su
# base**, desuscribió la app: Meta dejó de entregar sus mensajes en los dos.


async def _disconnect_last_of_waba(client, console_world, db_session, sim):
    a = console_world["a"]
    canal = _channel(a["tenant_id"], waba_id="W-otro")
    await _seed_channel_creds(db_session, canal, waba_id="W-otro")
    db_session.add(canal)
    await db_session.commit()
    await _seed_creds(db_session, a["tenant_id"], waba_id="W-otro")
    r = await client.post(
        f"/console/clients/{a['ref']}/channels/{canal.id}/disconnect", headers=a["headers"]()
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "disconnected"
    audit = (
        (
            await db_session.execute(
                sa.select(AuditLog)
                .where(
                    AuditLog.action == "console.channel.disconnect",
                    AuditLog.tenant_id == a["tenant_id"],
                )
                .order_by(AuditLog.created_at.desc())
            )
        )
        .scalars()
        .first()
    )
    assert audit is not None
    return r.json(), audit.after_json["meta"], await _reload(db_session, canal.id)


async def test_a_subscription_to_another_environment_is_left_alone(
    client, console_world, db_session, monkeypatch
) -> None:
    """El último número de la cuenta **aquí**, pero la app emite a otro
    entorno: no se desuscribe. Se suelta lo propio (el número, la credencial) y
    queda dicho por qué no se tocó la suscripción."""
    sim = _sim(
        monkeypatch, subscription=_subscribed("https://api.staging.auphere.com/webhook/meta")
    )
    body, meta, fila = await _disconnect_last_of_waba(client, console_world, db_session, sim)

    assert "unsubscribe_app" not in [c[0] for c in sim.calls], (
        "desuscribió una cuenta cuyo webhook es de otro entorno: lo deja sordo"
    )
    assert [c[0] for c in sim.reads] == ["list_subscribed_apps"]
    assert body["unlink_pending"] == []
    assert meta["skipped"] == ["unsubscribe"]
    assert meta["kept_subscription"] == {
        "reason": "subscription_elsewhere",
        "callback_host": "api.staging.auphere.com",
    }
    assert fila.config_encrypted is None


async def test_a_subscription_without_override_is_left_alone(
    client, console_world, db_session, monkeypatch
) -> None:
    """Sin ``override_callback_uri`` la cuenta emite al webhook general de la
    app, que no es de ningún entorno en concreto: ante la duda, no se borra."""
    sim = _sim(monkeypatch, subscription=_subscribed(None))
    _body, meta, _fila = await _disconnect_last_of_waba(client, console_world, db_session, sim)

    assert "unsubscribe_app" not in [c[0] for c in sim.calls]
    assert meta["skipped"] == ["unsubscribe"]
    assert meta["kept_subscription"] == {"reason": "subscription_elsewhere", "callback_host": None}


async def test_an_account_without_our_app_has_nothing_to_unsubscribe(
    client, console_world, db_session, monkeypatch
) -> None:
    """Nuestra app ya no está suscrita (la desuscribió otro entorno, o el
    partner): no hay nada que deshacer y no se llama a ``DELETE``."""
    sim = _sim(monkeypatch, subscription=_subscribed("https://otra.app/webhook", app_id="999"))
    body, meta, _fila = await _disconnect_last_of_waba(client, console_world, db_session, sim)

    assert "unsubscribe_app" not in [c[0] for c in sim.calls]
    assert body["unlink_pending"] == []
    assert meta["kept_subscription"] == {"reason": "not_subscribed", "callback_host": None}


async def test_our_own_subscription_is_still_removed(
    client, console_world, db_session, monkeypatch
) -> None:
    """Lo de siempre (spec 021 R2.2) sigue igual cuando la suscripción es de
    este entorno, aunque el host venga con otra caja o la ruta con barra final."""
    u = urlsplit(get_settings().meta_webhook_callback_url)
    propia = f"{u.scheme.upper()}://{u.netloc.upper()}{u.path.rstrip('/')}/"
    sim = _sim(monkeypatch, subscription=_subscribed(propia))
    _body, meta, _fila = await _disconnect_last_of_waba(client, console_world, db_session, sim)

    assert [c[0] for c in sim.calls][-1] == "unsubscribe_app"
    assert "unsubscribe" in meta["done"]
    assert "kept_subscription" not in meta


async def test_disconnecting_stops_routing_the_number_right_away(
    client, console_world, db_session, monkeypatch, fake_redis
) -> None:
    """Dejar la suscripción solo es inocuo si el número deja de llevar a este
    cliente **en el acto**. El resolver guarda número → cliente una hora en
    Redis: sin invalidarlo, los mensajes de un número desconectado seguían
    llegando a su agente hasta que caducaba."""
    a = console_world["a"]
    _sim(monkeypatch, subscription=_subscribed("https://api.staging.auphere.com/webhook/meta"))
    canal = _channel(a["tenant_id"], waba_id="W-cache")
    await _seed_channel_creds(db_session, canal, waba_id="W-cache")
    db_session.add(canal)
    await db_session.commit()
    clave = f"nexus:tenant_resolve:meta:{canal.provider_identifier}"
    await fake_redis.set(clave, str(a["tenant_id"]))

    r = await client.post(
        f"/console/clients/{a['ref']}/channels/{canal.id}/disconnect", headers=a["headers"]()
    )
    assert r.status_code == 200, r.text
    assert await fake_redis.get(clave) is None, (
        "el número desconectado sigue llevando a este cliente durante la hora de caché"
    )


async def test_reading_the_subscription_fails_and_the_step_waits(
    client, console_world, db_session, monkeypatch
) -> None:
    """Si no se puede leer a quién emite, no se adivina: el paso queda
    pendiente con su motivo, y el mismo endpoint lo reintenta."""
    sim = _sim(monkeypatch, fail_steps={"list_subscribed_apps"})
    body, meta, _fila = await _disconnect_last_of_waba(client, console_world, db_session, sim)

    assert "unsubscribe_app" not in [c[0] for c in sim.calls]
    assert body["unlink_pending"] == ["unsubscribe"]
    assert meta["error"]["step"] == "unsubscribe"


async def test_a_live_sibling_keeps_the_subscription_and_the_credentials(
    client, console_world, db_session, monkeypatch
) -> None:
    """T014 · R2.3 — desuscribir es por WABA: con un hermano vivo, no se toca."""
    a = console_world["a"]
    sim = _sim(monkeypatch)
    uno, dos = _channel(a["tenant_id"], waba_id="W1"), _channel(a["tenant_id"], waba_id="W1")
    db_session.add_all([uno, dos])
    await db_session.commit()
    await _seed_creds(db_session, a["tenant_id"], waba_id="W1")

    r = await client.post(
        f"/console/clients/{a['ref']}/channels/{uno.id}/disconnect", headers=a["headers"]()
    )
    assert r.status_code == 200, r.text
    assert r.json()["unlink_pending"] == []
    assert [c[0] for c in sim.calls] == ["deregister_phone"], "desuscribió con un hermano vivo"

    hermano = await _reload(db_session, dos.id)
    assert hermano.status is ChannelStatus.ACTIVE
    quedan = await db_session.scalar(
        sa.select(sa.func.count())
        .select_from(TenantCredentials)
        .where(TenantCredentials.tenant_id == a["tenant_id"])
    )
    assert quedan == 1


async def test_pressing_again_finishes_what_was_pending(
    client, console_world, db_session, monkeypatch
) -> None:
    """T015 · R3.2 — reintentar es el mismo endpoint otra vez."""
    a = console_world["a"]
    sim = _sim(monkeypatch, fail_steps={"unsubscribe_app"})
    canal = _channel(a["tenant_id"], waba_id="W1")
    db_session.add(canal)
    await db_session.commit()
    await _seed_creds(db_session, a["tenant_id"], waba_id="W1")

    url = f"/console/clients/{a['ref']}/channels/{canal.id}/disconnect"
    r = await client.post(url, headers=a["headers"]())
    assert r.json()["unlink_pending"] == ["unsubscribe"]

    sim.fail_steps = set()
    r = await client.post(url, headers=a["headers"]())
    assert r.status_code == 200 and r.json()["unlink_pending"] == []
    # deregister no se repite: ya estaba hecho.
    assert [c[0] for c in sim.calls] == ["deregister_phone", "unsubscribe_app", "unsubscribe_app"]

    llamadas = len(sim.calls)
    r = await client.post(url, headers=a["headers"]())
    assert r.status_code == 200 and len(sim.calls) == llamadas, (
        "sin pendientes, volvió a llamar a Meta"
    )


async def test_audit_says_what_was_done_and_what_was_not(
    client, console_world, db_session, monkeypatch
) -> None:
    """T016 · R3.3."""
    a = console_world["a"]
    _sim(monkeypatch, fail_steps={"unsubscribe_app"})
    canal = _channel(a["tenant_id"], waba_id="W1")
    db_session.add(canal)
    await db_session.commit()
    await _seed_creds(db_session, a["tenant_id"], waba_id="W1")

    await client.post(
        f"/console/clients/{a['ref']}/channels/{canal.id}/disconnect", headers=a["headers"]()
    )
    fila = (
        (
            await db_session.execute(
                sa.select(AuditLog)
                .where(
                    AuditLog.action == "console.channel.disconnect",
                    AuditLog.tenant_id == a["tenant_id"],
                )
                .order_by(AuditLog.created_at.desc())
            )
        )
        .scalars()
        .first()
    )
    assert fila is not None
    meta = fila.after_json["meta"]
    assert meta["done"] == ["deregister"]
    assert meta["pending"] == ["unsubscribe"]
    # Y por qué: el primer rechazo real de Meta (staging, 2026-09-29) llegó sin motivo.
    assert meta["error"]["step"] == "unsubscribe"
    assert meta["error"]["status_code"] == 503


async def test_state_is_written_before_meta_is_called(
    client, console_world, db_session, monkeypatch
) -> None:
    """T017 · R3.1 — la razón de las dos transacciones (research D2). Si el
    proceso muere entre la primera y la llamada a Meta, la fila ya está
    desvinculada con todo pendiente: hay de dónde reintentar."""
    a = console_world["a"]

    def _muere():
        raise RuntimeError("el proceso murió antes de llamar a Meta")

    monkeypatch.setattr(ch_router, "build_meta_client", _muere)
    canal = _channel(a["tenant_id"], waba_id="W1")
    db_session.add(canal)
    await db_session.commit()

    with pytest.raises(RuntimeError):
        await client.post(
            f"/console/clients/{a['ref']}/channels/{canal.id}/disconnect", headers=a["headers"]()
        )
    fila = await _reload(db_session, canal.id)
    assert fila.status is ChannelStatus.DISCONNECTED
    assert fila.config["unlink_pending"] == ["deregister", "unsubscribe"]


async def test_a_coexistence_number_is_never_deregistered(
    client, console_world, db_session, monkeypatch
) -> None:
    """R2.5 · research D5, medido en staging el 2026-09-29: Meta rechazó
    ``deregister`` sobre el número real en coexistencia. El alta nunca lo
    registró (``CallingNotAllowed``), así que desvincular tampoco lo da de
    baja: solo desuscribe, si era el último de su cuenta."""
    a = console_world["a"]
    sim = _sim(monkeypatch)
    canal = _channel(a["tenant_id"], waba_id="W-coex", mode="coexistence")
    await _seed_channel_creds(db_session, canal, waba_id="W-coex")
    db_session.add(canal)
    await db_session.commit()
    await _seed_creds(db_session, a["tenant_id"], waba_id="W-coex")

    r = await client.post(
        f"/console/clients/{a['ref']}/channels/{canal.id}/disconnect", headers=a["headers"]()
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "disconnected"
    assert r.json()["unlink_pending"] == []
    assert [c[0] for c in sim.calls] == ["unsubscribe_app"]


async def test_a_coexistence_number_with_a_live_sibling_has_nothing_to_undo(
    client, console_world, db_session, monkeypatch
) -> None:
    """Coexistencia + hermano vivo: ni baja ni desuscripción. Desvinculado
    igual, sin pendientes, sin tocar Meta."""
    a = console_world["a"]
    sim = _sim(monkeypatch)
    canal = _channel(a["tenant_id"], waba_id="W-coex2", mode="coexistence")
    hermano = _channel(a["tenant_id"], waba_id="W-coex2", mode="coexistence")
    await _seed_channel_creds(db_session, canal, waba_id="W-coex2")
    db_session.add_all([canal, hermano])
    await db_session.commit()

    r = await client.post(
        f"/console/clients/{a['ref']}/channels/{canal.id}/disconnect", headers=a["headers"]()
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "disconnected"
    assert r.json()["unlink_pending"] == []
    assert sim.calls == []
    fila = await _reload(db_session, canal.id)
    assert "unlink_pending" not in fila.config


async def test_retrying_a_coexistence_number_drops_the_deregister_it_owed(
    client, console_world, db_session, monkeypatch
) -> None:
    """Lo que quedó pendiente antes de esta regla —el número real de staging—
    tiene ``deregister`` anotado. Reintentar lo descarta en vez de volver a
    pedir a Meta lo que va a rechazar."""
    a = console_world["a"]
    sim = _sim(monkeypatch)
    canal = _channel(a["tenant_id"], waba_id="W-coex3", mode="coexistence")
    canal.status = ChannelStatus.DISCONNECTED
    canal.config = {**canal.config, "unlink_pending": ["deregister", "unsubscribe"]}
    await _seed_channel_creds(db_session, canal, waba_id="W-coex3")
    db_session.add(canal)
    await db_session.commit()

    r = await client.post(
        f"/console/clients/{a['ref']}/channels/{canal.id}/disconnect", headers=a["headers"]()
    )
    assert r.status_code == 200, r.text
    assert r.json()["unlink_pending"] == []
    assert [c[0] for c in sim.calls] == ["unsubscribe_app"]


async def test_a_meta_refusal_leaves_its_reason_for_the_record(
    client, console_world, db_session, monkeypatch
) -> None:
    """El primer rechazo real de Meta llegó sin rastro de por qué: la fila
    decía qué faltaba, no por qué. El motivo se guarda en ``config`` y en la
    auditoría; la tarjeta no lo enseña tal cual (constitución III)."""
    a = console_world["a"]
    _sim(monkeypatch, fail_steps={"deregister_phone"})
    canal = _channel(a["tenant_id"], waba_id="W-err")
    await _seed_channel_creds(db_session, canal, waba_id="W-err")
    db_session.add(canal)
    await db_session.commit()

    r = await client.post(
        f"/console/clients/{a['ref']}/channels/{canal.id}/disconnect", headers=a["headers"]()
    )
    assert r.status_code == 200, r.text
    assert r.json()["unlink_pending"] == ["deregister", "unsubscribe"]
    assert "unlink_error" not in r.json()
    fila = await _reload(db_session, canal.id)
    assert fila.config["unlink_error"]["step"] == "deregister"
    assert fila.config["unlink_error"]["status_code"] == 503
    assert "unavailable" in fila.config["unlink_error"]["message"]


class _MetaSaysSmb(_MetaSim):
    """Meta, palabra por palabra, ante ``deregister`` de un número en
    coexistencia (producción, 2026-09-30)."""

    async def deregister_phone(self, **kw):
        self.calls.append(("deregister_phone", kw))
        raise MetaAPIError(
            "Deregister endpoint is not available for API solution for SMB businesses.",
            status_code=400,
            code=100,
        )


async def test_metas_smb_refusal_means_coexistence_and_the_unlink_goes_on(
    client, console_world, db_session, monkeypatch
) -> None:
    """Un canal viejo sin ``mode`` guardado pide ``deregister`` y Meta contesta
    que ese número no se puede dar de baja: **es** coexistencia. Se anota el
    modo, ``deregister`` queda como omitido —no pendiente para siempre— y la
    desuscripción se intenta igual."""
    a = console_world["a"]
    sim = _MetaSaysSmb()
    monkeypatch.setattr(ch_router, "build_meta_client", lambda: sim)
    canal = _channel(a["tenant_id"], waba_id="W-smb")  # sin mode
    await _seed_channel_creds(db_session, canal, waba_id="W-smb")
    db_session.add(canal)
    await db_session.commit()
    await _seed_creds(db_session, a["tenant_id"], waba_id="W-smb")

    r = await client.post(
        f"/console/clients/{a['ref']}/channels/{canal.id}/disconnect", headers=a["headers"]()
    )
    assert r.status_code == 200, r.text
    assert r.json()["unlink_pending"] == []
    assert [c[0] for c in sim.calls] == ["deregister_phone", "unsubscribe_app"]
    fila = await _reload(db_session, canal.id)
    assert fila.config["mode"] == "coexistence"
    assert "unlink_pending" not in fila.config
    assert "unlink_error" not in fila.config


async def test_a_live_number_of_another_client_on_the_same_waba_keeps_the_subscription(
    client, console_world, db_session, monkeypatch
) -> None:
    """La cuenta de WhatsApp Business puede estar compartida entre clientes
    (números propios de Auphere). Desuscribir es por cuenta: con un número vivo
    de **otro** cliente en la misma cuenta, no se desuscribe. Y el cliente que
    suelta no averigua nada de ese otro número: solo que no se desuscribió."""
    a, b = console_world["a"], console_world["b"]
    sim = _sim(monkeypatch)
    mio = _channel(a["tenant_id"], waba_id="W-compartida", mode="coexistence")
    ajeno = _channel(b["tenant_id"], waba_id="W-compartida", mode="coexistence")
    await _seed_channel_creds(db_session, mio, waba_id="W-compartida")
    db_session.add_all([mio, ajeno])
    await db_session.commit()

    r = await client.post(
        f"/console/clients/{a['ref']}/channels/{mio.id}/disconnect", headers=a["headers"]()
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "disconnected"
    assert r.json()["unlink_pending"] == []
    assert sim.calls == [], "desuscribió con un número vivo de otro cliente en la misma cuenta"
    body = r.text
    assert ajeno.provider_identifier not in body and str(b["tenant_id"]) not in body
