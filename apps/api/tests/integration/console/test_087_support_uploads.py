"""Spec 087 T015 — subir una imagen en espera (2.1, 2.2, 2.3)."""

from __future__ import annotations

from typing import Any

import pytest

from tests.conftest import add_console_member
from tests.integration.console._support_world import admin_rows, png, upload

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]


async def test_an_image_is_stored_waiting_under_its_partner(
    client: Any, console_world: dict[str, Any], storage: Any
) -> None:
    a = console_world["a"]
    resp = await upload(client, a["headers"](), png((64, 48)), name="../mi captura.PNG")
    assert resp.status_code == 201, resp.text
    out = resp.json()
    assert set(out) == {"id", "content_type", "size_bytes", "width", "height", "filename"}
    assert (out["content_type"], out["width"], out["height"]) == ("image/png", 64, 48)
    assert out["filename"] == "mi captura.png"

    [(key, partner_id, by)] = await admin_rows(
        "SELECT storage_key, partner_id, uploaded_by FROM ticket_uploads WHERE id = :i",
        i=out["id"],
    )
    assert key.startswith(f"support/{a['partner_id']}/")
    assert partner_id == a["partner_id"]
    assert by == f"console:{a['user_id']}"
    assert (await storage.get_object(key))[1] == "image/png"


async def test_more_than_5_mb_is_413(
    client: Any, console_world: dict[str, Any], storage: Any
) -> None:
    resp = await upload(
        client, console_world["a"]["headers"](), b"\x89PNG\r\n\x1a\n" + b"0" * (5 * 1024 * 1024)
    )
    assert resp.status_code == 413
    assert resp.json()["detail"] == "too_large"


@pytest.mark.parametrize(
    ("data", "name", "declared"),
    [
        (b'<svg xmlns="http://www.w3.org/2000/svg"/>', "a.svg", "image/svg+xml"),
        (b"%PDF-1.7\n", "a.pdf", "application/pdf"),
        (b'<svg xmlns="http://www.w3.org/2000/svg"/>', "a.png", "image/png"),  # miente
    ],
)
async def test_anything_but_a_real_image_is_415(
    client: Any, console_world: dict[str, Any], storage: Any, data: bytes, name: str, declared: str
) -> None:
    resp = await upload(
        client, console_world["a"]["headers"](), data, name=name, content_type=declared
    )
    assert resp.status_code == 415
    assert resp.json()["detail"] == "unsupported_type"


async def test_discarding_is_only_for_whoever_uploaded_it(
    client: Any, console_world: dict[str, Any], db_session: Any, storage: Any
) -> None:
    a = console_world["a"]
    mine = (await upload(client, a["headers"]())).json()["id"]
    colleague = await add_console_member(db_session, partner_id=a["partner_id"], role="builder")

    other = await client.delete(f"/console/support/uploads/{mine}", headers=colleague["headers"]())
    assert other.status_code == 404
    assert other.json() == {"detail": "Unknown upload"}

    gone = await client.delete(f"/console/support/uploads/{mine}", headers=a["headers"]())
    assert gone.status_code == 204
    assert await admin_rows("SELECT 1 FROM ticket_uploads WHERE id = :i", i=mine) == []


async def test_a_person_cannot_pile_up_waiting_images(
    client: Any, console_world: dict[str, Any], storage: Any, monkeypatch: Any
) -> None:
    """Auditoría de la 087: las imágenes en espera tienen tope por persona."""
    from nexus_api.config import get_settings

    monkeypatch.setattr(get_settings(), "support_pending_uploads_max", 2)
    headers = console_world["a"]["headers"]
    assert (await upload(client, headers())).status_code == 201
    assert (await upload(client, headers())).status_code == 201
    third = await upload(client, headers())
    assert third.status_code == 429
    assert third.json()["detail"] == "too_many_pending"
