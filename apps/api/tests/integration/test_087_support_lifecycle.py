"""Spec 087 T053 y T054 — los tickets no se quedan colgados, y las capturas caducan.

Historias 5 y 8 (requisitos 5.3 a 5.5, 5.7 y 13.1 a 13.3). En vez de mover el reloj
se mueve el ticket: ``status_changed_at`` y ``closed_at`` al pasado, y
``run_lifecycle_once(now=…)`` con la hora de ahora.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from nexus_api.services.media_storage import MediaStorageError
from nexus_api.services.support_tickets.lifecycle import run_lifecycle_once
from tests.integration.console._support_world import (
    admin_rows,
    console_ticket,
    mails,
    seed_ticket,
    storage,
    upload,
)

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]
__all__ = ["mails", "storage"]


async def _open(client: Any, world: dict[str, Any], **over: Any) -> str:
    resp = await client.post(
        "/console/support/tickets", headers=world["a"]["headers"](), json=console_ticket(**over)
    )
    assert resp.status_code == 201, resp.text
    return str(resp.json()["ticket_ref"])


async def _age(ref: str, status: str, days: float, *, closed: bool = False) -> None:
    await admin_rows(
        "UPDATE tickets SET status = :s, status_changed_at = now() - make_interval(secs => :secs), "
        "closed_at = CASE WHEN :closed THEN now() - make_interval(secs => :secs) ELSE closed_at END "
        "WHERE ticket_ref = :r RETURNING 1",
        s=status,
        secs=days * 86400,
        closed=closed,
        r=ref,
    )


async def _state(ref: str) -> tuple[Any, ...]:
    [row] = await admin_rows(
        "SELECT status, waiting_reminded_at IS NOT NULL, closed_at IS NOT NULL, attachments_purged_at IS NOT NULL "
        "FROM tickets WHERE ticket_ref = :r",
        r=ref,
    )
    return tuple(row)


async def _bell(partner_id: Any, kind: str) -> int:
    [(n,)] = await admin_rows(
        "SELECT count(*) FROM console_notifications WHERE partner_id = :p AND kind = :k",
        p=partner_id,
        k=kind,
    )
    return int(n)


async def _events(ref: str, kind: str) -> int:
    [(n,)] = await admin_rows(
        "SELECT count(*) FROM ticket_events e JOIN tickets t ON t.id = e.ticket_id WHERE t.ticket_ref = :r AND e.kind = :k",
        r=ref,
        k=kind,
    )
    return int(n)


async def test_a_wait_gets_one_reminder_then_resolves_then_closes(
    client: Any, console_world: dict[str, Any], mails: list[Any]
) -> None:
    a = console_world["a"]
    ref = await _open(client, console_world)

    await _age(ref, "waiting_on_partner", 3.1)
    await run_lifecycle_once(now=datetime.now(UTC))
    await run_lifecycle_once(now=datetime.now(UTC))
    assert await _state(ref) == ("waiting_on_partner", True, False, False)
    assert await _bell(a["partner_id"], "support.reminder") == 1
    assert await _events(ref, "reminder") == 1

    await _age(ref, "waiting_on_partner", 7.1)
    await run_lifecycle_once(now=datetime.now(UTC))
    assert (await _state(ref))[0] == "resolved"
    assert await _bell(a["partner_id"], "support.resolved") == 1
    [(auto,)] = await admin_rows(
        "SELECT count(*) FROM audit_log WHERE action = 'ticket.auto_resolve' AND target = :t",
        t=f"ticket:{ref}",
    )
    assert auto == 1

    await _age(ref, "resolved", 7.1)
    await run_lifecycle_once(now=datetime.now(UTC))
    assert (await _state(ref))[:3] == ("closed", True, True)
    assert await _bell(a["partner_id"], "support.closed") == 1
    assert mails == []


async def test_ideas_and_what_the_partner_does_not_see_are_left_alone(
    client: Any, console_world: dict[str, Any]
) -> None:
    a = console_world["a"]
    idea = await _open(client, console_world, kind="idea", impact=None)
    hidden = await seed_ticket(a["partner_id"], visible=False)
    internal = await seed_ticket(None, visible=False, kind="task")
    await _age(idea, "planned", 30)
    for ref in (hidden, internal):
        await _age(ref, "waiting_on_partner", 30)
    await run_lifecycle_once(now=datetime.now(UTC))
    assert (await _state(idea))[0] == "planned"
    for ref in (hidden, internal):
        assert (await _state(ref))[:2] == ("waiting_on_partner", False)
    assert await _bell(a["partner_id"], "support.reminder") == 0


async def test_two_passes_at_once_do_everything_once(
    client: Any, console_world: dict[str, Any]
) -> None:
    refs = [await _open(client, console_world) for _ in range(3)]
    for ref in refs:
        await _age(ref, "waiting_on_partner", 7.1)
    now = datetime.now(UTC)
    await asyncio.gather(run_lifecycle_once(now=now), run_lifecycle_once(now=now))
    for ref in refs:
        assert (await _state(ref))[0] == "resolved"
        assert await _events(ref, "status") == 1
    assert await _bell(console_world["a"]["partner_id"], "support.resolved") == 3


async def test_screenshots_go_90_days_after_closing_and_the_text_stays(
    client: Any, console_world: dict[str, Any], storage: Any
) -> None:
    a = console_world["a"]
    old = await _open(
        client, console_world, upload_ids=[(await upload(client, a["headers"]())).json()["id"]]
    )
    recent = await _open(
        client, console_world, upload_ids=[(await upload(client, a["headers"]())).json()["id"]]
    )
    keys = {
        ref: [
            k
            for (k,) in await admin_rows(
                "SELECT a.storage_key FROM ticket_attachments a JOIN tickets t ON t.id = a.ticket_id WHERE t.ticket_ref = :r",
                r=ref,
            )
        ]
        for ref in (old, recent)
    }
    await _age(old, "closed", 91, closed=True)
    await _age(recent, "closed", 89, closed=True)
    await run_lifecycle_once(now=datetime.now(UTC))

    assert (await _state(old))[3] is True
    for key in keys[old]:
        with pytest.raises(MediaStorageError):
            await storage.get_object(key)
    assert (
        await admin_rows(
            "SELECT 1 FROM ticket_attachments a JOIN tickets t ON t.id = a.ticket_id WHERE t.ticket_ref = :r",
            r=old,
        )
        == []
    )
    [(after,)] = await admin_rows(
        "SELECT after_json FROM audit_log WHERE action = 'ticket.attachments_purged' AND target = :t",
        t=f"ticket:{old}",
    )
    assert after["count"] == 1
    [(body,)] = await admin_rows("SELECT body FROM tickets WHERE ticket_ref = :r", r=old)
    assert body
    assert (await _state(recent))[3] is False
    for key in keys[recent]:
        await storage.get_object(key)


async def test_a_failed_delete_is_finished_by_the_next_pass(
    client: Any, console_world: dict[str, Any], storage: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    a = console_world["a"]
    ref = await _open(
        client, console_world, upload_ids=[(await upload(client, a["headers"]())).json()["id"]]
    )
    await _age(ref, "closed", 91, closed=True)
    real_delete = storage.delete_object

    async def broken(key: str) -> None:
        raise MediaStorageError("s3 down")

    monkeypatch.setattr(storage, "delete_object", broken)
    await run_lifecycle_once(now=datetime.now(UTC))
    assert (await _state(ref))[3] is False
    assert (
        len(
            await admin_rows(
                "SELECT 1 FROM ticket_attachments a JOIN tickets t ON t.id = a.ticket_id WHERE t.ticket_ref = :r",
                r=ref,
            )
        )
        == 1
    )

    monkeypatch.setattr(storage, "delete_object", real_delete)
    await run_lifecycle_once(now=datetime.now(UTC))
    assert (await _state(ref))[3] is True


async def test_waiting_uploads_expire_after_a_day(
    client: Any, console_world: dict[str, Any], storage: Any
) -> None:
    a = console_world["a"]
    stale = (await upload(client, a["headers"]())).json()["id"]
    fresh = (await upload(client, a["headers"]())).json()["id"]
    [(key,)] = await admin_rows("SELECT storage_key FROM ticket_uploads WHERE id = :i", i=stale)
    await admin_rows(
        "UPDATE ticket_uploads SET created_at = now() - interval '25 hours' WHERE id = :i RETURNING 1",
        i=stale,
    )
    await run_lifecycle_once(now=datetime.now(UTC) + timedelta(seconds=1))
    remaining = {
        str(i)
        for (i,) in await admin_rows(
            "SELECT id FROM ticket_uploads WHERE id IN (:a, :b)", a=stale, b=fresh
        )
    }
    assert remaining == {fresh}
    with pytest.raises(MediaStorageError):
        await storage.get_object(key)
