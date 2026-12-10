"""Bug ``ubicacion-sale-como-texto`` (2026-12-10): la 0253 retira
``notification.send_location`` del catálogo.

Retirada (``deprecated``), la consola y el constructor dejan de ofrecerla para
añadir. Un agente que ya la tiene sigue validando, como ``booking.*`` con la 0205,
y el runtime no se la ofrece al modelo (``_NOT_OFFERED_TOOLS``).
"""

from __future__ import annotations

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import create_async_engine

from tests.conftest import TEST_DB_URL

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]


async def test_send_location_is_retired_from_the_catalog() -> None:
    engine = create_async_engine(TEST_DB_URL)
    try:
        async with engine.begin() as conn:
            rows = (
                await conn.execute(
                    sa.text(
                        "SELECT status::text FROM tool_catalog "
                        "WHERE name = 'notification.send_location'"
                    )
                )
            ).all()
    finally:
        await engine.dispose()
    assert [r[0] for r in rows] == ["deprecated"]
