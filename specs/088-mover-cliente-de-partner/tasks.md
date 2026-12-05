---

description: "Tareas de la spec 088: mover un cliente de partner"
---

# Tasks: Mover un cliente de partner

**Input**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md), [data-model.md](data-model.md), [contracts/admin-api.md](contracts/admin-api.md), [quickstart.md](quickstart.md)

**Reglas**:
- Cada tarea cita sus requisitos (`_Requisitos: N.m_`).
- Test primero (§VII): cada fase escribe sus pruebas, las ve en rojo y después implementa. Ningún `skip`.
- Aislamiento en `apps/api/tests/isolation/`: T020–T022 (garantía 1, eje de partner) y T046 (garantía 2, rozada).
- Sin dependencias nuevas.
- Sin commits: los hace Luis con el guion de T093.
- Base propia y una suite a la vez: `NEXUS_DATABASE_URL=postgresql+asyncpg://nexus:nexus@localhost:5433/nexus_test_088`.
- Datos sintéticos; nunca datos de Mouna, ni teléfonos ni correos reales en las pruebas ni en la salida.
- Rutas relativas a `apps/api/src/nexus_api/` salvo que digan otra cosa.

**Orden**: base → fundacional → US1 → US2 → US3 → panel → pulido. El backend y las pruebas de aislamiento quedan en verde antes de tocar el panel.

## Fase 1: Base

- [X] T001 Comprobar que la 0248 sigue libre: `alembic heads` en `apps/api` y las carpetas `alembic/versions/` de los otros worktrees. Si alguien la tomó, se usa la siguiente y se cambia en `data-model.md` y `plan.md`. _Requisitos: —_
- [X] T002 Mundo de pruebas del traslado en `apps/api/tests/_move_088.py` (sin prefijo `test_`, para que pytest no lo recoja), construido con los ayudantes de `apps/api/tests/conftest.py`:
  - partner A con asignaciones antiguas (`partner_allocations` con fila) y partner A' que cobra de bolsas; partner B que cobra de bolsas (`console_v2_enabled_at` puesto y sin filas en `partner_allocations`);
  - un cliente en el origen con: una conversación con un mensaje que lleva una marca única, un contacto con otra marca, un agente con otra, un canal y un conector;
  - una persona con `client_access`, `client_memberships`, `client_phones` y una `client_invitations` pendiente;
  - una clave de API viva y otra rotada con la gracia corriendo; una máquina de A con su `device_client_links`; un `channel_signup_links` sin usar;
  - una bolsa con saldo (solo en el caso de origen con bolsas);
  - restos del origen que la spec le deja (4.3): un aviso de audiencia partner `inbox.waiting` sin atender, un apunte en `usage_ledger`, un hilo del Companion ligado al cliente y un ticket que nombra la referencia;
  - un aviso de audiencia cliente con su marca de leído.

  Devuelve los ids y las marcas. _Requisitos: 3.1, 3.2, 3.3, 4.3_

## Fase 2: Fundacional (migración, una sola respuesta y el permiso)

- [X] T010 Pruebas en rojo de la migración en `apps/api/tests/integration/test_088_migration.py`:
  - un segundo vínculo del mismo cliente con **otro** partner falla con `unique_violation` y `constraint_name = 'uq_partner_tenants_one_partner'`, por `INSERT` y por `UPDATE OF partner_id, tenant_id`;
  - el mismo partner con otra referencia del mismo cliente sigue fallando por `uq_partner_tenants_partner_tenant` (no cambia);
  - actualizar la referencia de la propia fila pasa;
  - dos conexiones que vinculan el mismo cliente a dos partners a la vez: una gana y la otra falla (el `pg_advisory_xact_lock`);
  - `tenant_payments.partner_id` existe, `uuid NULL REFERENCES partners(id) ON DELETE SET NULL`, y el relleno pone el partner del vínculo más antiguo del cliente, o `NULL` si es directo.

  _Requisitos: 1.4, 2.3, 5.4_
- [X] T011 Migración `apps/api/alembic/versions/0248_client_partner_move.py` según [data-model.md](data-model.md) §1: la función y el disparador `BEFORE INSERT OR UPDATE OF partner_id, tenant_id ON partner_tenants`, la columna `tenant_payments.partner_id` con su relleno, y el `downgrade` de las dos. La columna en `db/models/tenant_payment.py`. T010 en verde. _Requisitos: 1.4, 2.3, 5.4_
- [X] T012 La prueba de 060 con dos vínculos (D18) en `apps/api/tests/unit/connectors/test_availability_rule.py:154`: el segundo vínculo se siembra como dato heredado, saltándose el disparador (`SET LOCAL session_replication_role = replica`), y la aserción «lo más restrictivo» se queda. Una prueba nueva en el mismo archivo: sin saltárselo, el segundo vínculo falla. _Requisitos: 2.3_
- [X] T013 Barrido de las pruebas que crean vínculos (las 43 de `apps/api/tests` y `apps/worker/tests` que nombran `PartnerTenant` o `partner_tenants`), con la 0248 aplicada. Si alguna crea dos vínculos de partners distintos para un cliente sin que la prueba lo pida, se corrige el fixture; la lista queda en `research.md`. _Requisitos: 2.3_
- [X] T014 Pruebas en rojo de la pertenencia en `apps/api/tests/integration/test_088_ownership.py`:
  - `ownership_state`: sin `issues` con un vínculo solo o con los dos registros iguales; `links_disagree` con registros distintos; `no_link` con `tenants.partner_id` y sin vínculo; `owner` = el vínculo más antiguo (`ORDER BY created_at, partner_id`) o, sin vínculos, `tenants.partner_id`;
  - `owner_of(session, tenant_id)` devuelve lo mismo que `owner` y toma `FOR SHARE` sobre la fila que lee.

  _Requisitos: 2.3, 2.4_
- [X] T015 `services/client_ownership.py` (nuevo): `OwnershipState`, `ownership_state` y `owner_of`, y la excepción `OwnerChanged`. T014 en verde. _Requisitos: 2.3, 2.4_
- [X] T016 El permiso `money` en la API (D17): `require_money` en `api/admin/operator.py`, sobre `require_enabled_operator` + `has_permission(account.role, "money")`, con `403 forbidden`. Prueba en `apps/api/tests/integration/test_088_operator_money.py`: `admin` pasa; `qa_operator` y `viewer` dan 403; sin cabecera, 400. _Requisitos: 1.5_

## Fase 3: Historia 1 — Trasladar un cliente sin perder nada (P1)

**Objetivo**: el traslado completo, con la vista previa, desde la API. **Prueba independiente**: los dos casos de la historia sobre el mundo de T002.

### Pruebas (en rojo)

- [X] T020 [P] [US1] Barrido de la consola en `apps/api/tests/isolation/test_088_move_console_sweep.py` (D14), con el mundo de T002 trasladado de A a B:
  - **todas** las rutas de la consola sacadas del router (como `_console_routes()` de `tests/isolation/test_console_scope.py`), no una lista: con `{ref}`, todos los métodos con la referencia del cliente dan 404 opaco en A (como `test_other_partners_client_ref_is_an_opaque_404`) y las GET responden en B;
  - las GET sin `{ref}` de A no devuelven el `tenant_id` del cliente ni ninguna de sus marcas (mensaje, contacto, agente); las de B lo encuentran en la lista de clientes;
  - la referencia en query y en cuerpo de las rutas de A que la aceptan da 404 o no devuelve nada del cliente;
  - lo que la spec deja al origen (apunte, ticket, hilo del Companion, aviso de audiencia partner) sigue en A y no cuenta como fuga;
  - `/console/lite/*` con la persona del cliente responde y ve sus marcas;
  - se comprueba a sí mismo: una ruta falsa registrada en la prueba que devuelve una marca del cliente tiene que hacer fallar el barrido.

  _Requisitos: 4.3, 4.6, 3.2, CE-004_
- [X] T021 [P] [US1] Credenciales del origen en `apps/api/tests/isolation/test_088_origin_credentials.py`, tras el traslado:
  - barriendo **todas** las rutas de la app que dependen de `require_tenant_key` (sacadas del router, no una lista), la clave viva y la rotada en gracia reciben 401; cada una tiene su fila `tenant_key.revoke` en la auditoría; una clave que B crea para el cliente después sí funciona;
  - el enlace de la máquina de A tiene `removed_at`; barriendo todas las rutas `/device/*`, esa máquina no alcanza al cliente; `principal_presence` de A ya no ofrece `shell_local` sobre él; una máquina de B se puede enlazar con el cliente;
  - el token del enlace de alta da el mismo error que un enlace revocado;
  - una ejecución del Companion de A sobre el hilo viejo ligado al cliente arranca sin cliente: no hay fila nueva de `usage_records` con ese `tenant_id` (D15), por las dos rutas que arrancan ejecuciones (`api/console/companion.py:984` y `:2333`).

  _Requisitos: 4.4, 4.5, 4.6_
- [X] T022 [P] [US1] Una sola respuesta en `apps/api/tests/isolation/test_088_one_owner.py`: tras un traslado, una asignación y una reparación, todas estas dan el mismo partner (el destino): `partner_id_for_tenant`, `availability.partners_of`, `_partner_for` del consumidor de medición, `manual_payments.partner_of`, la resolución del vínculo de `channel_config.announce`, `resolve_mapping` (B sí, A no) y `open_client` de la persona por la web (`client_memberships`) y por la app (`client_phones`). _Requisitos: 2.3, 3.2_
- [X] T023 [P] [US1] El traslado en `apps/api/tests/integration/test_088_move.py`, en los dos casos (origen con bolsas y saldo; origen con asignaciones y sin bolsa, el de Mouna):
  - los recuentos de conversaciones, mensajes, contactos, agentes, canales, conectores, conocimiento, reservas y auditoría no cambian (3.1);
  - `audit_log` del cliente tiene `tenant.partner_moved` con el operador, origen, destino, referencias, lo cerrado y lo reparado; y `embed_audit_log` tiene `client.moved_out` en A y `client.moved_in` en B (1.6);
  - el saldo vuelve a A con su traspaso y su asiento `bag_return`, y la bolsa queda en B con saldo cero, `refill_up_to_micros IS NULL`, marcas de aviso rearmadas y `month_base_micros = month_spent_micros = 0`; `ledger.reconcile` cuadra para A y para B (4.1, 3.4);
  - sin bolsa: no se crea ninguna; B asigna saldo con `POST /console/clients/{ref}/bag/assign` y la puerta del turno la lee (3.4, escenario 5);
  - la fila de `partner_allocations` de A queda igual y B no tiene ninguna, tampoco después de una pasada de `sweep_once` del cron de renovación (`apps/worker/.../streams/wallet_renewal_cron.py`), que siembra asignaciones por `tenants.partner_id` (4.2);
  - la persona entra por la web y por la app sin invitación nueva, su invitación pendiente se acepta contra B, y su campana conserva el aviso con la marca de leído (3.2, 3.3). *Sustituido por T099 (I23, «Todas fuera, se reinvitan»): ahora la persona deja de entrar y B la vuelve a invitar;*
  - la referencia es la del origen, o la que se pasa (3.5); el consumo ilimitado no cambia (3.6);
  - el aviso `inbox.waiting` de A sobre el cliente queda con `handled_at` (D16);
  - un cliente con vínculos a A y a B se traslada a B y queda con uno solo; uno con `tenants.partner_id` y sin vínculo queda con el vínculo (2.3, 2.4);
  - A→B→A→B devuelve el saldo las tres veces: la clave de `lower()` no se repite (D3);
  - un fallo forzado en el último paso (la bolsa) deja todo como estaba y el error llega con su código (2.1, 2.2);
  - la huella de la vista previa: si entre la vista y la confirmación se crea una clave, `preview_stale` y nada cambia (D6).

  _Requisitos: 1.6, 2.1, 2.2, 2.3, 2.4, 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 4.1, 4.2, 4.3, 4.4_
- [X] T024 [P] [US1] La vista previa en `apps/api/tests/integration/test_088_preview.py`:
  - no escribe nada: el mismo volcado de las tablas de [data-model.md](data-model.md) §2 antes y después (1.1);
  - `travels` cuenta lo del cliente; `closes` cuenta las dos claves, la máquina, el enlace de alta y el saldo de ahora;
  - `keeps_answering`: `unlimited` con el ilimitado encendido; `needs_balance` sin él (6.1);
  - `not_allowed`: un conector que B tiene cerrado (060), un modelo de un agente que no está en la lista de B y una beta de canal que B no tiene; no bloquean (6.2);
  - `receipt_by_destination: true` (6.3);
  - `repairs` nombra `links_disagree` o `no_link` (2.4);
  - `ref_proposed` es la del origen; con `ref` ocupada en B, `ref_taken`; `422 invalid_ref` con una referencia que no cumple la regla del alta;
  - la huella no cambia si solo cambia el saldo o un recuento, y cambia si cambia una clave.

  _Requisitos: 1.1, 2.4, 3.5, 6.1, 6.2, 6.3_
- [X] T025 [P] [US1] Los endpoints en `apps/api/tests/integration/test_088_admin_endpoints.py`, contra [contracts/admin-api.md](contracts/admin-api.md):
  - `GET` y `POST /admin/tenants/{id}/partner-move`: 200 y los errores (`404 unknown_client`, `404 unknown_partner`, `409 no_partner`, `409 same_partner`, `422 invalid_ref`, `409 move_blocked` con `blockers`, `409 preview_stale`), y 403 sin `money` (1.5);
  - `PUT /admin/tenants/{id}/billing`, la tabla entera de §3: asignar escribe los dos registros con la referencia dada o la propuesta (1.2); el mismo partner en un cliente incoherente repara y lo dice en `repaired` (2.5); `null` con partner da `409 partner_required` (1.3); otro partner da `409 move_requires_preview` (1.1); un id que no existe, `422 unknown_partner`; la respuesta lleva `external_client_ref` y `repaired`;
  - el alta desde el panel (`POST /admin/tenants` seguido de `PUT billing` con `partner_id`, como `apps/admin/src/app/(dashboard)/tenants/new/actions.ts`) deja el cliente en la consola del partner (1.2);
  - `POST /admin/partners/{pid}/tenants`: `409 use_move` si el cliente es de otro partner; si no tiene, asigna con los dos registros (1.4).

  _Requisitos: 1.1, 1.2, 1.3, 1.4, 1.5, 2.5_

### Implementación

- [X] T030 [US1] `preview_move` en `services/client_ownership.py`: `MovePreview` con todos los campos de [contracts/admin-api.md](contracts/admin-api.md) §1 y `preview_hash` (D6), y la regla de la referencia (la del alta; `ref_taken` contra las referencias de B). Los conectores con `unavailable_slugs_for_partner`, los modelos con `read_allowlist` y las betas con `enabled_kinds`. Sin rechazos todavía salvo `same_partner`, `no_partner` y `ref_taken` (el resto en la US3). _Requisitos: 1.1, 3.5, 6.1, 6.2, 6.3_
- [X] T031 [US1] `hand_over` en `services/wallet/bags.py`: la bolsa ya bloqueada pasa al destino con saldo cero, sin objetivo de recarga, marcas rearmadas (`_rearm`) y el mes a cero. _Requisitos: 3.4, 8.2_
- [X] T032 [US1] `move_client` en `services/client_ownership.py`, en el orden de D3: bloqueos, vista previa recalculada y huella, lo de plataforma (vínculos, `tenants`, personas, avisos de cliente, claves de deduplicación de D7, claves de API, máquinas, enlaces de alta, avisos de D16, `embed_audit_log` y `audit_log`) y la bolsa al final con `lower()` (partner de la bolsa, clave `move:{tenant}:{id}`) y `hand_over`. Sin bolsa no llama a nada de la cartera. Antes de escribirlo, comprobar los permisos de `nexus_app` sobre las tablas que se escriben después de bajar de rol. _Requisitos: 1.6, 2.1, 2.2, 2.3, 3.2, 3.3, 3.4, 4.1, 4.2, 4.4, 4.5, 4.6, 8.2_
- [X] T033 [US1] `assign_partner` y `repair` en `services/client_ownership.py`: los dos registros, la referencia dada o la propuesta (`slugify_ref` sobre el nombre y `_free_ref`), y en la reparación lo que se completa o corrige. `_free_ref` en `services/tenant_lifecycle.py` salta también las referencias cuyo slug ya existe en `tenants` (D10), con su prueba en `apps/api/tests/integration/test_088_ownership.py`. _Requisitos: 1.2, 2.4, 2.5_
- [X] T034 [US1] `api/admin/partner_move.py` (nuevo): `GET` y `POST /admin/tenants/{tenant_id}/partner-move` con `require_money`, registrado en `api/admin/__init__.py`. Los errores con `detail.code`. _Requisitos: 1.1, 1.5, 6.4_
- [X] T035 [US1] `PUT /admin/tenants/{id}/billing` en `api/admin/tenants.py` según la tabla de §3, con `require_money` en las ramas que cambian la pertenencia; `POST /admin/partners/{pid}/tenants` en `api/admin/partners.py` con `use_move` y `assign_partner`. _Requisitos: 1.1, 1.2, 1.3, 1.4, 1.5, 2.5_
- [X] T036 [US1] El Companion resuelve el cliente con el vínculo vivo (D15) en `api/console/companion.py:984` y `:2333`: si `(partner del principal, thread.tenant_id)` ya no tiene vínculo, la ejecución sigue con `tenant_id = None`. _Requisitos: 4.6_
- [X] T037 [US1] T020–T025 en verde.
- [X] T038 [US1] El traslado con el usuario de producción en `apps/api/tests/isolation/test_088_move_as_production_role.py`. En Aurora el usuario de conexión es dueño de las tablas, pero no superusuario: la RLS forzada le aplica. Un rol `NOSUPERUSER NOBYPASSRLS INHERIT` miembro de `nexus` ejecuta la vista previa, el traslado (con bolsa y sin ella), la asignación, la reparación y los rechazos, y tiene que dar lo mismo que el superusuario. Añadida tras la implementación (I20). _Requisitos: 2.1, 4.5, 6.1, 7.1, 7.2_ _Requisitos: —_

## Fase 4: Historia 2 — El cliente consume de la bolsa del destino (P1)

**Objetivo**: desde la confirmación, el destino paga todo. **Prueba independiente**: uso procesado tras el traslado, con el proceso de medición arrancado antes.

### Pruebas (en rojo)

- [X] T040 [P] [US2] El consumidor en `apps/worker/tests/unit/test_088_partner_resolution.py`: `_partner_for` no recuerda el partner entre pasadas de `persist_rows` (cambiar el vínculo entre dos pasadas cambia el resultado), sigue con su firma, y ante `OwnerChanged` vuelve a resolver y reintenta una vez. _Requisitos: 5.1_
- [X] T041 [P] [US2] La medición contra la base en `apps/api/tests/integration/test_088_metering_owner.py`:
  - con dos conexiones reales: el traslado tiene los bloqueos y un cobro con `expected_partner` = A espera; al confirmar el traslado, el cobro lanza `OwnerChanged` y el libro de A no recibe nada (5.1, CE-002);
  - las cinco escrituras (`debit_wallet`, `record_absorbed`, `charge_turn`, `charge_tests`, `charge_schedule`) rechazan un `expected_partner` que ya no es el dueño, y sin `expected_partner` se comportan como hoy;
  - con el ilimitado, el uso queda absorbido en B (5.2); sin él y con saldo, la bolsa en B baja y la puerta abre (5.3).

  _Requisitos: 5.1, 5.2, 5.3, CE-002_
- [X] T042 [P] [US2] Pagos en `apps/api/tests/integration/test_088_payments.py`: registrar guarda `partner_id`; tras el traslado, anular por las dos rutas y reintentar el abono dan `409 payment_partner_changed` y no tocan ningún libro; la lista de B no trae los pagos registrados con A, y la de A sí (5.4). _Requisitos: 5.4_
- [X] T043 [P] [US2] Lecturas de la bolsa en `apps/api/tests/integration/test_088_bag_reads.py`: tras el traslado, `bag_spend`, `usage_lines` (parte de la bolsa) y el ritmo de los avisos de B no cuentan los asientos de la época de A; la consola lite del cliente los ve todos (D9). _Requisitos: 4.3_
- [X] T044 [P] [US2] Avisos en `apps/api/tests/integration/test_088_alerts.py`: A avisó hoy del saldo bajo y del agotado del cliente; tras el traslado, B recibe los dos el mismo día y la persona del cliente su copia (8.2). _Requisitos: 8.2_
- [X] T046 [P] [US2] Garantía 2, rozada, en `apps/api/tests/isolation/test_088_destination_connectors.py`: con un conector que A permite y B tiene cerrado (060), tras el traslado `unavailable_slugs_for_tenant` lo incluye y `ensure_connector_available` lanza `ConnectorUnavailable`; lo mismo al revés no abre nada que el destino no permita. Sin caché que esperar: el cambio se ve en la llamada siguiente. _Requisitos: 4.6, 6.2_
- [X] T045 [P] [US2] `would_stop` en `apps/api/tests/integration/test_088_would_stop.py`: `GET` y `PUT /admin/tenants/{id}/consumption` devuelven `true` con el ilimitado y la bolsa a cero, `false` con saldo, y `null` si la lectura falla (8.1). _Requisitos: 8.1_

### Implementación

- [X] T050 [US2] `expected_partner` en `metering/wallet.py` (`debit_wallet`, `record_absorbed`) y `services/wallet/bags.py` (`charge_turn`, `charge_tests`, `charge_schedule`): `owner_of` dentro de la transacción, antes de bajar de rol, y `OwnerChanged` sin escribir. _Requisitos: 5.1_
- [X] T051 [US2] `apps/worker/src/nexus_worker/metering/consumer.py`: sin la caché eterna `_partner_of` (una lectura por cliente y pasada), `expected_partner` en las cinco escrituras y un reintento ante `OwnerChanged`. _Requisitos: 5.1, 5.2, 5.3_
- [X] T052 [US2] Pagos en `api/admin/tenant_payments.py`: `partner_id` al registrar (`_record`), `409 payment_partner_changed` en `_void` y `credit_partner_payment`, la lista por `partner_id` (más los de `NULL` de sus clientes de hoy), y `partner_id` en `TenantPaymentOut` y `PartnerPaymentOut`. _Requisitos: 5.4_
- [X] T053 [US2] Por partner (D9): `services/wallet/usage_lines.py`, `bag_spend` en `services/wallet/bags.py` y el ritmo de `services/wallet/alerts.py` filtran `client_wallet_entries.partner_id`. _Requisitos: 4.3_
- [X] T054 [US2] `would_stop` (D8): `allow_channel_turn` en `metering/wallet.py` se parte para calcular la regla con `honor_unlimited=False`; `api/admin/unlimited_consumption.py` lo añade a `UnlimitedConsumptionOut`. _Requisitos: 8.1_
- [X] T055 [US2] T040–T046 en verde. _Requisitos: —_

## Fase 5: Historia 3 — Lo que no se puede trasladar se dice antes (P2)

**Objetivo**: cada rechazo con su motivo, sin cambiar nada. **Prueba independiente**: un caso por código.

- [X] T060 [P] [US3] Pruebas en rojo en `apps/api/tests/integration/test_088_blockers.py`, un caso por código de [data-model.md](data-model.md) §3: `workflow_packs` (7.1), `destination_legacy_billing` (7.2), `ref_taken` y `destination_full` (7.3), `membership_from_partner_wallet` (7.4, con una membresía viva distinta de `canceled`), `destination_inactive` y `client_archived` (7.5). En cada uno: la vista previa lo lista con `can_confirm: false`, la confirmación da `409 move_blocked` con el código, y el volcado de las tablas no cambia. Además, la asignación solo aplica `ref_taken`, `destination_full`, `destination_inactive` y `client_archived`: un partner con asignaciones antiguas puede recibir un cliente nuevo (1.2). _Requisitos: 1.2, 6.4, 7.1, 7.2, 7.3, 7.4, 7.5_
- [X] T061 [US3] Los rechazos en `preview_move` y `assign_partner` (`services/client_ownership.py`), con `bags_active` para 7.2 y el tope de clientes de `tenant_lifecycle` para 7.3. T060 en verde. _Requisitos: 1.2, 6.4, 7.1, 7.2, 7.3, 7.4, 7.5_

## Fase 6: Panel (historias 1, 2 y 3)

**Objetivo**: el operador traslada desde Facturación en menos de dos minutos (CE-003). Rutas relativas a `apps/admin/src/`.

- [X] T070 [P] Tipos y llamadas en `lib/backend.ts`: `PartnerMovePreview`, `getPartnerMovePreview`, `confirmPartnerMove`, `external_client_ref` y `repaired` en Facturación, `would_stop` en el consumo, `partner_id` en los pagos. _Requisitos: 1.1, 8.1_
- [X] T071 [P] Pruebas en rojo de `app/(dashboard)/tenants/[id]/billing/__tests__/move-dialog.test.tsx`, al estilo de `membership-card.test.tsx`: carga (esqueleto con las medidas finales), error con reintento, rechazos con su motivo y sin botón de confirmar, la referencia editable cuando está ocupada, «seguirá respondiendo» o «no responderá hasta que el destino asigne saldo», lo que no permite el destino, el recibo, y la confirmación que manda la huella; `preview_stale` vuelve a pedir la vista previa y lo dice. _Requisitos: 1.1, 3.5, 6.1, 6.2, 6.3, 6.4_
- [X] T072 Acciones en `app/(dashboard)/tenants/actions.ts`: `previewPartnerMoveAction` y `confirmPartnerMoveAction` con `requireOperator("money")`; `updateTenantBillingAction` pasa `external_client_ref` y devuelve `repaired`. _Requisitos: 1.1, 1.5, 2.5_
- [X] T073 `app/(dashboard)/tenants/[id]/billing/move-dialog.tsx` (nuevo) con los textos en español, como el resto del panel (no tiene catálogo de traducciones), los tokens del panel y foco gestionado al abrir y cerrar. T071 en verde. _Requisitos: 1.1, 6.1, 6.2, 6.3, 6.4_
- [X] T074 `billing-form.tsx` y su prueba `__tests__/billing-form.test.tsx`: con partner, sin la opción «Auphere (directo)» y con el motivo; otro partner abre el diálogo en vez de guardar; sin partner, al elegir uno pide la referencia con la propuesta; el aviso de guardado dice lo reparado. _Requisitos: 1.1, 1.2, 1.3, 2.5_
- [X] T075 `page.tsx` de Facturación: la tarjeta de edición solo con `can(operator, "money")`; sin el permiso, no se ve el campo (§V). Con su prueba. _Requisitos: 1.5_
- [X] T076 `unlimited-card.tsx` y `__tests__/unlimited-card.test.tsx`: al apagar con `would_stop` verdadero o `null`, el diálogo avisa de que el agente dejará de responder y pide confirmación; con `false`, como hoy. _Requisitos: 8.1_
- [X] T077 Las cuatro puertas de UI del `CLAUDE.md` del Workspace sobre `move-dialog.tsx`, `billing-form.tsx` y `unlimited-card.tsx`: `ui-states-checklist`, `a11y-audit`, `responsive-audit` y `design-tokens`. Sin hallazgos bloqueantes abiertos. _Requisitos: 1.5, 6.4_

## Fase 7: Pulido y cierre

- [X] T090 Regenerar la API para la app móvil: `export_openapi.py`, `pnpm gen` y `./scripts/verify.sh mobile`. _Requisitos: —_
- [X] T091 Verificación: `./scripts/verify.sh lint`; las pruebas tocadas; `apps/api/tests/isolation` entero; los barridos que recorren el registro o el catálogo; la suite unitaria del worker con `--with lupa`; Vitest del panel en `app/(dashboard)/tenants`. Mirar el código de salida y «Errors» de Vitest, no solo los recuentos. _Requisitos: —_
- [X] T092 `/cso` sobre la rama, con el informe en `specs/088-mover-cliente-de-partner/cso.md`. Un HIGH o CRITICAL se mitiga o se anota el riesgo aceptado. _Requisitos: 1.5, 4.4, 4.6_
- [X] T093 Guion de commits por unidad en `specs/088-mover-cliente-de-partner/commits.md`: en inglés, Conventional Commits, sin firma. _Requisitos: —_
- [X] T094 Poner al día la nota de KB `research/2026-12-02-mover-cliente-de-partner.md` (lo verificado, D1–D18 y los seguimientos) y la memoria de la spec 088. _Requisitos: —_
- [X] T097 LOW 2 de `/cso`: la reparación cierra lo del partner cuyo vínculo borra. `repair()` en `services/client_ownership.py` revoca los enlaces de alta vivos del cliente y cierra los enlaces de máquina vivos de las máquinas de ese partner (leídas con `partner_declared`); no revoca claves de API. Sin vínculo borrado, no cierra nada. Lo cerrado va en lo que devuelve, en `tenant.repaired` y en la respuesta de `PUT billing` (`closed`, [contracts/admin-api.md](contracts/admin-api.md) §3). Prueba primero en `apps/api/tests/isolation/test_088_repair_closes_origin.py` y el mismo caso con el rol de Aurora en `apps/api/tests/isolation/test_088_move_as_production_role.py`. _Requisitos: 2.5, 4.5, 4.6_
- [X] T098 LOW 3 de `/cso`: el relleno de `tenant_payments.partner_id` en la 0248 sale del asiento del abono (`usage_ledger`, clave `tenant_payment:{id}`), partner a partner con `app.partner_id` como la 0158; sin asiento, el vínculo más antiguo; si no, `NULL`. Prueba primero en `apps/api/tests/integration/test_088_migration.py` (bajando a la 0247 y subiendo) y, con el rol de Aurora, en `apps/api/tests/isolation/test_088_move_as_production_role.py`. _Requisitos: 5.4_
- [X] T099 MEDIUM 1 de `/cso`, por decisión de Luis (2026-12-03, «Todas fuera, se reinvitan», `research.md` I23): tras el traslado ninguna persona del cliente entra. `move_client` llama a `close_everyone` (`services/client_access.py`), que deja membresías e invitaciones pendientes en `revoked`, cierra los teléfonos con `member_removed` y las sesiones web, salvo la de quien además es miembro de un partner. `closes` y `closed` cuentan `people`, `invitations` y `phones`; la huella cubre personas e invitaciones; `travels` ya no las lleva. Para que el destino las reinvite por `POST /console/clients/{ref}/client-members`, una persona retirada de ese mismo cliente se puede invitar otra vez y al aceptar se reactiva su fila. El panel dice «N personas pierden el acceso; el destino tendrá que volver a invitarlas». Pruebas primero, en rojo: `apps/api/tests/integration/test_088_move.py`, `test_088_reinvite.py`, `test_088_preview.py` y `test_088_admin_endpoints.py`; `apps/api/tests/isolation/test_088_one_owner.py`, `test_088_move_console_sweep.py` y `test_088_move_as_production_role.py`; `apps/admin/src/app/(dashboard)/tenants/[id]/billing/__tests__/move-dialog.test.tsx`. `test_088_alerts.py` se adapta: tras el traslado la persona da 403 y su copia de los avisos de B se mira en la base, con el filtro de su campana. _Requisitos: 3.2, 3.3 (enmendados), 3.7 (nuevo, confirmado por Luis el 2026-12-04), 6.1_
- [X] T100 Revisión independiente de T099 (2026-12-03, `cso.md` «Revisión independiente de T099»): ni la invitación ni la aceptación de una persona del cliente compartían bloqueo con `move_client`. Arreglo: `_own` (`apps/api/src/nexus_api/api/console/client_access.py:69`) y `accept_invitation` (`services/client_access.py:677`) retienen al dueño con `owner_of` (`FOR SHARE`) antes de nada, así que un traslado en vuelo termina primero; la aceptación vuelve a leer la invitación fresca y responde `invitation_gone` (404) si ya no está pendiente o no es del dueño; `_revoked_here` lee con `FOR UPDATE`; `close_everyone` falla en alto si el cliente no está declarado. Pruebas primero, en rojo (la aceptación daba 200 y la invitación del origen, 201 con el correo enviado): `apps/api/tests/isolation/test_088_people_during_move.py`. _Requisitos: 3.2, 4.6_
- [X] T101 HIGH de la revisión del 2026-12-04: la bolsa es de quien tiene hoy al cliente (`research.md` I25, criterio de la sesión madre). `assign`, `lower`, `refill` y `bag_for_update` rechazan una bolsa ajena con 409 `not_owner`. El reparto, la reserva (`_sum_caps`), el cron de renovación (`replenish_allocations`) y `allocatable_for` solo cuentan clientes que el partner tiene hoy. La asignación del origen se queda donde está. Código: `apps/api/src/nexus_api/services/wallet/bags.py`, `api/console/client_bags.py`, `api/console/wallet.py` y `metering/wallet.py`. Pruebas en rojo primero: `apps/api/tests/integration/test_088_bags_owner.py` y `apps/api/tests/isolation/test_088_bags_cross_partner.py` (rol de Aurora). _Requisitos: 3.4, 4.1, 4.2_
- [X] T102 Avisos tras el traslado (8a). `hand_over` rearma el aviso del tope del agente del mes, y `_BALANCE_KINDS` suma `agent.cap.warning` y `agent.cap.reached`, para que el destino oiga el primer aviso el mismo día. La pausa por tope se mantiene (E4). Pruebas: `apps/api/tests/integration/test_088_alerts.py`. _Requisitos: 8.2_
- [X] T103 La reparación revoca las claves del partner que no es el dueño y las cuenta en `closed.api_keys`; `partner_id_for_tenant` pasa a `owner_of` (I26, F1). Pruebas: `apps/api/tests/integration/test_088_repair_keys.py` y `apps/api/tests/isolation/test_088_repair_closes_origin.py` (`test_repairing_revokes_the_leaving_partners_key_and_keeps_the_owners`). _Requisitos: 2.5, 4.6_
- [X] T104 La reparación se rechaza con 409 `repair_requires_move` si la bolsa, el acceso o las personas del cliente nombran a otro partner, también desde la ficha del partner (I27, F3). Pruebas: `apps/api/tests/isolation/test_088_repair_needs_move.py` y `test_088_move_as_production_role.py::test_the_repair_refuses_the_same`. _Requisitos: 2.5_
- [X] T105 Una línea de auditoría por enlace de alta revocado, al reparar y al trasladar, leídos con `FOR UPDATE` (I28, F4). Pruebas: `apps/api/tests/integration/test_088_repair_signup_links.py` y `test_088_move_signup_links.py`. _Requisitos: 4.6_
- [X] T106 Un solo orden de bloqueo: `owner_of` toma `tenants` y después el vínculo, y `_lock_partners` usa `FOR NO KEY UPDATE`. Los errores pasajeros dan 503 `client_busy` o `fx_unavailable` en la vista previa, el traslado, Facturación y la ficha del partner (I29). Pruebas: `apps/api/tests/integration/test_088_lock_order.py`. _Requisitos: 2.2_
- [X] T107 La 0248 se rinde a los 10 s si una tabla está ocupada (I30). Prueba: `test_088_migration.py::test_the_upgrade_gives_up_on_a_busy_table_instead_of_queueing`.
- [X] T108 Panel (auditoría de UI, I31):
  - el foco nunca cae al `body`;
  - el foco inicial va al título;
  - si dos partners se llaman igual, se distinguen por el prefijo del id;
  - el aviso no caduca si se cerró algo;
  - `closed` de la reparación en el aviso de guardado;
  - se traducen `repair_requires_move`, `client_busy`, `fx_unavailable` y `move_blocked` con sus motivos al asignar;
  - pruebas con nombres inventados.

  Pruebas: `move-dialog.test.tsx`, `billing-form.test.tsx`, `partner-move.test.ts` y `partner-move-actions.test.ts`. La forma de Mouna en producción queda cubierta por `apps/api/tests/integration/test_088_mouna_shape.py`, para el ensayo T095.
- [ ] T095 *(Luis, tras fusionar en `develop`)* Ensayo en staging según [quickstart.md](quickstart.md) §2. _Requisitos: CE-003, CE-004_
- [ ] T096 *(Luis, tras desplegar en prod)* CE-005: contar los clientes incoherentes con la consulta de [quickstart.md](quickstart.md) §3 y anotar el número. Después, el traslado de Mouna. _Requisitos: CE-001, CE-002, CE-005_

## Dependencias

- T001 → T011. T002 lo usan T020–T025 y T040–T046.
- T010 → T011 → T012, T013. T014 → T015. T016 antes de T034 y T035.
- US1: T020–T025 en rojo → T030 → T031 → T032 → T033 → T034, T035 → T036 → T037.
- US2 necesita T032 (el traslado) y T015 (`owner_of`). T050 → T051. T052, T053 y T054 son independientes entre sí.
- US3 necesita T030 y T033.
- Panel necesita T034, T035 y T054 en verde.
- Pulido al final: T090 tras los cambios de esquema; T091 → T092 → T093 → T094.

## Paralelo

- Fase 2: T012 y T016 en paralelo, después de T011.
- US1: las pruebas T020–T025 en paralelo (archivos distintos).
- US2: las pruebas T040–T046 en paralelo; T052, T053 y T054 en paralelo.
- Panel: T070 y T071 en paralelo.

## Estrategia

MVP: fases 1–3 (el traslado por la API, con su aislamiento en verde). La US2 es la condición de Mouna (CE-002) y va justo después. La US3 completa los rechazos; el panel se construye sobre la API terminada.
