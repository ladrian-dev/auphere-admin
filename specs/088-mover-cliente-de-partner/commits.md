# Guion de commits: spec 088

Rama `088-mover-cliente-de-partner-impl`, sobre `develop` d947da25. Se ejecuta desde la raíz del worktree (`.claude/worktrees/focused-mclaren-677d7e`), un bloque detrás de otro.

El orden es el que deja cada commit compilando. Hay tres archivos que necesitan dos unidades a la vez; van en la primera que los usa:
- `services/wallet/bags.py` (`hand_over` y `bag_spend`) va en el traslado, con los dos lectores de la consola lite que piden todo el historial.
- `schemas/billing.py` va en el traslado; el campo `partner_id` de los pagos lo rellena la migración.
- `core/partner_context.py` (`partner_declared`) va en el traslado.
- `services/client_access.py` va en el traslado: `close_everyone` deja fuera a las personas del cliente al trasladarlo, y la regla de volver a invitar a una persona retirada es la que deja al destino reinvitarlas (I23, T099). Su prueba, `test_088_reinvite.py`, usa los ayudantes de `tests/_move_088.py`.

Las pruebas que necesitan el cobro nuevo (`test_088_alerts.py` y `test_088_move_as_production_role.py`) van con el cobro o detrás. `test_088_move_as_production_role.py` usa además los ayudantes de `test_088_migration.py` (commit 2) y de `test_088_repair_closes_origin.py` (commit 3).

`HANDOFF.md`, en la raíz del worktree, es el relevo entre sesiones: no va en ningún commit.

## 1. La spec

```bash
git add specs/088-mover-cliente-de-partner
git commit -m "docs(088): add the spec, plan and tasks to move a client between partners"
```

## 2. La migración

```bash
git add apps/api/alembic/versions/0248_client_partner_move.py \
  apps/api/src/nexus_api/db/models/tenant_payment.py \
  apps/api/tests/integration/test_088_migration.py \
  apps/api/tests/unit/connectors/test_availability_rule.py
git commit -m "feat(db): enforce one partner per client and record each payment's partner"
```

## 3. El traslado, la asignación y la reparación

```bash
git add apps/api/src/nexus_api/services/client_ownership.py \
  apps/api/src/nexus_api/services/client_access.py \
  apps/api/src/nexus_api/api/console/client_access.py \
  apps/api/src/nexus_api/api/admin/partner_move.py \
  apps/api/src/nexus_api/api/admin/__init__.py \
  apps/api/src/nexus_api/api/admin/tenants.py \
  apps/api/src/nexus_api/api/admin/partners.py \
  apps/api/src/nexus_api/api/admin/operator.py \
  apps/api/src/nexus_api/core/partner_context.py \
  apps/api/src/nexus_api/services/tenant_lifecycle.py \
  apps/api/src/nexus_api/api/console/companion.py \
  apps/api/src/nexus_api/schemas/billing.py \
  apps/api/src/nexus_api/services/wallet/bags.py \
  apps/api/src/nexus_api/api/console/lite/usage.py \
  apps/api/src/nexus_api/services/lite_home.py \
  apps/api/tests/_move_088.py \
  apps/api/tests/integration/test_088_ownership.py \
  apps/api/tests/integration/test_088_operator_money.py \
  apps/api/tests/integration/test_088_preview.py \
  apps/api/tests/integration/test_088_move.py \
  apps/api/tests/integration/test_088_admin_endpoints.py \
  apps/api/tests/integration/test_088_blockers.py \
  apps/api/tests/integration/test_088_reinvite.py \
  apps/api/tests/isolation/test_088_move_console_sweep.py \
  apps/api/tests/isolation/test_088_origin_credentials.py \
  apps/api/tests/isolation/test_088_one_owner.py \
  apps/api/tests/isolation/test_088_destination_connectors.py \
  apps/api/tests/isolation/test_088_repair_closes_origin.py \
  apps/api/tests/isolation/test_088_people_during_move.py
git commit -m "feat(admin): move a client between partners with preview, assignment and repair"
```

## 4. El cobro sigue al cliente

```bash
git add apps/api/src/nexus_api/metering/wallet.py \
  apps/api/src/nexus_api/services/wallet/turns.py \
  apps/api/src/nexus_api/services/wallet/schedules.py \
  apps/api/src/nexus_api/services/wallet/usage_lines.py \
  apps/api/src/nexus_api/services/wallet/alerts.py \
  apps/api/src/nexus_api/services/manual_payments.py \
  apps/api/src/nexus_api/api/admin/tenant_payments.py \
  apps/api/src/nexus_api/api/admin/unlimited_consumption.py \
  apps/worker/src/nexus_worker/metering/consumer.py \
  apps/worker/tests/unit/test_088_partner_resolution.py \
  apps/api/tests/integration/test_088_metering_owner.py \
  apps/api/tests/integration/test_088_payments.py \
  apps/api/tests/integration/test_088_bag_reads.py \
  apps/api/tests/integration/test_088_would_stop.py \
  apps/api/tests/integration/test_088_alerts.py \
  apps/api/tests/integration/improvement/test_suggestions.py \
  apps/api/tests/integration/test_build_line_metering.py \
  apps/api/tests/integration/test_channel_debit_once.py \
  apps/api/tests/integration/test_unlimited_consumption.py \
  apps/api/tests/integration/wallet/test_tests_on_the_bag.py \
  apps/api/src/nexus_api/api/console/client_bags.py \
  apps/api/src/nexus_api/api/console/wallet.py \
  apps/api/tests/integration/test_console_wallet.py \
  apps/api/tests/integration/test_088_bags_owner.py \
  apps/api/tests/integration/test_088_mouna_shape.py \
  apps/api/tests/integration/test_088_repair_keys.py \
  apps/api/tests/integration/test_088_repair_signup_links.py \
  apps/api/tests/integration/test_088_move_signup_links.py \
  apps/api/tests/integration/test_088_lock_order.py \
  apps/api/tests/isolation/test_088_repair_needs_move.py
git commit -m "feat(billing): charge the client's current owner after a move"
```

## 5. El traslado con el usuario de producción

```bash
git add apps/api/tests/isolation/test_088_move_as_production_role.py \
  apps/api/tests/isolation/test_088_bags_cross_partner.py
git commit -m "test(isolation): run the partner move as aurora's non-superuser owner"
```

## 6. El panel

```bash
git add "apps/admin/src/lib/backend.ts" \
  "apps/admin/src/lib/partner-move.ts" \
  "apps/admin/src/lib/action-result.ts" \
  "apps/admin/src/lib/__tests__/partner-move.test.ts" \
  "apps/admin/src/app/(dashboard)/tenants/actions.ts" \
  "apps/admin/src/app/(dashboard)/tenants/new/actions.ts" \
  "apps/admin/src/app/(dashboard)/tenants/__tests__/partner-move-actions.test.ts" \
  "apps/admin/src/app/(dashboard)/tenants/[id]/billing/page.tsx" \
  "apps/admin/src/app/(dashboard)/tenants/[id]/billing/billing-form.tsx" \
  "apps/admin/src/app/(dashboard)/tenants/[id]/billing/move-dialog.tsx" \
  "apps/admin/src/app/(dashboard)/tenants/[id]/billing/unlimited-card.tsx" \
  "apps/admin/src/app/(dashboard)/tenants/[id]/billing/__tests__/billing-form.test.tsx" \
  "apps/admin/src/app/(dashboard)/tenants/[id]/billing/__tests__/billing-page.test.tsx" \
  "apps/admin/src/app/(dashboard)/tenants/[id]/billing/__tests__/move-dialog.test.tsx" \
  "apps/admin/src/app/(dashboard)/tenants/[id]/billing/__tests__/unlimited-card.test.tsx" \
  "apps/admin/src/app/(dashboard)/partners/actions.ts" \
  "apps/admin/src/app/(dashboard)/partners/[id]/_sections/client-links.tsx"
git commit -m "feat(admin): move a client from billing with a preview dialog"
```

## 7. Ponerse al día con develop

develop avanzó a `dbbab960` (PR 91) y trae `0249_horas_y_avisos`, que también cuelga de `0247_amigable_cobro_v2`. Sin este paso, Alembic tendría dos cabezas. La migración de la 088 pasa a llamarse `0250_client_partner_move` y cuelga de la 0249. Ensayado en un worktree temporal: una sola cabeza y las pruebas de la migración en verde.

Lo que sigue vale si develop sigue en `dbbab960`, como el 2026-12-04. Si ha avanzado, mira primero que la última migración siga siendo la 0249:

```bash
git fetch origin develop
git rev-parse --short origin/develop
git ls-tree --name-only origin/develop apps/api/alembic/versions/ | tail -3
```

```bash
git merge origin/develop
```

El único conflicto está en los imports de `apps/api/src/nexus_api/api/admin/tenants.py`. Se quedan las dos líneas, en este orden (el de isort, y el ensayado): primero `from nexus_api.services import client_ownership` (la 088) y después `from nexus_api.services.business.clock import load_clock` (develop). Después:

```bash
git add apps/api/src/nexus_api/api/admin/tenants.py
git commit --no-edit
```

El renumerado:

```bash
git mv apps/api/alembic/versions/0248_client_partner_move.py \
  apps/api/alembic/versions/0250_client_partner_move.py
sed -i '' \
  -e 's/^Revision ID: 0248_client_partner_move$/Revision ID: 0250_client_partner_move/' \
  -e 's/^Revises: 0247_amigable_cobro_v2$/Revises: 0249_horas_y_avisos/' \
  -e 's/^revision: str = "0248_client_partner_move"$/revision: str = "0250_client_partner_move"/' \
  -e 's/= "0247_amigable_cobro_v2"$/= "0249_horas_y_avisos"/' \
  apps/api/alembic/versions/0250_client_partner_move.py
sed -i '' \
  -e 's/^_BEFORE = "0247_amigable_cobro_v2"$/_BEFORE = "0249_horas_y_avisos"/' \
  -e 's/^_AFTER = "0248_client_partner_move"$/_AFTER = "0250_client_partner_move"/' \
  apps/api/tests/integration/test_088_migration.py
git diff apps/api/alembic/versions/0250_client_partner_move.py apps/api/tests/integration/test_088_migration.py
(cd apps/api && uv run alembic heads)
```

`alembic heads` tiene que dar una sola línea, `0250_client_partner_move (head)`. El diff son cuatro líneas en el módulo y dos en la prueba. La prueba de isolation que ejecuta el relleno (`test_088_move_as_production_role.py`) carga el módulo a través de `_AFTER` y no hay que tocarla.

```bash
git add apps/api/alembic/versions/0250_client_partner_move.py \
  apps/api/tests/integration/test_088_migration.py
git commit -m "chore(db): chain the partner move migration after 0249"
```

Las menciones a «la 0248» en comentarios, docstrings y documentos de la spec se quedan como están. Son prosa: tras este commit, esa migración se llama 0250.

Después de fusionar, el lint (sobre el árbol fusionado no se ha pasado nunca) y, con una base propia, una suite a la vez:

```bash
./scripts/verify.sh lint
```

```bash
cd apps/api
NEXUS_DATABASE_URL=<base propia> uv run pytest tests/integration/test_088_migration.py
NEXUS_DATABASE_URL=<base propia> uv run pytest tests/integration/test_091_migration.py
NEXUS_DATABASE_URL=<base propia> uv run pytest tests/isolation/test_088_move_as_production_role.py
```

`test_091_migration.py` viene de develop. Baja hasta la 0247, así que ahora pasa por la 0250, y comprueba que queda una sola cabeza. No se ha ejecutado en el ensayo.

## Comprobación

Lo que no va en ningún commit:

- `HANDOFF.md`, en la raíz del worktree: es el relevo entre sesiones.
- `apps/admin/tsconfig.tsbuildinfo`, la caché de `tsc`. Si aparece:

```bash
git checkout -- apps/admin/tsconfig.tsbuildinfo
```

Al final, `git status --short` solo puede mostrar `?? HANDOFF.md`.
