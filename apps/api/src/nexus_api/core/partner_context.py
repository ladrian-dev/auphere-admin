"""Partner context — puerta RLS del libro Fase 3.

Cuarta dimensión de aislamiento, junto a ``app.tenant_id``,
``app.operator_id`` y ``app.principal_id``. El libro
(``partner_wallets``, ``partner_allocations``, ``usage_ledger``) se
filtra por ``partner_id``. Un request que olvide llamar a
:func:`apply_partner_to_session` ve **cero filas**: las policies leen
``current_setting('app.partner_id', true)`` y tratan el valor ausente
como un no-encaje. Fail-closed, no fail-open.

No es el principal de consola. Dos miembros del mismo partner leen el
mismo libro; un miembro de otro partner no ve ni que existe.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.core.errors import IsolationViolation

_current_partner: ContextVar[str | None] = ContextVar("current_partner", default=None)


def get_current_partner() -> str | None:
    return _current_partner.get()


def require_current_partner() -> str:
    partner_id = _current_partner.get()
    if partner_id is None:
        raise IsolationViolation(
            "No partner_id in context — a partner-wallet table was reached "
            "outside a partner-scoped request."
        )
    return partner_id


@contextmanager
def partner_context(partner_id: str) -> Iterator[str]:
    token = _current_partner.set(partner_id)
    try:
        yield partner_id
    finally:
        _current_partner.reset(token)


async def apply_partner_to_session(
    session: AsyncSession,
    partner_id: object,
    *,
    principal_id: str | None = None,
    workstation_manager: bool = False,
) -> None:
    """Fija ``app.partner_id`` y baja al rol ``nexus_app`` para esta transacción.

    Todo va en **una sola sentencia**, igual que ``apply_tenant_to_session`` /
    ``apply_principal_to_session``. ``is_local=true`` descarta el valor en el
    COMMIT/ROLLBACK.

    ``principal_id`` y ``workstation_manager`` son los dos GUC del puesto de
    trabajo (spec 002): ``partner_devices`` se ve por la persona dueña o, si la
    dependencia de consola lo fija por tener ``workstation:write``, por gestor.
    Sin ninguno de los dos, esa tabla no devuelve filas — fail-closed, no
    fail-open. Se vacían siempre para que no se hereden de otra petición.
    """
    await session.execute(
        text(
            "SELECT set_config('app.partner_id', :pid, true), "
            "       set_config('app.principal_id', :principal, true), "
            "       set_config('app.workstation_manager', :manager, true), "
            "       set_config('app.is_admin', '', true), "
            "       set_config('role', 'nexus_app', true)"
        ),
        {
            "pid": str(partner_id),
            "principal": principal_id or "",
            "manager": "true" if workstation_manager else "",
        },
    )


@asynccontextmanager
async def partner_declared(
    session: AsyncSession, partner_id: object, *, workstation_manager: bool = False
) -> AsyncIterator[None]:
    """Nombra el partner de esta transacción **sin dejar el rol de plataforma**,
    solo mientras dura el bloque. El gemelo de ``declare_tenant``.

    Para el código de plataforma (el panel) que, dentro de su transacción y con
    el rol de conexión, lee filas de UN partner en tablas que la RLS filtra por
    ``app.partner_id`` (``workflow_packs``, ``partner_allocations``,
    ``partner_model_allowlist``…) y después sigue escribiendo como plataforma:
    :func:`apply_partner_to_session` bajaría a ``nexus_app`` para el resto de la
    transacción. En local el rol de conexión es superusuario y no ve la
    diferencia; en Aurora es el dueño de las tablas sin ``BYPASSRLS`` y ``FORCE``
    le aplica las políticas: sin el GUC, la lectura ve cero filas y sin error.

    ``workstation_manager`` abre además ``partner_devices`` (las máquinas del
    partner, como las ve quien las gestiona). Cada consulta sigue filtrando por
    ``partner_id`` ella misma. Al salir deja los dos GUC como estaban; si algo
    falla dentro, la transacción se pierde y el ``SET LOCAL`` con ella.
    """
    previous = (
        await session.execute(
            text(
                "SELECT coalesce(current_setting('app.partner_id', true), ''), "
                "       coalesce(current_setting('app.workstation_manager', true), '')"
            )
        )
    ).one()
    await session.execute(
        text(
            "SELECT set_config('app.partner_id', :pid, true), "
            "       set_config('app.workstation_manager', :manager, true)"
        ),
        {"pid": str(partner_id), "manager": "true" if workstation_manager else ""},
    )
    yield
    await session.execute(
        text(
            "SELECT set_config('app.partner_id', :pid, true), "
            "       set_config('app.workstation_manager', :manager, true)"
        ),
        {"pid": previous[0], "manager": previous[1]},
    )


async def apply_admin_to_session(session: AsyncSession) -> None:
    """Fija ``app.is_admin`` para esta transacción. Sin BYPASSRLS.

    FORCE + policy ``app.is_admin``. No baja a ``nexus_app``: ese rol no
    tiene ``operator_auth`` ni escribe ``audit_log`` de plataforma
    (tenant_id NULL). El GUC basta para que FORCE deje ver las filas.
    ``app.partner_id`` se vacía: la cookie de overlay no es un GUC de partner.
    """
    await session.execute(
        text(
            "SELECT set_config('app.is_admin', 'true', true), "
            "       set_config('app.partner_id', '', true)"
        )
    )


__all__ = [
    "apply_admin_to_session",
    "apply_partner_to_session",
    "get_current_partner",
    "partner_context",
    "partner_declared",
    "require_current_partner",
]
