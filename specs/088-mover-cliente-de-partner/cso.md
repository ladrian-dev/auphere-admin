# Auditoría de seguridad `/cso`: spec 088, mover un cliente de partner

Fecha: 2026-12-03 · Rama `088-mover-cliente-de-partner-impl` · Base `d947da25` (develop) · Modo: diff, solo lectura.

## Veredicto

**Nada bloquea la fusión.** No hay hallazgos CRITICAL ni HIGH. Hay uno MEDIUM y dos LOW, los tres cerrados:

- El hallazgo 1 (MEDIUM) era una decisión de diseño de Luis. **Resuelto por decisión de Luis (2026-12-03), T099**: ninguna persona del cliente entra tras el traslado, y el destino las vuelve a invitar. Ver «Mitigaciones».
- El hallazgo 2 bloqueaba las reparaciones de CE-005 en producción. **Mitigado el 2026-12-03 (T097)**; ver «Mitigaciones».
- El hallazgo 3 obligaba a comprobar los datos antes de anular un pago antiguo de un cliente con dos vínculos. **Mitigado el 2026-12-03 (T098)**; ver «Mitigaciones».
- La revisión independiente del arreglo del hallazgo 1 encontró un MEDIUM más (R1, una carrera entre la aceptación y el traslado) y cuatro LOW. **R1, R2 y R4, mitigados en T100.** R3 (la SSE web) queda como seguimiento, y R5 es informativo. Ver «Revisión independiente de T099».

| Severidad | Hallazgos |
|---|---|
| CRITICAL | 0 |
| HIGH | 0 |
| MEDIUM | 1 (resuelto por decisión de Luis, 2026-12-03) |
| LOW | 2 (mitigados) |
| INFO | 0 (las notas informativas van en «Observaciones») |

## Alcance

- **Qué**: `git diff d947da25` más los archivos sin seguimiento (`git status --short -uall`). Son la API (`apps/api`), el consumidor de medición (`apps/worker/src/nexus_worker/metering/consumer.py`), el panel (`apps/admin`) y la migración `0248_client_partner_move.py`. Las referencias de diseño son `spec.md`, `research.md` (D1–D18, I1–I20) y `contracts/admin-api.md`.
- **Foco**: el que pide el encargo.
  - Aislamiento entre partners tras el traslado: consola, claves, máquinas, enlaces de alta, Companion y RLS.
  - Permiso `money`.
  - Revocación de credenciales.
  - Dinero: devolución, idempotencia, `ensure_owner`/`OwnerChanged` y pagos.
  - Entrada no confiable.
  - Migración 0248.
  - Dependencias.
- **Cómo**: lectura de código con trazado de rutas. No he ejecutado pruebas, ni contra una base ni contra staging o producción. No he cambiado código.
- **Lo que me he saltado de la skill `cso`, y por qué**:
  - No he escrito el informe JSON en `.gstack/security-reports/`: el encargo limita la escritura a este archivo.
  - No hay preguntas interactivas ni telemetría.
  - No he escaneado las skills globales (fase 8).
  - No he hecho arqueología de secretos en el historial (fase 2): no hay commits nuevos. En su lugar he buscado claves, correos y teléfonos en el diff y en los archivos sin seguimiento.
  - Las fases 4 a 6 (CI, infraestructura, webhooks) no aplican: el diff no toca flujos de CI, IaC ni receptores de webhooks.
  - La verificación de cada hallazgo la he hecho yo, releyendo el código con ojo escéptico, sin subagentes independientes.
- **Criterio**: un hallazgo exige un escenario de fallo concreto y la línea que lo motiva. Lo que no lo tiene va a «Observaciones».
- **Líneas**: las de «Hallazgos» y «Revisado sin hallazgos» son las del código el día de la auditoría; T097, T098 y T099 las han movido. Las de «Mitigaciones» son las del código actual.

## Hallazgos

| # | Sev. | Conf. | Archivo:línea | Escenario de fallo | Mitigación propuesta |
|---|---|---|---|---|---|
| 1 | MEDIUM | 7/10 | `apps/api/src/nexus_api/services/client_ownership.py:886-891` (las personas pasan al destino); `:522-536` (la vista previa solo da recuentos) | **Las personas del cliente que dio de alta el origen siguen entrando después del traslado.** Una cuenta de partner no puede ser también persona de un cliente (`account_is_partner_member`, `services/client_access.py:378-383`). Así que, si el equipo del origen quiere ver la consola lite del cliente (para dar soporte o para probarla), invita como persona del cliente un correo distinto que controla (`api/console/client_access.py:147`; la respuesta trae `accept_url`, la invitación dura 21 días). El traslado lleva al destino `client_memberships`, `client_invitations` y `client_phones` (3.2). Esas personas siguen leyendo las conversaciones y los contactos del cliente por el destino, sin plazo ni necesidad de calcular el momento. Las invitaciones pendientes se pueden aceptar después. La vista previa solo enseña «personas: N, invitaciones: N», así que el operador no distingue las personas del negocio (las que 3.2 quiere conservar) de las del origen (las que 4.6 quiere cortar). Lo que mitiga: el destino y el dueño del negocio ven la lista de personas en su consola y pueden retirarlas. Para Mouna, de DEMO a amacrux, el origen y el destino son la misma empresa. La confianza es 7/10 porque el camino del código es seguro y que existan esas cuentas es cosa de los datos. | Decidir con Luis. Opción mínima: que el traslado revoque las invitaciones pendientes cuyo `invited_by` sea un actor de la consola del origen (`console:` o `companion:` de un miembro del origen) y las cuente en «lo que se cierra». Opción completa: que la vista previa liste personas e invitaciones con el correo enmascarado y quién las invitó, marque las que invitó el origen y deje retirarlas en el mismo traslado. Mientras tanto, como paso del procedimiento: revisar la lista de personas del cliente antes de confirmar. Si se acepta el riesgo, dejarlo escrito en `research.md`. |
| 2 | LOW | 8/10 | `apps/api/src/nexus_api/services/client_ownership.py:1168-1173` (`repair` borra los vínculos de los otros partners); la ruta del token no mira el partner: `services/channel_signup_links.py:278` y `api/console/channel_signup.py:198` | **La reparación quita el vínculo de otro partner y no le cierra sus enlaces de alta.** Partimos de un cliente heredado con vínculos a A (el más antiguo, dueño) y a B (`links_disagree`). Un miembro de B genera desde su consola un enlace de alta de canal (`mint_link`, `api/console/whatsapp.py:182`, 7 días). El operador guarda Facturación con A, que es la reparación de 2.5 y la que prevé CE-005. `repair()` borra el vínculo de B, pero no revoca los enlaces de alta vivos del cliente, como sí hace el traslado (D13). B, que ya no gestiona al cliente, abre el enlace y conecta un canal suyo al cliente hasta 7 días después. `connect_with_link` solo mira el cupo de canales del dueño. Lo que mitiga: un enlace nuevo para el mismo agente y canal revoca el anterior (`uq_channel_signup_links_one_pending`, 0244). Los enlaces de máquinas de B quedan inertes, porque `/device/poll` filtra por el vínculo del partner de la máquina (`api/device_bridge.py:331-336`). | **Mitigado (T097).** Propuesta original: que `repair()` revoque, igual que `move_client` (`client_ownership.py:956-962`), los enlaces de alta vivos del cliente cuando borra el vínculo de otro partner, y que la respuesta de Facturación lo cuente. Las claves del cliente no hace falta revocarlas: solo las crea el panel y su texto lo recibe el operador, así que nada indica que las tenga B; como mucho, listarlas al operador. Añadir una prueba de aislamiento como `test_088_origin_credentials.py`, pero sobre una reparación `links_disagree`. Hacerlo antes de reparar en producción la lista de CE-005. |
| 3 | LOW | 7/10 | `apps/api/alembic/versions/0248_client_partner_move.py:105-116` (relleno); `apps/api/src/nexus_api/api/admin/tenant_payments.py:221` (anular) | **Anular un pago antiguo puede descontar al partner que no recibió el abono.** Antes de la 0248, `manual_payments.partner_of` abonaba al vínculo que devolviera `LIMIT 1` sin orden (`d947da25:services/manual_payments.py:54`). El relleno pone en `tenant_payments.partner_id` el vínculo más antiguo (`ORDER BY created_at, partner_id`). En un cliente heredado con vínculos a A y a B, si el abono `tenant_payment:{id}` fue a B y el relleno escribe A, anular el pago pasa `ensure_same_partner` (el dueño también es A) y `reverse_payment` descuenta de A, que nunca lo recibió, si tiene saldo. B se queda el abono. Antes de esta rama, anular y abonar usaban la misma consulta. Solo afecta a clientes con dos vínculos de partners distintos y un pago manual abonado: la cuenta de CE-005 dice cuántos hay. | **Mitigado (T098).** Propuesta original: rellenar `partner_id` desde el asiento del abono: `usage_ledger.partner_id` donde `idempotency_key = 'tenant_payment:' \|\| tp.id`. Si no hay asiento, quedarse con el vínculo más antiguo. `usage_ledger` tiene RLS forzada por `app.partner_id` (0094:103-112). Con el usuario de Aurora (dueño sin `BYPASSRLS`), el relleno no vería el libro sin nombrar cada partner, así que habría que recorrerlos o usar una función que lo permita. Si no se cambia la migración, listar antes de desplegar los pagos de clientes con dos vínculos y compararlos con su asiento. |

## Mitigaciones (2026-12-03)

**Hallazgo 1 (MEDIUM), resuelto por decisión de Luis (2026-12-03) en T099.** Sus palabras: «Solo el partner y los usuarios del partner pueden entrar al cliente, sigue la misma logica que existe». Ante «Ninguna persona del cliente entra tras el traslado; amacrux tiene que volver a invitar a la gente de Mouna», eligió «Todas fuera, se reinvitan» (`research.md` I23). Así, una persona que invitó el origen ya no sigue entrando, y no hace falta distinguirla de las del negocio: todas salen.
- `apps/api/src/nexus_api/services/client_ownership.py:1012`: `move_client` llama a `client_access.close_everyone` después de pasar las filas al destino y antes de la bolsa, que baja al rol de la aplicación.
- `apps/api/src/nexus_api/services/client_access.py:523-631` (`close_everyone`):
  - las membresías activas (`:589`) y las invitaciones pendientes pasan a `revoked`, con su línea `client_member.revoked`;
  - los teléfonos vivos del cliente se cierran con `member_removed` (`:607`, `client_phones.revoke_where`);
  - las sesiones web de esas personas se cierran (`:618`, `console_identity.end_all_sessions`);
  - son las mismas funciones que la retirada de una persona (`revoke`, `_end_sessions`);
  - un principal que además es miembro activo de un partner conserva su sesión web (`:612`), pero no entra en la lite: la puerta exige la membresía activa.
- `client_ownership.py:553-583` (`_people`), `:766-767` y `:848-850`: la vista previa y la confirmación cuentan `people`, `invitations` y `phones` en `closes` y `closed`, y van también en `tenant.partner_moved`. Los ids de personas e invitaciones entran en la huella (D6).
- **Lo que cambió para que el destino pueda reinvitar** (`client_access.py:362-380`, `_revoked_here`; `:404` en `invite`; `:682-700` en `accept_invitation`). Antes, una persona retirada no se podía volver a invitar a su cliente (`already_member`). Ahora sí: al aceptar se reactiva su misma fila. Una persona activa, una de otro cliente o un miembro de un partner siguen rechazados como antes. Luis confirmó la regla el 2026-12-04 («Sí, confirmo»; criterio 3.7). Borrar las filas en el traslado lo habría evitado, pero se llevaba en cascada `client_phones` y `client_push_deliveries`.
- Pruebas:
  - `apps/api/tests/integration/test_088_move.py:366` (`test_after_the_move_nobody_of_the_client_comes_in`):
    - las dos personas reciben 403 por la web, con el partner de origen y con el de destino;
    - por la app reciben `phone_closed` y el inicio de sesión no entra;
    - su sesión web ya no vale y la invitación pendiente da 404;
    - las filas se quedan, del destino y en `revoked`.
  - `:447` (`test_the_destination_invites_them_again_by_the_usual_route`): el destino reinvita por `POST /console/clients/{ref}/client-members`, la persona acepta con su cuenta de siempre y ve el aviso de audiencia cliente.
  - `:495`: el caso de dos papeles.
  - `apps/api/tests/integration/test_088_reinvite.py:57`: la regla de reinvitar y lo que no cambia, fuera del traslado.
  - `apps/api/tests/isolation/test_088_move_console_sweep.py:251` (`test_after_the_move_no_lite_route_lets_the_people_in`): cada ruta `/console/lite/*` y cada método, con cinco credenciales de antes (dos tokens web, uno de cuenta y dos teléfonos). Todas dan 401 o 403, y ninguna respuesta lleva una marca del cliente.
  - `apps/api/tests/isolation/test_088_move_as_production_role.py::test_the_move_does_the_same`: lo mismo con el rol de Aurora, con estados, teléfonos (`FORCE` por tenant) y sesiones.

**Hallazgo 2 (LOW), mitigado en T097.** La reparación cierra lo que deja abierto el partner cuyo vínculo borra, como el traslado.
- `apps/api/src/nexus_api/services/client_ownership.py:1296-1314`: `repair()` calcula los partners que salen, que son los de los vínculos que borra. Antes del borrado lee sus máquinas y los enlaces de alta vivos, y después los cierra.
- `:644-666` (`_machine_links_of`): los enlaces vivos de las máquinas de cada partner que sale, leídos con `partner_declared(partner, workstation_manager=True)`.
- `:626-641` (`_live_signups`): los enlaces de alta vivos del cliente, todos, porque la tabla no lleva partner. El traslado usa el mismo ayudante (`:623`).
- `:669-690` (`_close_links`): `removed_at` y `revoked_at`. El traslado también lo usa (`:1070`).
- No revoca claves de API. Si no se borra ningún vínculo (`no_link`, o solo difiere `tenants.partner_id`), no cierra nada.
- Lo cerrado (`{"machines", "signup_links"}`) va en:
  - `Ownership.closed`;
  - el evento `tenant.repaired` (`:1191`, `:1334`);
  - la respuesta de `PUT billing` (`api/admin/tenants.py:563`, `:630`, `:698`; `schemas/billing.py:34-63`; contrato §3).
- Pruebas:
  - `apps/api/tests/isolation/test_088_repair_closes_origin.py`: el enlace de alta responde como uno revocado; la máquina de B, cerrada, y la de A, viva; las claves pasan antes y después; una reparación sin vínculo borrado no cierra nada.
  - `apps/api/tests/isolation/test_088_move_as_production_role.py::test_the_repair_closes_the_same`: el mismo caso con el rol de Aurora. Sin `partner_declared`, cierra 0 máquinas, y la prueba lo detecta.

**Hallazgo 3 (LOW), mitigado en T098.** El relleno de `tenant_payments.partner_id` sale del asiento del abono.
- `apps/api/alembic/versions/0248_client_partner_move.py:80-95` (`PAYMENTS_FROM_THE_LEDGER`): `usage_ledger` con `idempotency_key = 'tenant_payment:' || id`, la clave de `manual_payments.credit_key`, igual en `d947da25`.
- La RLS forzada del libro se resuelve partner a partner con `set_config('app.partner_id', …, true)` y el GUC vacío al final, como la 0158. No se quita `FORCE`: eso bloquearía el libro con `ACCESS EXCLUSIVE` durante toda la transacción de Alembic.
- `:100-110` (`PAYMENTS_FROM_THE_OLDEST_LINK`): sin asiento, el vínculo más antiguo; sin vínculo, `NULL`.
- Pruebas:
  - `apps/api/tests/integration/test_088_migration.py::test_the_backfill_takes_the_partner_the_ledger_credited`: baja a la 0247 y sube; el pago abonado al vínculo más nuevo se queda con ese partner, y uno sin asiento, con el más antiguo.
  - `apps/api/tests/isolation/test_088_move_as_production_role.py::test_the_backfill_reads_the_ledger_as_auroras_owner`: el SQL del relleno, con el rol que imita a Aurora. Un `UPDATE … FROM usage_ledger` sin contexto pasa la primera prueba y falla esta.

## Revisión independiente de T099 (2026-12-03)

Un agente de solo lectura, que no escribió el arreglo, revisó `close_everyone`, la regla para volver a invitar y su relación con el traslado. Encontró un MEDIUM y cuatro LOW.

| # | Severidad | Hallazgo | Estado |
|---|---|---|---|
| R1 | MEDIUM (7/10) | **Una aceptación cruzada con el traslado deja a la persona dentro.** `accept_invitation` solo bloqueaba el correo. Una persona retirada con una invitación pendiente de su partner aceptaba con el traslado en vuelo: su `UPDATE` esperaba a la fila y se aplicaba encima, y quedaba `active` con el partner de destino, que no la había invitado. | **Mitigado (T100).** `accept_invitation` retiene al dueño con `owner_of` (`services/client_access.py:696`) y vuelve a leer la invitación con `FOR UPDATE`; si ya no está pendiente o no es del dueño, `invitation_gone` (`:708`). Prueba: `tests/isolation/test_088_people_during_move.py`, que daba 200 y ahora da 404. |
| R2 | LOW (7/10) | **Filas que llegan tarde.** Una invitación del origen hecha con el traslado en vuelo se escribía al confirmarlo y su correo salía después. Una aceptación nueva en la misma ventana dejaba una membresía `active` a nombre del origen, que bloqueaba la reinvitación del destino. | **Mitigado (T100).** `_own` (`api/console/client_access.py:81`) retiene al dueño antes de comprobarlo, así que el origen recibe 404. La aceptación, por R1. Prueba: la misma, que daba 201 y ahora da 404. Queda un teléfono que se empareja en la ventana (`api/app_public.py:181-199`, tres transacciones): figura vivo, pero no da entrada, porque `open_client` exige el vínculo del dueño. |
| R3 | LOW (8/10) | **La SSE de la Bandeja web no vuelve a autorizar.** Una consola abierta antes del traslado sigue recibiendo los metadatos de `inbox:{tenant}` (ids, estado y hora; no el contenido) hasta que se desconecta (`api/console/lite/inbox_stream.py:58`). Pasa igual con una retirada normal, antes de esta rama. | Abierto, como seguimiento: poner tope a la línea web, como ya tiene la de los teléfonos, o volver a resolver el principal en cada latido. |
| R4 | LOW (7/10), anterior a esta rama | La segunda lectura de `_accept_client` (`api/console/invitations.py:233`) devolvía el objeto de la primera transacción: una invitación retirada mientras se verificaba la contraseña se aceptaba igual. | **Mitigado (T100)** por la relectura fresca de R1. |
| R5 | Informativo | El destino ve el historial de auditoría entero del cliente, con los actores del origen, y el origen lo pierde. | Es lo que pide 3.1: el historial de auditoría viaja con el cliente. |

Además, `close_everyone` no comprobaba que el cliente estuviera declarado: un llamante futuro que lo olvidara cerraría cero teléfonos en Aurora, sin error. Ahora falla en alto (`services/client_access.py:558`), con su prueba.

La revisión confirmó también que las tres lecturas nuevas no ven cero filas en Aurora. `client_memberships` y `partner_memberships` no tienen RLS, y `client_phones` se lee con el cliente declarado. También confirmó que, tras el traslado, todas las filas de personas quedan a nombre del destino.

## Revisión independiente del 2026-12-04

Dos revisores de solo lectura de la sesión madre, con pruebas de concepto, más una auditoría de UI. Todo lo que sigue se mitigó con su prueba en rojo primero (T101–T108). Los criterios son de la sesión madre y Luis los confirma (`research.md` I25–I31).

| # | Severidad | Hallazgo | Estado |
|---|---|---|---|
| V1 | HIGH | El dinero cruzaba de partner tras un traslado. El reparto en bolsas del origen y las rutas de la bolsa no miraban de quién es hoy el cliente: el dinero del origen acababa en la bolsa del destino, o el destino retiraba el del origen. | Mitigado (T101): 409 `not_owner` y sumas solo con los clientes de hoy. |
| V2 | MEDIUM | La reparación dejaba viva una clave del partner que sale. | Mitigado (T103). |
| V3 | MEDIUM | La reparación dejaba la bolsa, el acceso y las personas en el partner que sale. | Mitigado (T104): se rechaza con `repair_requires_move`. |
| V4 | LOW | La reparación revocaba enlaces de alta sin rastro. | Mitigado (T105), también en el traslado. |
| V5 | LOW | Dos interbloqueos entre un cobro y el traslado, y errores de base que acababan en 500. | Mitigado (T106). |
| V6 | LOW | La 0248 podía quedarse en cola detrás de una transacción larga. | Mitigado (T107). |
| V7 | MEDIUM (UI) | El foco caía al `body` en cuatro flujos del diálogo. | Mitigado (T108). |
| V8 | MEDIUM (UI) | Partners de nombre casi igual. | Mitigado (T108), con el prefijo del id. |

Abiertos y aceptados: E2 a E5 de `research.md`, y R3 de la revisión anterior (la SSE de la Bandeja web).

## Revisado sin hallazgos

### Trazado en el código

- **Permiso `money` en la API.**
  - `require_money` (`api/admin/operator.py:67-75`) se apoya en `require_enabled_operator`, y `has_permission` falla cerrado: un permiso o rol desconocido da `False` (`core/operator_permissions.py`).
  - Las dos rutas de `partner_move.py` llevan el token de administración en el router y `require_money` en cada ruta, también la vista previa (I18).
  - `PUT /admin/tenants/{id}/billing` exige `money` solo en las ramas que escriben la pertenencia, asignar y reparar (`api/admin/tenants.py`, `_settle_partner`). Los rechazos (`partner_required`, `move_requires_preview`) no escriben.
  - `POST /admin/partners/{pid}/tenants` comprueba `money` antes de leer nada.
  - `money_operator_or_refuse` no mira si el operador está habilitado, pero lo recibe de `operator_from_header`, que sí lo mira (`operator.py:87-113`).
- **Permiso `money` en el panel.** `requireOperator("money")` está en `previewPartnerMoveAction`, `confirmPartnerMoveAction`, `updateTenantBillingAction` y `linkPartnerTenantAction`. La tarjeta de edición de Facturación y la de «Alta manual» no se pintan sin `can(operator, "money")`.
- **Un solo escritor de la pertenencia** (barrido de `apps/api/src` y `apps/worker/src`).
  - `tenants.partner_id` de un cliente que ya existe solo se asigna en `client_ownership.py:884`, `:1121` y `:1183`. Los demás sitios que lo escriben son constructores de clientes nuevos (`tenant_lifecycle.create_client`, `partner_clients`).
  - `TenantUpdateIn` (panel) y `ClientUpdateIn` (consola, `name` y `timezone`) no aceptan `partner_id` y llevan `extra="forbid"`. `TenantCreateIn` tampoco lo acepta.
  - Los vínculos solo se borran o se actualizan en `client_ownership.py` (`:860`, `:866`, `:1169`). Solo los crean, además, las altas de clientes nuevos.
- **Revocación en el traslado.**
  - Claves vivas y rotadas en gracia: `expires_at` futuro o nulo y (`revoked_at` nulo o `grace_expires_at > now`), en `client_ownership.py:557-568`. Se revocan con `grace_expires_at = NULL` y fila `tenant_key.revoke` (`:928-948`).
  - `api_keys` no tiene RLS (0047 solo concede `SELECT` a `nexus_app`). `require_partner_key` no cachea la validación (`core/partner_auth.py`): la revocación vale en la petición siguiente.
  - Las claves del cliente solo las crea y rota el panel (`api/admin/tenant_keys.py`, `api/admin/partners.py`); la consola de partner solo crea claves de partner.
  - Enlaces de máquinas: se leen con el cliente declarado; la política `device_client_links_tenant_isolation` de 0107 los deja ver todos. Se cierran los que no son de una máquina del destino (`:569-581`).
  - Enlaces de alta vivos (`:582-591` y `:956-962`): `channel_signup_links` no tiene RLS a propósito (0160), así que el traslado los ve todos.
  - Todo lo que se cierra entra en la huella: si cambia entre la vista previa y la confirmación, el traslado responde `preview_stale`.
- **Aislamiento de consola.**
  - Toda ruta con `{ref}` pasa por `resolve_mapping` (`api/console/deps.py:78`), que da un 404 opaco sin vínculo.
  - El puente de máquinas filtra por el vínculo del partner de la máquina (`api/device_bridge.py:331-336`, `:376-386`) y `declare_link` busca `(partner de la máquina, ref)`.
  - El Companion resuelve el cliente con el vínculo vivo al arrancar y al reanudar (`api/console/companion.py:985` y `:2349`, `belongs_to`).
  - Los tokens del teléfono solo llevan `phone_id` y el partner sale de la fila, que el traslado reescribe.
  - El QA usa `thread.tenant_id`, pero es solo de operadores (`require_qa_operator`).
- **RLS.**
  - El diff no añade `SECURITY DEFINER`, ni `row_security = off`, ni `BYPASSRLS`.
  - `partner_declared` pone `app.partner_id` sin bajar de rol y solo envuelve lecturas filtradas por ese mismo partner.
  - `PUT billing` pasa de `nexus_app` al rol de conexión con `declare_tenant`, y hace falta: `nexus_app` solo puede leer `partner_tenants` (0047). El filtro de `AgentSale` es ahora explícito.
  - El traslado escribe como plataforma y deja la bolsa para el final, con `apply_partner_to_session`.
- **Dinero.**
  - `lower()` (`services/wallet/bags.py:375`) usa la clave `move:{tenant}:{move_id}` con `uuid4` por traslado: A→B→A devuelve cada vez y no reutiliza un traspaso viejo. Un reintento HTTP tras confirmar da `same_partner`, así que no hay doble devolución.
  - La bolsa se lee `FOR UPDATE` antes de la vista previa y `hand_over` rechaza una bolsa con saldo.
  - `ensure_owner` toma `FOR SHARE` sobre el vínculo o el cliente antes de bajar de rol, en las cinco escrituras (`debit_wallet`, `record_absorbed`, `charge_turn`, `charge_tests`, `charge_schedule`). El consumidor pasa `expected_partner` en todas (`consumer.py:446-554`) y reintenta el grupo una vez. Las claves de idempotencia son únicas en toda la tabla, así que el reintento no cobra dos veces.
  - Anular y reabonar un pago comprueban `ensure_same_partner`, y el abono se descuenta de `payment.partner_id`. Por la ruta de otro partner, el pago no aparece (404).
- **Entrada no confiable.**
  - La referencia se valida con `[A-Za-z0-9._:-]{1,255}`, la misma regla del alta de la consola (`api/console/schemas.py:181`), y viaja siempre parametrizada.
  - `preview_hash` tiene longitud acotada y solo se compara; no es un secreto.
  - Los ids de ruta, consulta y cuerpo van tipados como UUID, y `PartnerMoveIn` lleva `extra="forbid"`.
  - La limpieza de D7 usa `contains(..., autoescape=True)`.
  - El panel no usa `dangerouslySetInnerHTML` ni enlaces construidos con datos, y codifica los ids en las rutas nuevas (`encodeURIComponent`).
- **Migración 0248.**
  - El disparador toma el bloqueo consultivo y después hace el `EXISTS`. `partner_tenants` no tiene RLS (0047 solo concede `SELECT`), así que la comprobación ve todas las filas, sea cual sea el rol que inserte.
  - La función es `SECURITY INVOKER`: no eleva privilegios.
  - Ningún código de producción toca `session_replication_role`, que es lo único que salta el disparador y exige superusuario.
  - `downgrade` deshace las cuatro piezas.
- **Dependencias.**
  - Ni `package.json`, ni `pyproject.toml`, ni `uv.lock`, ni `pnpm-lock.yaml` aparecen en el diff ni entre los archivos sin seguimiento. Los lockfiles siguen en git.
  - Los imports nuevos son de la biblioteca estándar o de paquetes que ya estaban (`lucide-react`, `sonner`, `@nexus/ui`).
- **Secretos y datos personales.** No hay claves, tokens, teléfonos ni correos reales en el diff ni en los archivos sin seguimiento. Solo aparecen direcciones de prueba en los fixtures.

### Cubierto por pruebas, según su docstring y los nombres de sus pruebas (no las he ejecutado ni he leído sus aserciones)

- `tests/isolation/test_088_move_as_production_role.py`: la vista previa, el traslado, la asignación, la reparación y los rechazos con un rol como el de Aurora (dueño de las tablas, sin `BYPASSRLS`). Es lo que respalda que `partner_declared` abre `workflow_packs`, `partner_allocations`, `partner_devices` y `partner_model_allowlist` (I20).
- `tests/isolation/test_088_move_console_sweep.py`: el barrido de rutas de consola del origen y del destino (D14).
- `tests/isolation/test_088_origin_credentials.py`: claves, también una rotada en gracia; máquina; enlace de alta; Companion.
- `tests/isolation/test_088_one_owner.py`: el disparador y la respuesta única de quién es el dueño tras reparar. Por los nombres de sus pruebas, no comprueba los enlaces de alta del partner retirado: era el hueco del hallazgo 2, que ahora cubre `tests/isolation/test_088_repair_closes_origin.py`.

## Observaciones (sin escenario concreto o fuera del cambio)

- **Consentimientos de conectores iniciados por el origen (variante de D13, sin verificar).** La consola del origen puede iniciar un consentimiento OAuth de Composio sobre el cliente (`api/console/tools.py:475`). La respuesta trae `signed_consent_url`, y el conector queda pendiente con `consent_token` (7 días). La conexión la cierra el webhook de Composio por `composio_connection_id` (`services/connectors/service.py:491-525`), sin mirar quién la inició. Si la petición de conexión de Composio sigue viva después del traslado, el origen podría completarla con una cuenta suya y el agente del cliente escribiría en ella. El traslado no cancela los consentimientos pendientes. La ventana depende de cuánto vive en Composio una conexión iniciada, y no lo he comprobado. Si dura horas, que el traslado limpie `consent_token` de los conectores pendientes del cliente y los cuente en «lo que se cierra».
- **Carrera con lo que la consola del origen crea durante el traslado.** `client_scope` resuelve el vínculo en una transacción corta y escribe en otra. Un enlace de alta, una invitación o un consentimiento creados en el mismo instante del traslado esperan el bloqueo del cliente (la FK) y se insertan después, vivos. En la práctica no se puede explotar: crear algo entre la vista previa y la confirmación cambia la huella y da `preview_stale`. El mismo mecanismo permite al origen estorbar el traslado generando enlaces sin parar. Es denegación de servicio, y el remedio del operador es suspender al origen.
- **Modelo de confianza ADR-034.** `money` en la API se apoya en `X-Operator-Id`, que manda quien tiene el token de administración. Protege de un fallo del panel, no de un token robado.
- **Preexistente, fuera de la 088.**
  - `PUT billing` sigue cambiando plan, precio y fecha sin `money` (spec 079, fase 2).
  - `POST /admin/partners/{pid}/payments/{id}/credit` usa `require_operator`, sin mirar si está habilitado.
  - `linkPartnerTenant` en `backend.ts` interpola `partnerId` sin codificar, como el resto del archivo.
  - La regla de referencias del alta acepta `.` y `..`.
  - Los avisos de audiencia cliente se identifican por `(partner, referencia)`, sin `tenant_id`, y el borrado definitivo de un cliente no los limpia. Si el destino usó la misma referencia con un cliente borrado, las personas del cliente trasladado verían esos avisos viejos. El `payload` no lleva contenido de mensajes (decisión C8). El traslado es una vía más hacia esto; `create_client` ya la tenía.
- **Auditoría que viaja (3.1, aceptado por la spec).** El destino ve el historial de auditoría del cliente, con los correos de los miembros del origen como actores (`console:<correo>`). Los operadores salen como «Auphere», y `before` y `after` no se sirven.
- **`partner_declared` no restaura los GUC si algo falla dentro** (`core/partner_context.py:88-130`). Se apoya en que la transacción se pierde, y todos los que lo llaman propagan la excepción. Si alguien lo usa más adelante dentro de un `try` que sigue, que lleve `try/finally`.
- **La función del disparador no fija `search_path`.** Es `SECURITY INVOKER`, como la de la 0153, y `nexus_app` solo puede leer `partner_tenants`. Fijar `SET search_path = public` sería higiene, no una corrección.
- **`_record_build_line` y el contador de gasto de Redis no comprueban el dueño** (`consumer.py:653`, `:768`). No descuentan saldo de ningún partner (la partida de construcción la paga Auphere), pero en la pasada que se cruza con un traslado pueden sumar al tope del origen.
- **`downgrade` de la 0248 borra `tenant_payments.partner_id`.** Si se baja después de un traslado, el código anterior anularía contra el dueño actual. Es una nota de operación.

## Aviso

Esta auditoría la ha hecho una IA a partir de patrones y de leer el código. No sustituye una auditoría de seguridad profesional: puede pasar por alto vulnerabilidades sutiles o malinterpretar flujos de autorización complejos. Para sistemas en producción con datos personales o dinero, conviene una prueba de intrusión de una empresa especializada. Úsala como primera pasada entre auditorías profesionales, no como única defensa.
