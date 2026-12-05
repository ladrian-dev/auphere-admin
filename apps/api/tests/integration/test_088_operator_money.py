"""Spec 088 T016 — el permiso ``money`` se comprueba en la API (1.5, D17).

``require_money`` va sobre ``require_enabled_operator``: sin ``X-Operator-Id``,
o con uno que no es un operador habilitado, 400; un operador sin ``money``
(``qa_operator``, ``viewer``), 403 ``forbidden``; ``admin`` pasa.

La ruta se monta en una aplicación propia de la prueba y no en la de
``nexus_api.main``: los barridos de rutas recorren la aplicación real.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import pytest
from fastapi import Depends, FastAPI
from httpx import ASGITransport, AsyncClient

from nexus_api.api.admin.operator import require_money
from nexus_api.db.models import OperatorAccount
from tests.integration.console._support_world import make_operator

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]


@pytest.fixture
async def money_client() -> AsyncIterator[AsyncClient]:
    app = FastAPI()

    @app.post("/money")
    async def touch_money(operator: OperatorAccount = Depends(require_money)) -> dict[str, str]:
        return {"operator": str(operator.id)}

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client


async def test_only_an_enabled_admin_has_money(db_session: Any, money_client: AsyncClient) -> None:
    admin = await make_operator(db_session, role="admin")
    qa = await make_operator(db_session, role="qa_operator")
    viewer = await make_operator(db_session, role="viewer")
    gone = await make_operator(db_session, role="admin", disabled=True)

    ok = await money_client.post("/money", headers={"X-Operator-Id": str(admin.id)})
    assert ok.status_code == 200, ok.text
    assert ok.json() == {"operator": str(admin.id)}

    for operator in (qa, viewer):
        refused = await money_client.post("/money", headers={"X-Operator-Id": str(operator.id)})
        assert refused.status_code == 403, (operator.role, refused.text)
        assert refused.json() == {"detail": "forbidden"}

    assert (await money_client.post("/money")).status_code == 400
    assert (
        await money_client.post("/money", headers={"X-Operator-Id": str(gone.id)})
    ).status_code == 400
