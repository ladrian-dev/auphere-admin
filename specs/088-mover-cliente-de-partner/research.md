# Investigación técnica: Mover un cliente de partner

**Spec**: [spec.md](spec.md) · **Plan**: [plan.md](plan.md) · **KB**: `[[research/2026-12-02-mover-cliente-de-partner]]`

El porqué (Mouna, las decisiones de Luis y el barrido de la KB) vive en la nota de KB. Aquí van la verificación del barrido contra el código y las decisiones de cómo.

## Verificación del barrido (2026-12-03, sobre `develop` d947da25)

El barrido de la KB se hizo sobre 92fce6e0. Lo he vuelto a leer sobre d947da25, con tres subagentes de solo lectura y lectura propia de los puntos de los que depende el diseño. Las rutas son relativas a `apps/api/src/nexus_api/` salvo que digan otra cosa.

### Lo que dice de quién es un cliente

| Quién pregunta | Dónde mira | Archivo |
|---|---|---|
| Puerta del turno (`allow_channel_turn`) | `partner_tenants` (`LIMIT 1` sin orden) y, si no hay, `tenants.partner_id`. Después lee la bolsa con `client_wallets.partner_id = p.id` | `metering/wallet.py:121`, `services/wallet/bags.py:148-173` |
| Medición del worker (`_partner_for`) | Solo `partner_tenants`, `LIMIT 1` sin orden, en una caché del proceso **sin caducidad** que también guarda «sin partner» | `apps/worker/.../metering/consumer.py:627-646` |
| Conectores, spec 060 (`partners_of`) | `tenants.partner_id` y, si está vacío, todos los vínculos | `services/connectors/availability.py:93` |
| Consola del partner (`resolve_mapping`) | `partner_tenants(partner, ref)` | `api/console/deps.py:78` |
| Personas del cliente (`open_client`) | `partners.status`, el tenant no archivado, `partner_tenants(P, T)` y `client_access.partner_id == P` | `core/client_auth.py:169-202` |
| Pagos manuales (`manual_payments.partner_of`) | Solo `partner_tenants`, al registrar **y al anular** | `services/manual_payments.py:51` |
| Avisos (`channel_config.announce`) | Solo `partner_tenants` | `services/channel_config.py:978` |
| Recibo mensual (día 1, Madrid) | `partner_tenants` del partner ese día | `apps/worker/.../streams/partner_receipt_cron.py:71`, `services/partner_receipt.py:403` |
| Membresía de servicio | `partner_id_for_tenant` al cobrar cada periodo | `services/service_memberships.py:703` |
| Renovación de asignaciones | Solo `tenants.partner_id` | `apps/worker/.../streams/wallet_renewal_cron.py:64` |

Con un solo partner por cliente y los dos registros iguales, todas responden lo mismo. Unificarlas es el refactor que la spec deja fuera.

### Confirmado: lo que se rompe si solo se cambian los dos registros

1. **La puerta calla al agente.** `gate_facts` filtra la bolsa por `client_wallets.partner_id`. Nada escribe nunca esa columna después de crear la bolsa. ✔
2. **Trampa de las asignaciones antiguas.** `bags_active` exige `console_v2_enabled_at` y, además, una propuesta confirmada o ninguna fila en `partner_allocations`. Las inserciones son tres:
   - `seed_default_allocation` (protegida por `bags_active`);
   - `set_allocation` (sin protección; la usa `PUT /console/clients/{ref}/allocation`);
   - `move_allocation` (sin protección, pero necesita una fila de origen).
   El traslado no inserta ninguna. ✔
3. **Cobro al partner equivocado.**
   - La caché `_partner_of` del consumidor. ✔
   - La anulación de un pago: `_void` resuelve el partner al anular (`api/admin/tenant_payments.py:200`). El pago no guarda a quién abonó: solo lo dice el asiento `credit_manual` del libro del partner. ✔
   - El recibo del mes lo emite quien tenga el vínculo el día 1. ✔ (es lo que decidió Luis)
   - La membresía `payer='partner_wallet'` salta al destino en el siguiente periodo, y el historial de cargos solo se lee con la RLS del partner actual. ✔
4. **Vínculos que sobran.** `partner_tenants` tiene PK `(partner_id, external_client_ref)` y `UNIQUE(partner_id, tenant_id)`: nada impide un vínculo con A y otro con B. `workflow_packs` tiene FK compuesta `(partner_id, client_ref)` hacia `partner_tenants` con `ON DELETE CASCADE` y sin `ON UPDATE` (0097). Es la única FK hacia `partner_tenants`. ✔
5. **Las personas del cliente quedan fuera.** Cuatro tablas sellan `partner_id` al crearse y nada lo vuelve a sellar:

   | Tabla | `partner_id` | Restricciones con `partner_id` | RLS |
   |---|---|---|---|
   | `client_access` (PK `tenant_id`) | NOT NULL, FK `partners` CASCADE | ninguna | FORCE, `app.tenant_id` |
   | `client_memberships` | FK `partners` CASCADE | ninguna (`user_id` único) | ninguna |
   | `client_invitations` | FK `partners` CASCADE | ninguna | ninguna |
   | `client_phones` | NOT NULL, **sin FK** | ninguna | FORCE, `app.tenant_id` |

   - En la web, el partner de la persona sale de `client_memberships.partner_id` en cada petición (`POST /console/auth/session`, `services/console_identity.py:285`). En la app, de `client_phones.partner_id` (`core/client_auth.py:299`).
   - Las sesiones (`principals`, `principal_sessions`, códigos) no llevan partner ni tenant: sobreviven a un traslado atómico. Un token de 60 s acuñado con A justo antes falla una vez con 403.
   - La campana de la persona filtra `partner_id`, `audience='client'` y `external_client_ref` (`api/console/notifications.py:83-95`). Las marcas de leído (`console_notification_reads`, PK `(notification_id, user_id)`) no llevan partner. ✔
6. **Seguridad: las claves, máquinas, enlaces de alta y el Companion del origen.** Ver «Claves, máquinas y consola» abajo.
7. **El dinero de la bolsa es del origen.** `lower` (`bags.py:375`) lo devuelve con su traspaso, su asiento `bag_return` en el libro del partner y su asiento en la bolsa. `refill_up_to_micros` es un ajuste del origen que, si viaja, el día 1 tiraría de la cuenta del destino. ✔
8. **Menores.**
   - El tope de clientes cuenta los vínculos no archivados, con la fila del partner bloqueada. ✔
   - `tenants.slug = client_slug(A.slug, ref)` es determinista por `(partner, ref)`. Si A vuelve a crear la misma referencia desde la consola, `_free_ref` solo mira las referencias de A, propone la misma dos veces y acaba en 500. Por la API de partner termina en `ProvisioningFailed("provisioning conflict")`. ✔
   - Las marcas de aviso de la bolsa (`low_alerted_month`, `not_enough_alerted_month`, `empty_alerted_on`) viajan con la fila. Además, `console_notifications.dedupe_key` es **único global**, y las claves de la bolsa son `{kind}:{tenant}:{día}`: el aviso del origen de ese día calla el del destino. Las del cobro antiguo (`client:{tenant}:balance_out`) tampoco llevan partner. ✔
   - El destino verá la auditoría entera del cliente: es dato del cliente y viaja con él (3.1).

### Lo que ya funciona sin tocarlo

- Conversaciones, mensajes, clientes finales, canales y credenciales, agentes y `agent_configs`, `tenant_connectors` y activaciones, KG, reservas, negocio, conocimiento, auditoría y `usage_records` no llevan partner. El traslado no los toca, así que sus recuentos no cambian (3.1).
- El libro del partner (`usage_ledger`), los traspasos (`wallet_transfers`), los recibos, los tickets y el Companion llevan `partner_id` con RLS por partner. Se quedan con el origen sin hacer nada (4.3).
- El modelo con el que responde un agente no depende de la lista del partner en el turno (`core/respond_model.resolve` no la lee): un modelo que el destino no ofrece sigue respondiendo. La lista solo se aplica al reescribirla (`reconcile_agents`). Por eso la vista previa lo avisa y no bloquea (6.2).

### Claves, máquinas y consola

- **Claves de API** (`api_keys`, con `tenant_id`). Una clave está viva si no ha caducado y (`revoked_at IS NULL` o la gracia de rotación aún corre: `now() < grace_expires_at`). `require_tenant_key` no vuelve a mirar `partner_tenants`: una clave de A ligada al cliente sigue enviando tras un traslado. Solo dos rutas aceptan claves ligadas a un cliente: `api/messages.py:44` y `:86`. Revocar es lo que ya hace la consola: `revoked_at = now()`, `grace_expires_at = NULL` y una fila `tenant_key.revoke` en la auditoría. Una clave **rotada dentro de su gracia** también está viva y también se revoca.
- **Máquinas emparejadas** (`device_client_links`, dato de tenant, borrado blando con `removed_at`). `principal_presence` cuenta los enlaces: sin cerrarlos, el Companion de A seguiría ofreciendo `shell_local` sobre el cliente, y B vería en su consola las filas de enlace de las máquinas de A.
- **Consola del partner.** Toda ruta con `{ref}` resuelve el cliente con `resolve_mapping(partner, ref)` (`api/console/deps.py:78`): sin vínculo, 404 opaco. Las listas parten de `partner_tenants` del partner. Con el vínculo movido, la consola de A pierde al cliente sin tocar cada ruta. La prueba de barrido lo comprueba en todas las rutas, no en las conocidas.
- **Companion.** Las herramientas van por la API de la consola como `InProcessActor` con el partner del principal: tras el traslado, la referencia da 404. Pero las dos rutas que arrancan una ejecución (`api/console/companion.py:984` y `:2333`) toman el cliente del **hilo** (`thread.tenant_id`) y se lo pasan a `usage_turn`, que apunta `usage_records` con ese cliente. Un hilo viejo de A sobre el cliente seguiría generando consumo a nombre del cliente, que la medición cobraría al destino. Hay que resolver el cliente con el vínculo vivo al arrancar (D15).
- **Enlaces de alta de canal** (`channel_signup_links`: `tenant_id`, `token_hash`, `expires_at`, `consumed_at`, `revoked_at`, sin partner). Los crea la consola del partner para que el dueño del negocio conecte un canal desde su móvil. La ruta del token no mira el partner: un enlace creado por A antes del traslado deja conectar un número al cliente después. Se revocan (D13).
- **Avisos del origen.** Los de `audience='partner'` de A que nombran la referencia del cliente son historial de A (4.3) y se quedan. Los que esperan una acción (`handled_at IS NULL`, como `inbox.waiting`) ya no podrían atenderse: se marcan atendidos (D16).
- **Permiso del operador.** `require_operator` (`api/admin/operator.py:21`) solo comprueba que el operador existe; no mira su rol. El permiso `money` de la spec 079 hoy solo lo aplica el panel. La API ya tiene el patrón para aplicarlo: `require_enabled_operator` + `has_permission(account.role, …)` (`api/admin/tickets.py:67`). El criterio 1.5 lo exige en la API (D17).
- **Cachés del worker.** Barrido de cachés de proceso en `apps/worker/src` y `metering`: la única que guarda un hecho derivado del partner por cliente es `_partner_of` del consumidor. `budget._policy_cache` va por ámbito (`partner`, id) con caducidad; `pricing` es de plataforma. Los conectores (060) se leen de la base en cada llamada, sin caché: un cambio de partner llega al turno siguiente.
- **Lecturas de la bolsa por cliente.** `bag_spend`, el ritmo de los avisos y `usage_lines` leen `client_wallet_entries` solo por cliente. Cada asiento lleva el `partner_id` de la bolsa al escribirse (`_entry`). Sin filtro, B vería el gasto de la época de A (4.3).
- **Dos vínculos en las pruebas.** Solo una prueba crea un cliente con dos vínculos a propósito: `tests/unit/connectors/test_availability_rule.py:154` (060, «lo más restrictivo»). Con el disparador, ese segundo vínculo ya no se puede crear; la regla de 060 sigue siendo la red para los duplicados que existan antes de la 0248, así que la prueba siembra el duplicado saltándose el disparador, como dato heredado.
- **Barrido de T013 (2026-12-03, con la 0248 aplicada).** `grep -rlE 'PartnerTenant\b|partner_tenants'` da 39 archivos, no 43: 33 de pruebas y 6 ayudantes (`tests/conftest.py`, `tests/evals/companion/conftest.py`, `_business_world.py`, `_client_world.py`, `_reader_world.py` y `_wallet_world.py`), todos con un vínculo por cliente recién creado. `apps/worker/tests` no tiene ninguno, tampoco con una búsqueda más amplia. Los 33 archivos de pruebas, juntos: 376 pasan y ninguna falla. Solo se corrigió un fixture, el de D18 (`tests/unit/connectors/test_availability_rule.py`, T012); ningún otro crea dos vínculos de partners distintos para un cliente.

## Decisiones

Tomadas sin Luis, con criterio, el 2026-12-03. Ninguna cambia lo que la spec pide; deciden cómo.

**D1. Un solo servicio escribe la pertenencia.** `services/client_ownership.py`: `ownership_state`, `preview_move` (la misma función dentro de la transacción del traslado), `move_client`, `assign_partner` (alta y asignación: la referencia propuesta sale de `slugify_ref` sobre el nombre y `_free_ref`) y `repair`. Facturación, la ficha del partner y el alta desde el panel lo llaman; nadie más escribe `partner_tenants` ni `tenants.partner_id` sobre un cliente existente.
*Alternativa descartada*: arreglar cada endpoint por separado. Deja tres caminos que se pueden volver a separar.

**D2. Un disparador, no `UNIQUE(tenant_id)`**, para un solo partner por cliente (2.3). Ver Complexity Tracking en el plan. Toma `pg_advisory_xact_lock` sobre el cliente para que dos altas a la vez no pasen las dos.
*Al implementarlo (T011, 2026-12-03)*:
- La clave del bloqueo es `hashtextextended('partner_tenants:' || tenant_id, 0)`, como la de los agentes de la 0153. El disparador y su función se llaman `trg_partner_tenants_one_partner` y `partner_tenants_one_partner()`.
- **Orden de bloqueos del traslado (afecta a D3 y T032).** Un alta concurrente toma primero ese bloqueo consultivo (en el disparador) y después espera la fila del cliente (la FK de `partner_tenants` hacia `tenants`). Si el traslado bloquea `tenants … FOR UPDATE` primero y después actualiza un vínculo, cuyo disparador pide el bloqueo consultivo, los dos se esperan: deadlock. Por eso el traslado, la asignación y la reparación toman `pg_advisory_xact_lock` con esa misma clave **antes** del paso 1 de D3. No lo he implementado: es de T032 y T033.
- La comprobación cuenta con READ COMMITTED (el nivel de la aplicación): tras esperar el bloqueo, la consulta del disparador ve el vínculo que la otra transacción acaba de confirmar. En REPEATABLE READ no lo vería.

**D3. El traslado en una transacción, en este orden:**
1. Bloqueos: cliente, vínculos, partners (por id), bolsa, todos `FOR UPDATE`.
2. Recalcular la vista previa y comparar la huella (D6). Con rechazos, `move_blocked`.
3. Lo de plataforma, como el rol de la conexión, con el cliente declarado (`declare_tenant`, como `create_client`):
   - borrar los vínculos que sobran **antes** de mover el del origen; si el destino ya tenía uno, ese se queda y se borran los demás (caso A+B → B);
   - el vínculo que queda pasa a `(destino, referencia)`; `tenants.partner_id` = destino;
   - `partner_id` del destino en `client_access`, `client_memberships`, `client_invitations` y `client_phones`;
   - **desde I23**, ninguna persona del cliente se queda dentro: membresías e invitaciones pendientes a `revoked`, teléfonos cerrados (`member_removed`) y sesiones web cerradas, como en la retirada de una persona;
   - avisos de audiencia cliente al destino y su referencia; claves de deduplicación de bolsa y saldo liberadas (D7);
   - claves vivas revocadas, con su fila `tenant_key.revoke`; enlaces de máquinas cerrados; enlaces de alta revocados (D13); avisos del origen que esperan acción, atendidos (D16);
   - `embed_audit_log` (`client.moved_out` y `client.moved_in`) y `audit_log` `tenant.partner_moved`, con el saldo que vuelve leído bajo el bloqueo.
4. Lo último, la bolsa, si existe. Sin bolsa no se llama a nada de la cartera (`bag_for_update` crearía una). Con bolsa: si tiene saldo, `lower()` con el partner **de la bolsa** (`client_wallets.partner_id`, que en un cliente incoherente puede no ser el dueño) y la clave `move:{tenant}:{id del traslado}` (única por traslado: `lower()` devuelve el traspaso viejo en silencio si la clave se repite, y A→B→A→B la repetiría). Después la bolsa pasa al destino: saldo cero, `refill_up_to_micros = NULL`, avisos rearmados, `month_base_micros` y `month_spent_micros` a cero.
   `lower()` cambia el resto de la transacción al rol de la aplicación, por eso va al final.

No toca `partner_allocations` (4.2), `slug`, `status` ni el consumo ilimitado (3.6).

**D4. La medición no recuerda el partner y comprueba el dueño al cobrar** (5.1, CE-002).
- Sin la caché eterna: `_partner_for` lee en cada pasada de `persist_rows` (una lectura por cliente y pasada, como un recuerdo de la pasada). La firma no cambia: hay pruebas que la sustituyen.
- `owner_of(session, tenant_id)`: el vínculo más antiguo (`ORDER BY created_at, partner_id`) con `FOR SHARE`, o `tenants.partner_id` con `FOR SHARE` si no hay vínculo. El traslado bloquea esas filas `FOR UPDATE`, así que un cobro concurrente espera a que termine y lee el dueño nuevo.
- Las cinco escrituras del consumidor (`debit_wallet`, `record_absorbed`, `charge_turn`, `charge_tests`, `charge_schedule`) aceptan `expected_partner`: lo comprueban con `owner_of` dentro de su transacción, antes de bajar de rol, y si no coincide lanzan `OwnerChanged` sin escribir. El consumidor vuelve a resolver el dueño y reintenta una vez. Es opcional: el Companion también usa `debit_wallet` para cobrar al partner su propio uso, y no lo pasa.
- Se prueba con dos conexiones reales en una prueba de integración de la API; las unitarias del worker sustituyen `_partner_for` y no lo verían.

**D5. Pagos manuales** (5.4). `tenant_payments.partner_id` se escribe al registrar. Anular y reintentar el abono dan `409 payment_partner_changed` si el pago lleva un partner que ya no es el dueño. La lista de un partner: los pagos registrados con él, más los anteriores a la 0248 (`partner_id IS NULL` tras el relleno solo para clientes directos) de sus clientes de hoy.

**D6. Huella de la vista previa.** sha256 de lo que decide el traslado: origen, destino, referencia, ids de claves, máquinas y enlaces de alta que se cierran, reparaciones y rechazos. No entra lo que cambia con cada turno (recuentos, saldo): la pantalla dice «lo que quede al confirmar». Si no coincide, `409 preview_stale`.

**D7. Los avisos del destino salen el mismo día** (8.2). `console_notifications.dedupe_key` es único global y las claves de la bolsa son `{kind}:{tenant}:{día}`. El traslado pone `dedupe_key = NULL` en los avisos de bolsa y saldo de este cliente (`client.wallet.low`, `.not_enough`, `.empty`, `.refill_short`, `client.balance_low`, `client.balance_out`, `client.out_of_quota` y sus copias `client:`), de cualquier audiencia. Las filas quedan; la clave se libera. Y rearma las marcas de la bolsa.
*Alternativa descartada*: meter el partner en la clave. Cambia todos los avisos que existen para un caso de una vez por cliente.

**D8. `would_stop`** (8.1). `allow_channel_turn` se parte para poder calcular la misma regla sin el consumo ilimitado (`honor_unlimited=False`). El panel avisa si el ilimitado está encendido y `would_stop` es verdadero o desconocido.

**D9. Lo que lee el partner de la bolsa va por partner** (4.3). `usage_lines` (parte de la bolsa), `bag_spend` y el ritmo de los avisos filtran `client_wallet_entries.partner_id` por el partner de la bolsa. La consola lite del cliente sigue viendo todo su historial: es dato del cliente (3.1).

**D10. `_free_ref` salta también las referencias cuyo slug ya existe** en `tenants`. Cierra el caso límite de A volviendo a crear la misma referencia: hoy acaba en 500.

**D11. Panel.**
- La tarjeta de edición de Facturación solo aparece con `money`.
- Con partner, el campo no ofrece «Auphere (directo)» y dice por qué.
- Otro partner abre `move-dialog.tsx` con la vista previa: carga, error, rechazos, la referencia editable y confirmar.
- Sin partner, al elegir uno se pide la referencia (con la propuesta).
- El mensaje de guardado dice lo reparado.

**D12. `POST /admin/partners/{pid}/tenants`**: `409 use_move` si el cliente es de otro partner; si no tiene, pasa por `assign_partner`.

**D13. Enlaces de alta de canal del cliente**: se revocan los vivos (no consumidos, no caducados, no revocados) y cuentan en «lo que se cierra». El destino crea los suyos. Antes había decidido dejarlos porque sirven al cliente; la revisión mostró que la ruta del token no mira el partner.

**D14. El barrido de aislamiento** (CE-004, 4.6).
- **Qué es dato del cliente**: lo que la consola sirve resolviendo el cliente (conversaciones, contactos, agentes, canales, conectores, conocimiento, bolsa, personas). Para comprobarlo se siembran marcas únicas en esos datos y el `tenant_id`. **No** lo es el historial del origen que la spec le deja (4.3): apuntes, recibos, tickets, hilos del Companion y avisos de audiencia partner, que pueden nombrar la referencia.
- Antes del traslado se siembran esos restos en A: un aviso de audiencia partner, un apunte del libro, un hilo del Companion ligado al cliente, un ticket que nombra la referencia. Sin ellos el barrido no probaría nada, o saldría en rojo por lo que la spec conserva.
- Cubre todos los métodos de las rutas con `{ref}` (como `test_other_partners_client_ref_is_an_opaque_404`), todas las GET de la consola de A y de B, la referencia en query y cuerpo, `/console/lite/*` con la persona del cliente, `/device/*` con la máquina de A y `/v*/messages` con la clave de A, también una rotada en gracia. Se comprueba a sí mismo con una ruta falsa que filtra.

**D15. El Companion resuelve el cliente con el vínculo vivo** al arrancar una ejecución (las dos rutas). Si el hilo apunta a un cliente que ya no es del partner, la ejecución sigue sin cliente: no apunta uso a su nombre y sus herramientas ya dan 404. El hilo queda con el origen (4.3).

**D16. Avisos del origen que esperan una acción sobre el cliente**: `handled_at = now()`, con `(partner_id = origen, external_client_ref = referencia vieja, audience = 'partner', handled_at IS NULL)`. Al confirmar, nadie más en el origen tiene esa referencia, así que el filtro es exacto.

**D17. El permiso `money` se comprueba en la API.** Las dos rutas del traslado, y la asignación y la reparación por Facturación y por la ficha del partner, exigen un operador habilitado con `money` (`require_enabled_operator` + `has_permission`): 403 si no. Es el patrón de tickets y el que la spec 079 prevé para todas las rutas.

**D18. La prueba de 060 con dos vínculos** siembra el duplicado saltándose el disparador (`session_replication_role = replica`) y se añade una prueba de que el disparador lo rechaza. La regla «lo más restrictivo» de `partners_of` se queda: es la red para los duplicados anteriores a la 0248.

### Seguimientos (fuera de esta spec)

- Proteger `set_allocation` para partners que ya cobran de bolsas: hoy una asignación nueva devuelve a todos sus clientes al cobro antiguo.
- Unificar las reglas que resuelven el partner de un cliente (fuera de alcance en la spec).
- La carrera del recibo del día 1: si el traslado cae justo durante la emisión, el mes puede quedar en el recibo del origen.
- Aplicar los permisos del operador en todas las rutas `/admin` (spec 079, fase 2).

## Decisiones tomadas al implementar (2026-12-03)

Sin Luis, con criterio. Completan D1–D18; ninguna cambia lo que pide la spec.

**Pertenencia y traslado**
- **I1.** El traslado y la asignación toman primero el mismo bloqueo consultivo que el disparador (`hashtextextended('partner_tenants:' || tenant_id, 0)`) y después los de D3. Al revés, un alta concurrente y un traslado se bloquean el uno al otro.
- **I2.** `ownership_state` devuelve `None` si el cliente no existe; un cliente directo da `owner = None`.
- **I3.** `hand_over` rechaza una bolsa con saldo: solo se traspasa vacía, después de `lower()`.
- **I4.** El rechazo `workflow_packs` cuenta cualquier vínculo que se borre o se reescriba, también en una reparación: el borrado en cascada se llevaría esos paquetes.
- **I5.** Sin bolsa, la vista previa toma la moneda del país del negocio.
- **I6.** D16 y el paso de los avisos de audiencia cliente al destino se aplican a todos los vínculos que se van, no solo al del origen.
- **I7.** `PUT billing` corre en una transacción de plataforma y comprueba `money` solo en las ramas que cambian la pertenencia. Lo mismo `link_tenant`, que con el mismo partner responde `409 same_partner`.
- **I8.** La asignación no crea una asignación antigua (`partner_allocations`): un partner que cobra de bolsas no vuelve al cobro antiguo por recibir un cliente.
- **I9.** Eventos nuevos en `embed_audit_log`: `tenant.linked` al asignar y `tenant.repaired` al reparar. La frase de `tenant.partner_moved` para la auditoría de la consola va en `console_audit_vocabulary`, dentro de la 0248.

**Cobro**
- **I10.** Las cinco escrituras comprueban el dueño con `ensure_owner` (`metering/wallet.py`) antes de bajar de rol. `debit_wallet` con `expected_partner` y sin `tenant_id` es un error de programación (`ValueError`).
- **I11.** El reintento tras `OwnerChanged` repite el grupo entero de la pasada. Es seguro porque las claves de idempotencia son globales (`usage_ledger.idempotency_key`, `client_wallet_entries.usage_ref`).
- **I12.** `_partner_for` sigue leyendo solo los vínculos, como antes, pero en el orden de `owner_of`. `manual_payments.partner_of` lleva el mismo orden.
- **I13.** La puerta del turno se parte en `channel_turn_opens(tenant_id, honor_unlimited=…)`, que lanza si no puede leer, y `allow_channel_turn`, que sigue igual y cierra si falla. `would_stop` usa la primera y devuelve `null` si lanza.
- **I14.** Pagos de antes del traslado: por la ruta del origen o la del cliente, `409 payment_partner_changed`; por la del destino, 404, porque el pago no es suyo. Los pagos con `partner_id` nulo (clientes directos) se comportan como antes.
- **I15.** El partner de la bolsa en los filtros de D9 es `client_wallets.partner_id`; sin bolsa, el de quien llama. `bag_spend` filtra por defecto (`whole_history=True` lo ve todo). La consola lite pide todo el historial (`api/console/lite/usage.py`, `services/lite_home.py`). `pace_per_day` filtra siempre, para que la portada lite y los avisos coincidan.
- **I16.** Quedan sin filtrar, a propósito: la conciliación (`services/wallet/ledger.py`), la búsqueda de idempotencia de `bags.debit_turn`, el orden de recarga (`bags._spent_attending`) y el coste por ejecución de la consola (`api/console/schedules.py:391`, vía `usage_ref`): B ve el coste de las ejecuciones de la época de A, que son del cliente.

**Panel**
- **I17.** El panel calcula la referencia propuesta al asignar con una copia de `slugify_ref` (`apps/admin/src/lib/partner-move.ts`) y solo la envía si el operador la cambia; si no, la API usa la siguiente libre. La API no tiene una vista previa de la asignación, y añadirla era abrir una ruta para un dato que la API ya calcula.
- **I18.** La vista previa del traslado también exige `money`: es la puerta del traslado.
- **I19.** La tarjeta «Alta manual» de la ficha del partner solo aparece con `money`, y su acción lo exige y manda el operador, como la API (D17).

**Con el usuario de producción**
- **I20.** Las pruebas corren como superusuario y no ven la RLS forzada. En Aurora el usuario de conexión es dueño, pero no superusuario. Una prueba que lo imita (T038) encontró cuatro lecturas de tablas forzadas por `app.partner_id` hechas solo con `app.tenant_id`, que en producción habrían visto cero filas sin error:
  - `workflow_packs`: el rechazo 7.1 no saltaba; con el destino ya vinculado, el traslado borraba en cascada los flujos del origen;
  - `partner_allocations` y `wallet_migration_proposals`: el rechazo 7.2 no saltaba nunca;
  - `partner_devices`: no cerraba las máquinas del origen;
  - `partner_model_allowlist`: «lo que no permite» salía mal.

  Se arreglan con `partner_declared` (`core/partner_context.py`), el gemelo de `declare_tenant`: pone `app.partner_id` (y, si se pide, `app.workstation_manager`) sin bajar de rol, y al salir lo deja como estaba. Las máquinas que se cierran son los enlaces vivos del cliente que no son de una máquina del destino, leídas como gestor del destino. Si esa lectura fallara, cerraría de más, nunca de menos. El cobro no tenía el defecto: lee `partner_tenants` y `tenants`, sin RLS.

**Tras `/cso`**
- **I21.** La reparación cierra lo del partner que sale (T097, LOW 2).
  - *Quién sale*: el partner de cada vínculo que la reparación borra. Si solo corrige `tenants.partner_id` o completa un vínculo que falta, no sale nadie y no cierra nada: sin vínculo, ese partner no llegaba al cliente por la consola.
  - *Qué cierra*: los enlaces de alta vivos del cliente, todos, porque la tabla no lleva partner y el dueño puede crear otros; y los enlaces vivos de las máquinas de ese partner, leídas con `partner_declared(…, workstation_manager=True)`. Al revés que en el traslado, esa lectura cerraría de menos si fallara; por eso la prueba con el rol de Aurora comprueba la máquina cerrada.
  - *Qué no cierra*: las claves de API, porque no se sabe de qué partner son. Tampoco los avisos de D16.
  - *Dónde se cuenta*: `closed {machines, signup_links}` en `Ownership`, en `tenant.repaired` y en la respuesta de `PUT billing`, que es un cambio aditivo de §3 del contrato. No hay vista previa de la reparación.
- **I22.** El relleno de `tenant_payments.partner_id` sale del asiento del abono en `usage_ledger` (`tenant_payment:{id}`, `manual_payments.credit_key`) y, sin asiento, del vínculo más antiguo (T098, LOW 3). El libro tiene `FORCE` por `app.partner_id`. Por eso se recorre partner a partner con `set_config(…, true)`, como la 0158, y no con `NO FORCE`, que bloquearía el libro con `ACCESS EXCLUSIVE` toda la migración.

**Decisión de Luis tras `/cso` (2026-12-03)**
- **I23. Todas fuera, se reinvitan** (MEDIUM 1 de `/cso`, T099). Sus palabras: «Solo el partner y los usuarios del partner pueden entrar al cliente, sigue la misma logica que existe». Ante la pregunta «Ninguna persona del cliente entra tras el traslado; amacrux tiene que volver a invitar a la gente de Mouna. Se enmiendan 3.2 y 3.3», eligió «Todas fuera, se reinvitan». Enmienda 3.2, 3.3 y el escenario 3 de la historia 1. La regla de reinvitar que hace falta para esto (criterio 3.7) la confirmó Luis el 2026-12-04: a «¿Confirmas que una persona retirada se puede reinvitar a su mismo cliente?» respondió «Sí, confirmo».
  - *Qué cierra el traslado* (`services/client_access.py`, `close_everyone`, llamado desde `move_client` antes de la bolsa):
    - las membresías activas pasan a `revoked`; la fila se queda;
    - las invitaciones pendientes pasan a `revoked`, también la vencida sin marcar;
    - los teléfonos vivos del cliente se cierran con `member_removed`, con `client_phones.revoke_where`;
    - las sesiones web de esas personas se cierran con `console_identity.end_all_sessions`;
    - una línea `client_member.revoked` por persona e invitación, firmada por el operador.
- **I24. Invitar y aceptar esperan al traslado** (T100, revisión independiente de T099). `_own`, que usan todas las rutas de acceso del cliente en la consola del partner, y `accept_invitation` retienen al dueño con `owner_of` (`FOR SHARE`) antes de nada. Un traslado en vuelo lo tiene `FOR UPDATE`, así que la otra petición espera y ve el cliente ya trasladado: el origen recibe 404 y una invitación anulada no se acepta (`invitation_gone`, 404). Se descartó bloquear `tenants` por separado porque `owner_of` ya es la lectura del dueño que usan las escrituras del cobro. Orden de bloqueos: el dueño antes que las filas de personas, en las dos rutas y en el traslado; la aceptación toma antes el bloqueo del correo, que el traslado nunca toma.

### Revisión independiente del 2026-12-04 (criterio de la sesión madre; Luis lo confirma al final)

Dos revisores de solo lectura y una auditoría de UI sobre la rama. Lo que sigue es **criterio**: lo decidió la sesión madre y Luis lo confirmó el 2026-12-04 («Sí, confirmo»). Sobre I25 precisó que la bolsa de consumo de Mouna ha de ser la de amacrux, porque DEMO dejará de funcionar: es lo que hace I25.

- **I25. La bolsa es de quien tiene hoy al cliente** (HIGH). Tras un traslado, el reparto en bolsas del origen y las rutas de la bolsa dejaban cruzar dinero entre partners, en los dos órdenes.
  - `assign`, `lower`, `refill` y `bag_for_update` rechazan una bolsa de otro partner con 409 `not_owner` (`services/wallet/bags.py`, `api/console/client_bags.py`). No se crea bolsa para un cliente que el partner no tiene hoy.
  - El reparto (ver y confirmar) y la reserva (`_sum_caps`, `api/console/wallet.py`) solo cuentan asignaciones de clientes que el partner tiene hoy. La fila de la asignación se queda con el origen («se quedan en DEMO»).
  - Excepciones: `debit_turn` no comprueba el dueño, porque el turno ya está servido y un error se reintentaría hasta la DLQ; el cobro ya lo protege `ensure_owner`. `refill_all` salta la bolsa ajena en vez de abortar el relleno de todas.
  - `not_owner` es un código nuevo de la consola de partners.
- **I26. La reparación revoca las claves de quien no es el dueño** (F1). Al momento, sin gracia y con la auditoría `tenant_key.revoke`, toda clave viva ligada al cliente cuyo partner no sea el dueño. Se eligió «no es el dueño» en vez de «el que sale» porque cubre también el caso en que solo `tenants.partner_id` nombra al otro. Las claves de partner sin cliente no se tocan. `closed` lo cuenta en `api_keys`. `partner_id_for_tenant` (`metering/wallet.py`) pasa a `owner_of`, sin el `LIMIT 1` sin orden.
- **I27. La reparación no deja nada colgado de otro partner** (F3). Se rechaza sin escribir nada, con 409 `repair_requires_move`, si la bolsa, el `client_access` o cualquier persona, invitación o teléfono del cliente nombra a un partner que no es el dueño. Motivos: `other_partner_bag`, `other_partner_client_access` y `other_partner_people`. La reparación queda para arreglar registros sin nada colgando; lo demás va por el traslado. Limitación: no hay salida en un paso, porque trasladar al dueño actual responde `same_partner`. Hay que trasladar al otro partner, o hacer dos traslados.
- **I28. Rastro de cada enlace de alta revocado** (F4). Una línea `channel.signup_link.revoked` por enlace, con `reason="client_repaired"` y el operador como actor, como `revoke_link()`. Se leen con `FOR UPDATE` al escribir; la vista previa no bloquea.
- **I29. Un solo orden de bloqueo, y errores pasajeros con código.**
  - `owner_of` toma primero `tenants` (`FOR KEY SHARE`) y después el vínculo (`FOR SHARE`), el mismo orden que el traslado (`_lock_client`). `FOR KEY SHARE` es lo que la clave foránea del cobro toma igualmente: choca con el `FOR UPDATE` del traslado y no frena un update normal del cliente.
  - Un interbloqueo (`40P01`) o un error de serialización (`40001`) responde 503 `client_busy` con `Retry-After: 1`, y `FxUnavailable` responde 503 `fx_unavailable`. Así en la vista previa, el traslado y Facturación (2.2). Cualquier otro error de base se relanza.
- **I30. La 0248 se rinde si una tabla está ocupada.** `SET LOCAL lock_timeout = '10s'` al empezar y `TO DEFAULT` al acabar. Detrás de una transacción larga, el paso de migración falla en unos 10 s y se reintenta, en vez de dejar en cola las altas y los cobros. El tamaño de `usage_ledger` en producción, que decide cuánto dura el relleno, lo lee la sesión madre.
- **I31. Panel** (auditoría de UI).
  - El foco nunca cae al `body`: tras comprobar la referencia, a una línea de estado que dice que está libre (no a «Trasladar», para que un segundo Enter no traslade); tras un rechazo o un error, al aviso.
  - Si dos partners se llaman igual sin distinguir mayúsculas, el select y el diálogo añaden los 8 primeros caracteres del id. El slug no distingue: en producción el de DEMO coincide con el nombre del real.
  - Si el traslado cerró algo, el aviso de éxito no caduca y se cierra a mano.

    Son los mismos estados y las mismas dos funciones que usa la retirada de una persona (`revoke`). Va antes de la bolsa porque `lower()` baja al rol de la aplicación, y `console_auth.*` no es suyo.
  - *Qué no cambia*:
    - `client_access` pasa al destino encendido y con sus módulos, como antes: el destino invita sin volver a configurar nada;
    - las filas de `client_access`, `client_memberships`, `client_invitations` y `client_phones` pasan al destino, como antes. Una fila que siguiera nombrando al origen nombraría a un segundo partner, y se borraría en cascada con él;
    - los datos y el historial de avisos se quedan con el cliente;
    - las conversaciones que una persona tomó a mano (`conversations.assigned_user_id`) siguen como estaban, igual que en una retirada. Tocarlas sería cambiar datos del cliente, fuera de esta decisión. Para Mouna, mirarlo antes de confirmar.
  - *Lo que cuenta*:
    - `closes` y `closed` llevan `people` (personas activas), `invitations` (pendientes) y `phones` (vivos), en la vista previa, la confirmación y `tenant.partner_moved`;
    - `travels` ya no lleva personas, teléfonos ni invitaciones;
    - la huella (D6) cubre los ids de las personas y de las invitaciones. Un teléfono más de una persona que ya se cierra no la cambia.
  - *Un principal con dos papeles* (persona del cliente y miembro activo de un partner; la invariante lo impide al invitar y al aceptar, pero los datos pueden traerlo): se cierra su acceso de persona del cliente (membresía, teléfonos) y **no** su sesión web, que es también la del partner. La puerta lite exige la membresía activa, así que no entra. El traslado lo anota en el log (`client_access.close_everyone.partner_sessions_kept`, sin correos).
  - *Volver a invitar: la regla que cambia.* Una retirada deja la fila en `revoked`, y `client_memberships.user_id` es único. Hasta ahora `invite` y `accept_invitation` respondían `already_member` a esa persona, porque `_home_of` no mira el estado: nadie podía volver a invitarla, ni tras un traslado ni tras una retirada a mano. Borrar las filas en el traslado lo habría evitado, pero borra en cascada `client_phones` y `client_push_deliveries` (`fk_client_phones_membership`, `fk_client_push_deliveries_phone`): eso es perder datos del cliente.
    - La regla nueva (`services/client_access.py`, `_revoked_here`, en `invite` y `accept_invitation`): una persona **retirada de este mismo cliente** se puede invitar otra vez por la ruta de siempre (`POST /console/clients/{ref}/client-members`). Al aceptar se reactiva su misma fila, con el partner y quien invitó de la invitación nueva. Sus teléfonos siguen cerrados: vuelve a entrar en la app.
    - Sin cambios: una persona activa del cliente sigue en `already_member`; la de otro cliente, aunque esté retirada, en `account_is_other_client`; un miembro de un partner, en `account_is_partner_member`.
    - **Alcance**: vale para cualquier persona retirada, también fuera de un traslado. Revertirlo es quitar las dos ramas de `_revoked_here` en `invite` y `accept_invitation`; entonces el destino no podría volver a invitar a la gente de un cliente trasladado.
  - *Pruebas*: `tests/integration/test_088_move.py` (nadie entra, la sesión ya no vale, la invitación no se acepta, el destino reinvita y la persona ve los avisos, el caso de dos papeles, el todo o nada), `tests/integration/test_088_reinvite.py` (la regla y lo que no cambia), `tests/isolation/test_088_move_console_sweep.py` (ninguna ruta `/console/lite/*` deja entrar con ninguna credencial de antes), `tests/isolation/test_088_one_owner.py` y `tests/isolation/test_088_move_as_production_role.py` (lo mismo con el rol de Aurora, sesiones incluidas).

**Efecto conocido, para decidir**
- **E1.** En la consola lite del cliente, el mes del traslado, el total del mes sale de `month_spent_micros` de la bolsa, que el traslado pone a cero. La serie del mes enseña todo el historial. Ese mes, el total y la suma de la serie no coinciden. No se arregla aquí: el total del mes de la bolsa es lo que necesita el destino (D3). Arreglarlo es que la portada lite sume la serie del mes, un cambio de la consola lite fuera de esta spec.
- **E2. El origen no puede volver a dar de alta la misma referencia por la API de partners** (revisión del 2026-12-04, caso límite aceptado). El cliente trasladado conserva su `tenants.slug`, que sale de `client_slug(partner de origen, referencia)` (`services/partner_clients.py:87`). Si el origen llama a la API de partners con esa misma referencia, el alta nueva choca con ese slug, no encuentra ningún vínculo suyo y responde «provisioning conflict» (`ProvisioningFailed`, `services/partner_clients.py:236-242`), no un 500. En ese archivo, la rama lleva `pragma: no cover - defensive`, pero ahora se alcanza. La consola no tiene el problema: `_free_ref` salta las referencias cuyo slug ya existe (D10). Arreglarlo sería que la API de partners eligiera otro slug, un cambio de esa API fuera de esta spec.
- **E3. Una pasada del presupuesto diario de Redis se apunta al origen** (revisión del 2026-12-04, aceptado). `_bump_budget` (`apps/worker/src/nexus_worker/metering/consumer.py:736`) suma el coste del lote al contador del partner que resuelve en ese momento. Un lote en vuelo durante el traslado puede sumarse al contador del origen. Es el tope diario de gasto en Redis, no el dinero: el cobro y el libro siguen al dueño (`ensure_owner`). El contador caduca solo al acabar el día.
- **E4. Un agente parado por su tope con el origen sigue parado tras el traslado**, y el destino no recibe aviso de ello. El aviso del tope al 80 % sí se rearma con el traslado (`hand_over`, `agent_monthly_spend.warned_at`). Para que el destino lo oiga el mismo día, `agent.cap.warning` y `agent.cap.reached` se liberan con `_BALANCE_KINDS`. El 8.2 de la spec solo habla de saldo bajo y agotado.
- **E5. El select de partner abre el traslado al cambiar** (anotado en la auditoría de UI, sin cambiar). Con partner actual, `billing-form.tsx` abre el diálogo en `onChange`. En Chrome de Windows y Linux, cada flecha sobre el select cerrado dispara `change` y abre la vista previa del partner de al lado. Cancelar devuelve el foco al select. No traslada nada sin confirmar.
