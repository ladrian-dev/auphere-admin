"""Quién puede poner a un agente a gastar solo — spec 082, T011 (requisito 11).

**Hoy, nadie.** La feature llegó a main dentro de una promoción de develop que
venía a por otra cosa, y el 2026-12-04 se apagó allí hasta que se decida
soltarla: sin ningún rol con el permiso, las rutas responden 403 a todo el
mundo y la pantalla no se puede alcanzar.

Las dos filas siguen en la tabla a propósito. Quitarlas haría que cada
``Depends(require_console_principal("schedules:read"))`` reventara al importar,
que es ruido y no seguridad; y encenderla otra vez es devolver los roles de
``agents:read`` y ``agents:write`` a estas dos filas, nada más.

La copia de la consola (``apps/console/src/lib/permissions.ts``) la vigila
``apps/console/src/lib/__tests__/permissions.test.ts``.
"""

from __future__ import annotations

import pytest

from nexus_api.core.console_auth import PERMISSIONS, permissions_for
from nexus_api.db.models.partner_membership import PartnerRole


@pytest.mark.parametrize("permission", ["schedules:read", "schedules:write"])
def test_no_role_can_reach_routines(permission: str) -> None:
    assert PERMISSIONS[permission] == frozenset()
    for role in PartnerRole:
        assert permission not in permissions_for(role.value), role.value


def test_they_are_their_own_permissions_not_an_alias() -> None:
    """Si un día una rutina deja de ser cosa del builder, se cambia una fila.
    Y encenderla otra vez también: por eso las filas no se borran."""
    assert "schedules:read" in PERMISSIONS
    assert "schedules:write" in PERMISSIONS
