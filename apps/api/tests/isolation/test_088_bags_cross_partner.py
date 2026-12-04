"""Spec 088 — la bolsa del destino, a salvo del origen, con el usuario de Aurora
(revisión del 2026-12-04, fallo HIGH).

Los escenarios de ``tests/integration/test_088_bags_owner.py``, otra vez con el
rol que imita a Aurora (``as_production``): dueño de las tablas sin
``BYPASSRLS``. ``partner_allocations``, el libro y ``partner_wallets`` tienen RLS
forzada por partner; ``client_wallets``, por cliente. Quién tiene hoy al cliente
se lee en ``tenants`` y ``partner_tenants``, sin RLS: si esa lectura no viera nada
con este rol, el origen no tendría a ningún cliente y el reparto no movería nada
(el cliente que se queda lo descubre).

Y el rearme del aviso del tope del agente en ``hand_over`` (punto 8a), que
escribe ``agent_monthly_spend`` (RLS forzada por cliente) ya con el rol de la
aplicación: si la política lo escondiera, no rearmaría nada y sin error.
"""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from tests.integration.test_088_alerts import (
    test_the_destination_hears_the_agent_cap_warning_the_origin_already_had as cap_warning,
)
from tests.integration.test_088_bags_owner import (
    a_bag_left_by_the_origin_refuses_the_destination,
    origin_confirms_after_the_destination_assigned,
    origin_confirms_after_the_move,
)
from tests.isolation.test_088_move_as_production_role import (
    as_production,
    production_role,  # noqa: F401  (la fixture, importada para estas pruebas)
)

pytestmark = [pytest.mark.isolation, pytest.mark.asyncio]


async def test_the_origin_confirming_after_the_move_as_auroras_owner(
    production_role: str,  # noqa: F811
    client: Any,
    db_session: AsyncSession,
    admin_headers: dict[str, str],
) -> None:
    async with as_production():
        await origin_confirms_after_the_move(client, db_session, admin_headers)


async def test_the_origin_confirming_after_the_destination_assigned_as_auroras_owner(
    production_role: str,  # noqa: F811
    client: Any,
    db_session: AsyncSession,
    admin_headers: dict[str, str],
) -> None:
    async with as_production():
        await origin_confirms_after_the_destination_assigned(client, db_session, admin_headers)


async def test_a_bag_of_another_partner_refuses_as_auroras_owner(
    production_role: str,  # noqa: F811
    client: Any,
    db_session: AsyncSession,
    admin_headers: dict[str, str],
) -> None:
    async with as_production():
        await a_bag_left_by_the_origin_refuses_the_destination(client, db_session, admin_headers)


async def test_the_move_rearms_the_agent_cap_warning_as_auroras_owner(
    production_role: str,  # noqa: F811
    client: Any,
    db_session: AsyncSession,
    admin_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with as_production():
        await cap_warning(client, db_session, admin_headers, monkeypatch)
