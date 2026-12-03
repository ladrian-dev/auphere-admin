"""Spec 091, T060 — una sola escritura de la zona y del formato (requisitos 7.3 y 1.7).

Barrido con ``ast`` de ``apps/*/src``: toda escritura de ``.timezone`` o de
``.time_format`` —una asignación, un ``setattr``, un ``.values(...)`` o un
constructor de ``Tenant``/``BusinessProfile``— tiene que estar en un inventario
cerrado. Fuera de él, la prueba sale en rojo.

- ``set_business_zone`` es la única que **cambia** la zona de un negocio: escribe
  ``tenants.timezone`` y ``business_profiles.timezone`` en la misma operación,
  recompila y avisa al worker (research D9).
- ``set_business_clock`` es la única que escribe ``business_profiles.time_format``.
- Lo demás son **altas** (nace el negocio o nace su ficha, con la zona que ya
  tiene) o escrituras de otro modelo con un campo del mismo nombre.

Sin tipos, el barrido no sabe si ``x.timezone`` es de un ``Tenant``: por eso
anota **toda** asignación a esos dos atributos, y la de otro modelo entra en el
inventario con su motivo. Un ``setattr`` con la clave en una variable solo se
anota si el objeto se llama como un negocio o una ficha (``tenant``,
``profile``): los demás ``setattr`` dinámicos del código son de otras tablas.

El inventario es cerrado por los dos lados: un sitio nuevo falla, y uno que
desaparece también (se quita de aquí en el mismo cambio). Y tiene techo.

_Requisitos: 7.3, 1.7_
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

APPS = Path(__file__).resolve().parents[3]
FIELDS = frozenset({"timezone", "time_format"})
MODELS = frozenset({"Tenant", "BusinessProfile"})
#: Un ``setattr(obj, clave, …)`` con la clave en una variable cuenta si ``obj`` se
#: llama como un negocio o una ficha.
_BUSINESS_NAME = re.compile(r"(tenant|profile)", re.IGNORECASE)


@dataclass(frozen=True, order=True)
class Site:
    """Un sitio que escribe: archivo (desde ``apps/``), función, forma y destino."""

    path: str
    scope: str
    kind: str
    target: str


#: El inventario cerrado, con el motivo de cada sitio.
INVENTORY: dict[Site, str] = {
    # ── las dos escrituras ───────────────────────────────────────────────────
    Site(
        "api/src/nexus_api/services/business/profile_edits.py",
        "set_business_zone",
        "assign",
        "tenant.timezone",
    ): "la única escritura de la zona del negocio (research D9)",
    Site(
        "api/src/nexus_api/services/business/profile_edits.py",
        "set_business_zone",
        "assign",
        "profile.timezone",
    ): "la misma operación escribe la ficha (requisito 7.1)",
    Site(
        "api/src/nexus_api/services/business/profile_edits.py",
        "set_business_clock",
        "assign",
        "profile.time_format",
    ): "la única escritura del formato elegido (data-model §4b)",
    # ── altas: nace el negocio ───────────────────────────────────────────────
    Site(
        "api/src/nexus_api/api/admin/tenants.py", "create_tenant", "Tenant(kw)", "timezone"
    ): "alta desde el panel; aún sin ficha (``ensure_profile`` copiará la zona)",
    Site(
        "api/src/nexus_api/services/partner_clients.py",
        "provision_partner_client",
        "Tenant(kw)",
        "timezone",
    ): "alta por la API del partner y la consola de antes; aún sin ficha",
    Site(
        "api/src/nexus_api/services/tenant_lifecycle.py", "create_client", "Tenant(kw)", "timezone"
    ): "alta de la consola nueva; la ficha nace en la misma transacción con la misma zona",
    # ── altas: nace la ficha ─────────────────────────────────────────────────
    Site(
        "api/src/nexus_api/services/business/profile.py",
        "create_profile",
        "BusinessProfile(kw)",
        "timezone",
    ): "la ficha del alta de la consola nueva, con la zona del negocio que nace con ella",
    Site(
        "api/src/nexus_api/services/business/section_write.py",
        "ensure_profile",
        "BusinessProfile(kw)",
        "timezone",
    ): "la ficha de un cliente de antes de la 047: copia ``tenants.timezone``",
    # ── no es la zona de un negocio ──────────────────────────────────────────
    Site(
        "api/src/nexus_api/api/console/workflow.py", "_sync_cron", "assign", "existing.timezone"
    ): "la zona del cron de un flujo, no la del negocio",
    Site(
        "api/src/nexus_api/services/business/profile_edits.py",
        "update_basics",
        "setattr(dyn)",
        "profile",
    ): "los demás datos básicos: ``timezone`` y ``time_format`` hacen ``continue`` antes",
}
#: El techo: subirlo es una decisión, no un efecto de añadir una línea arriba.
CEILING = 10


def _name(func: ast.expr) -> str | None:
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return None


def _dict_key(key: ast.expr | None) -> str | None:
    """La clave de un ``.values({...})`` si es uno de los dos campos: el nombre
    (``"timezone"``) o la columna (``Tenant.timezone``)."""
    if isinstance(key, ast.Constant) and key.value in FIELDS:
        return str(key.value)
    if isinstance(key, ast.Attribute) and key.attr in FIELDS:
        return ast.unparse(key)
    return None


def _targets(node: ast.Assign | ast.AugAssign | ast.AnnAssign) -> Iterator[ast.expr]:
    stack: list[ast.expr] = list(node.targets) if isinstance(node, ast.Assign) else [node.target]
    while stack:
        target = stack.pop()
        if isinstance(target, ast.Tuple | ast.List):
            stack.extend(target.elts)
        else:
            yield target


def sites_in(source: str, path: str) -> list[Site]:
    """Las escrituras de ``timezone``/``time_format`` de un módulo."""
    found: list[Site] = []

    def visit(node: ast.AST, scope: tuple[str, ...]) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                visit(child, (*scope, child.name))
                continue
            where = ".".join(scope) or "<module>"
            if isinstance(child, ast.Assign | ast.AugAssign | ast.AnnAssign):
                for target in _targets(child):
                    if isinstance(target, ast.Attribute) and target.attr in FIELDS:
                        found.append(Site(path, where, "assign", ast.unparse(target)))
            if isinstance(child, ast.Call):
                name = _name(child.func)
                if name in MODELS or name == "values":
                    found.extend(
                        Site(path, where, f"{name}(kw)", kw.arg)
                        for kw in child.keywords
                        if kw.arg in FIELDS
                    )
                if name == "values":
                    for arg in child.args:
                        if isinstance(arg, ast.Dict):
                            found.extend(
                                Site(path, where, "values(dict)", field)
                                for key in arg.keys
                                if (field := _dict_key(key)) is not None
                            )
                if name == "setattr" and len(child.args) >= 2:
                    obj, key = child.args[0], child.args[1]
                    if isinstance(key, ast.Constant):
                        if key.value in FIELDS:
                            found.append(
                                Site(path, where, "setattr", f"{ast.unparse(obj)}.{key.value}")
                            )
                    elif _BUSINESS_NAME.search(ast.unparse(obj)):
                        found.append(Site(path, where, "setattr(dyn)", ast.unparse(obj)))
            visit(child, scope)

    visit(ast.parse(source, filename=path), ())
    return found


def _sweep() -> tuple[int, list[Site]]:
    files = sorted(APPS.glob("*/src/**/*.py"))
    found: list[Site] = []
    for file in files:
        rel = file.relative_to(APPS).as_posix()
        found.extend(sites_in(file.read_text(encoding="utf-8"), rel))
    return len(files), found


def test_every_write_of_the_zone_or_the_format_is_in_the_inventory() -> None:
    parsed, found = _sweep()
    assert parsed > 500, f"the sweep read only {parsed} files: is APPS={APPS} right?"
    new = sorted(set(found) - set(INVENTORY))
    assert not new, (
        "a new place writes the business's zone or time format. Go through "
        "profile_edits.set_business_zone / set_business_clock (spec 091, 7.3):\n"
        + "\n".join(f"  {s.path}::{s.scope} [{s.kind}] {s.target}" for s in new)
    )
    gone = sorted(set(INVENTORY) - set(found))
    assert not gone, "the inventory lists places that no longer exist; remove them:\n" + "\n".join(
        f"  {s.path}::{s.scope} [{s.kind}] {s.target}" for s in gone
    )


def test_the_inventory_has_a_ceiling() -> None:
    assert len(INVENTORY) <= CEILING


def test_the_writers_exist_and_are_the_only_ones_in_their_module() -> None:
    """Las dos escrituras de verdad están donde dice el inventario: si alguien las
    renombra, el barrido no puede dar por buena una función que ya no existe."""
    path = "api/src/nexus_api/services/business/profile_edits.py"
    source = (APPS / path).read_text(encoding="utf-8")
    writers = {s.scope for s in sites_in(source, path) if s.kind == "assign"}
    assert writers == {"set_business_zone", "set_business_clock"}


def test_the_sweep_sees_every_shape_of_a_write() -> None:
    """Que el barrido no sea de adorno: cada forma de escribir sale."""
    source = (
        "import sqlalchemy as sa\n"
        "def a(tenant, zone):\n"
        "    tenant.timezone = zone\n"
        "async def b(session, profile):\n"
        "    profile.time_format, other = '12h', 1\n"
        "    setattr(profile, 'timezone', 'UTC')\n"
        "def c(tenant, key, value):\n"
        "    setattr(tenant, key, value)\n"
        "    setattr(row, key, value)\n"
        "async def d(session, tid):\n"
        "    await session.execute(sa.update(Tenant).values(timezone='UTC'))\n"
        "    await session.execute(sa.update(Tenant).values({'time_format': '24h'}))\n"
        "    await session.execute(sa.update(Tenant).values({Tenant.timezone: 'UTC'}))\n"
        "    return BusinessProfile(tenant_id=tid, timezone='UTC')\n"
        "class K:\n"
        "    def e(self):\n"
        "        self.tenant.timezone = 'UTC'\n"
    )
    got = {(s.scope, s.kind, s.target) for s in sites_in(source, "x.py")}
    assert got == {
        ("a", "assign", "tenant.timezone"),
        ("b", "assign", "profile.time_format"),
        ("b", "setattr", "profile.timezone"),
        ("c", "setattr(dyn)", "tenant"),
        ("d", "values(kw)", "timezone"),
        ("d", "values(dict)", "time_format"),
        ("d", "values(dict)", "Tenant.timezone"),
        ("d", "BusinessProfile(kw)", "timezone"),
        ("K.e", "assign", "self.tenant.timezone"),
    }
