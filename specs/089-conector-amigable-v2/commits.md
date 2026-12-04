# Guion de commits: spec 089, conector Amigable Cobro v2 (T053)

> **Ya ejecutado.** Los cinco commits de este primer guion están en `develop` desde el PR 88 (2026-12-03). No se vuelven a ejecutar: con la enmienda pendiente, el 1 y el 2 se llevan sus archivos con los mensajes de la 089 original. Para la enmienda, ve a la sección [«Enmienda 2026-12-03»](#enmienda-2026-12-03-saldo-sin-ceros-mudos-y-una-traza-por-llamada-t079), al final.

Lo ejecuta Luis en el worktree `089-conector-amigable-v2` (rama `089-conector-amigable-v2`): pega cada bloque en la terminal, de uno en uno.

- Son cinco commits, uno por unidad.
- Ningún archivo está repartido entre dos unidades, así que cada `git add` se lleva el archivo entero, sin parches.
- En cada bloque, `git add` y `git commit` van unidos con `&&`: si una ruta falla, ese commit no se hace.

**Los cinco suben juntos.** Lo probado es el conjunto, no cada commit por separado. Si se sube solo una parte:

- **Sin el 3:** la herramienta de abono funciona, porque si no encuentra `claim_key` paga directamente. Pero pierde «una vez por turno».
- **Sin el 5:** el catálogo no tiene las cuatro filas, así que la consola y el permiso por agente no las ven. Además, el alta de partners con la semilla de cobranza falla con «Tools not in catalog».

## Comprobado al prepararlo (2026-12-03)

- **Lint:** `./scripts/verify.sh lint` (ruff y `mypy --strict` sobre los cuatro paquetes).
- **`apps/mcp/tests`:** 400 en verde.
- **Worker entero:** 1297 en verde, con `--with lupa` y la base `nexus_test_089`.
- **API, lo tocado:** 465 en verde y 1 saltada. La saltada es `test_37_customer_axis_contract.py:86` (`inventario_v1`), que ya se saltaba antes.
- **API, barrido amplio:** 4721 en verde y la misma saltada. Cubre `tests/isolation` entero y lo que recorre el registro o el catálogo. Aparte, 287 pruebas más de lo que enumera `billing.*` o renderiza la semilla de cobranza.
  - **Rojos que eran de la 089 (corregidos):**
    - `test_44` (garantía 9) pedía su caso o su razón para las cuatro nuevas;
    - el fixture de catálogo de `test_partner_auto_provisioning.py` no las tenía.
  - **Rojo anterior a la 089, depende del orden:** `test_060_connector_partner_access.py::test_the_turn_never_offers_a_connector_its_partner_lost`.
    - Falla corriendo su archivo solo, también en la base (`develop` 92fce6e0) y con una base de datos nueva.
    - Dentro de `tests/isolation` entero, pasa.
- **Catálogo:**
  - Migración 0247: `upgrade`, `downgrade -1` y `upgrade` otra vez, sobre `nexus_test_089`.
  - En las cinco filas que ya existían solo cambian la descripción y los esquemas. `read_only`, `destructive`, `side_effects`, `requires_consent`, `default_mode`, `capability_tags` y el servidor quedan como los dejaron la 0045, la 0046 y la 0059.
- **Contrato y capacidades:**
  - `scripts/export_openapi.py --check`: sin cambios en el contrato de la app móvil.
  - `docs/companion/capabilities.yaml` carga con `load_capabilities()`.
- **Coordinación:** `develop` no se ha movido desde 92fce6e0, y ningún otro worktree usa la 0247.
- **Seguridad:** `/cso` sobre el diff ([cso.md](cso.md)), sin nada HIGH ni CRITICAL introducido.

## Guion

```bash
cd /Users/lmatos/Workspace/nexus/.claude/worktrees/089-conector-amigable-v2
```

```bash
# 1. La especificación: spec, plan, investigación, modelo de datos, contratos,
#    guía de validación, lista de calidad, tareas, /cso y este guion.
git add specs/089-conector-amigable-v2 && \
git commit -m "docs(specs): add spec 089 for the amigable cobro v2 connector"
```

```bash
# 2. Conector: totales oficiales, saldo por cliente, abono global, y listados que
#    no repiten cuentas y avisan cuando no están completos (T002, T011–T013,
#    T015–T017, T020–T021, T025–T026, T030–T031, T040, T042, T045).
#    test_44 (garantía 9): las cuatro nuevas leen cuentas del negocio, no un agente.
git add \
  apps/mcp/src/nexus_mcp/servers/amigable_cobro/client.py \
  apps/mcp/src/nexus_mcp/servers/amigable_cobro/schemas.py \
  apps/mcp/src/nexus_mcp/servers/amigable_cobro/tools.py \
  apps/mcp/tests/_amigable_support.py \
  apps/mcp/tests/test_amigable_cobro_v2_unit.py \
  apps/mcp/tests/test_amigable_cobro_tools_unit.py \
  apps/mcp/tests/test_registry_unit.py \
  apps/api/tests/isolation/test_51_new_tools_take_no_end_customer.py \
  apps/api/tests/isolation/test_44_agent_within_client.py \
  apps/worker/tests/unit/test_readonly_tool_filter.py && \
git commit -m "feat(amigable): add portfolio totals, client balance and global payment" \
  -m "listings dedupe accounts, stop at 40 pages and say when they are incomplete"
```

```bash
# 3. Worker: el abono se ejecuta una sola vez por turno (T041).
git add \
  apps/worker/src/nexus_worker/runtime/turn_effects.py \
  apps/api/tests/integration/test_089_global_payment_once.py \
  docs/consola-lite.md && \
git commit -m "feat(worker): run the global payment once per turn with claim_key"
```

```bash
# 4. Reconectar no borra el dominio de Amigable (T035–T037, T050).
git add \
  apps/api/src/nexus_api/services/connectors/service.py \
  apps/api/src/nexus_api/services/connectors/seeds/amigable_cobro.yaml \
  apps/api/tests/integration/connectors/test_reconnect_keeps_endpoint_meta.py \
  docs/partner-integration.md \
  docs/companion/capabilities.yaml && \
git commit -m "fix(connectors): keep undeclared endpoint_meta keys on reconnect"
```

```bash
# 5. Catálogo, semilla y nombres en la consola (T010, T046–T048). El alta de
#    partners renderiza la semilla, así que su fixture de catálogo lleva las cuatro.
git add \
  apps/api/alembic/data/0247_amigable_cobro_v2.json \
  apps/api/alembic/versions/0247_amigable_cobro_v2.py \
  apps/api/tests/isolation/test_089_billing_tools_sweep.py \
  apps/api/tests/integration/test_partner_auto_provisioning.py \
  apps/api/src/nexus_api/api/console/capability_names.py \
  apps/api/src/nexus_api/services/templating/seeds/cobranza_v1.yaml && \
git commit -m "feat(catalog): add the amigable cobro v2 tools and seed rules in 0247"
```

```bash
# Solo debe quedar .claude/launch.json, que no es de la 089.
git status --short
```

## Después

**Fase 10, pendiente (T060–T066).** Necesita la API real de Amigable, la sesión de Luis en el panel y el despliegue. Va en este orden:

1. T060, tras fusionar en `develop`. **Bloquea el PR a `main`.**
2. T061, tras T060.
3. T063 a T066, tras el PR a `main`.

**Lo que llega a Mouna y cuándo:**

- Las cuatro herramientas nuevas y el bloque de reglas, solo con T063–T065.
- Las cinco refrescadas cambian con el despliegue: en staging al fusionar en `develop`, y para Mouna al llegar a `main`, con su prompt de hoy. Desde ese momento:
  - `list_overdue` recorre el listado (unas 9 peticiones por llamada, antes 1);
  - `get_debtor_by_phone` y `get_my_debt` fallan si `/resumen` no contesta;
  - `create_account` pide `force` si el listado sale incompleto.
- T060 comprueba en el host de Mouna que `/resumen` responde y cuánto tarda el recorrido.

**Abierto para Luis, fuera de la 089:**

- **`base_url` libre** (`cso.md`, P1): Luis aceptó el riesgo por ahora (2026-12-03). La spec de la lista de hosts queda para más adelante.
- **Las escrituras POST que ya existían reintentan** tras un 5xx o un fallo de red, y pueden duplicar (`cso.md`, P2).
- **`test_060` depende del orden:** falla con su archivo solo y pasa con la carpeta entera, ya en `develop` y sin relación con la 089. Si `ci` lo reparte en otro shard, puede salir en rojo de camino a `main`.

---

# Enmienda 2026-12-03: saldo sin ceros mudos y una traza por llamada (T079)

Lo ejecuta Luis en el mismo worktree, que ya está en la rama `089-enmienda-saldo-y-trazas`, creada desde `origin/develop` d947da25 y sin upstream. Son dos commits, y ningún archivo se reparte entre los dos.

## Comprobado al prepararlo (2026-12-03)

- **Lint:** `./scripts/verify.sh lint` en verde (ruff y `mypy --strict`, los cuatro paquetes).
- **`apps/mcp/tests` entero:** 416 en verde. Las pruebas nuevas o reescritas de la enmienda se vieron antes en rojo, también la de la llamada cancelada (salía `ok`).
- **API:** 4839 en verde y 1 saltada (`inventario_v1`, ya saltada antes). Cubre `tests/isolation` entero y todo lo que nombra el conector o la cobranza, también `test_089_global_payment_once.py`. El catálogo no cambia (ni esquemas ni descripciones), así que no hay migración.
- **Worker:** 87 en verde, con `--with lupa`: `test_cobranza_reminder_cron.py`, `test_readonly_tool_filter.py`, `test_intent_tool_filter.py`, `test_bootstrap_split.py`, `test_dispatcher_admin_gate.py` y `test_outbound_routing.py`.
- **Logs Insights:** las consultas del runbook, comprobadas contra `/nexus/prod/runner`; compilan. La línea `amigable_cobro.call` todavía no existe en prod, así que sin datos.
- **Seguridad:** `/cso` del diff en `cso.md` («Enmienda 2026-12-03»). 0 HIGH; un LOW informativo sobre `get_my_debt`.
- **Sin probar contra la API real:** Amigable no acepta hoy conexiones desde AWS. T060 lo valida cuando las acepte, y con él la búsqueda en el ranking (R1).
- **Sin aprobar:** 2.4 y 2.5 se decidieron sin Luis; la spec lo dice en su encabezado.

## Guion

```bash
cd /Users/lmatos/Workspace/nexus/.claude/worktrees/089-conector-amigable-v2 && git branch --show-current
```

```bash
# 1. La enmienda de la spec: requisitos 2.4, 2.5 y 7, las tareas T070–T079,
#    el contrato, el /cso y este guion.
git add specs/089-conector-amigable-v2 && \
git commit -m "docs(specs): amend spec 089 with ranking lookups and a per-call trace"
```

```bash
# 2. El código, sus pruebas y el runbook con las consultas de Logs Insights.
git add \
  apps/mcp/src/nexus_mcp/servers/amigable_cobro/trace.py \
  apps/mcp/src/nexus_mcp/servers/amigable_cobro/client.py \
  apps/mcp/src/nexus_mcp/servers/amigable_cobro/tools.py \
  apps/mcp/tests/_amigable_support.py \
  apps/mcp/tests/test_amigable_cobro_v2_unit.py \
  apps/mcp/tests/test_amigable_cobro_trace_unit.py \
  docs/runbooks/amigable-cobro.md && \
git commit -m "fix(amigable): find clients in the full ranking and trace every billing call" \
  -m "an unknown balance is an error, never a zero"
```

```bash
# No debe quedar nada de la enmienda.
git status --short
```

```bash
git push -u origin 089-enmienda-saldo-y-trazas
```
