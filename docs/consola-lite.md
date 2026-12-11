# La consola lite — spec viva

> Qué existe hoy de la consola del **cliente final** dentro de `apps/console`
> y de `/console/lite/*` en `apps/api`. Nace con la spec
> [030](../specs/030-consola-lite-del-cliente/spec.md) y su porqué está en
> `kb/Auphere/nexus/decisions/ADR-041-consola-lite-del-cliente-final.md`. Se
> actualiza en el mismo commit que cambia lo que describe (constitución §IX).
>
> La misma consola en el teléfono —la app Auphere Customers, spec 031— se
> describe aparte: [app-movil.md](app-movil.md).

## Qué es

La misma consola de partners, abierta a un segundo tipo de persona: el
**usuario de cliente**, atado a un solo cliente (tenant) de un partner. Ve los
módulos que se eligieron para su cliente —Panel, Bandeja de entrada, Reservas,
Consumo— y nada más. Agentes y Negocio fueron suyos con la spec 047 y salieron
con la [056](../specs/056-correcciones-levantamiento-qa/spec.md) (requisito 2):
ahora son solo del partner ([más abajo](#lo-que-la-spec-047-cambió-aquí-ola-8-agentes-y-negocio-ola-9-corregir-respuestas)).

## Acceso, desde el panel o desde la consola de partners

Dos puertas con las **mismas reglas**, porque llaman a los mismos servicios
(`services/client_access.py`) y hablan la misma forma
(`api/schemas_client_access.py`):

- **El panel de Auphere**: pestaña **Acceso** en la ficha del tenant
  (`apps/admin/src/app/(dashboard)/tenants/[id]/access/`), sobre
  `/admin/tenants/{tenant_id}/client-access` y `…/client-members`
  (`api/admin/client_access.py`).
- **La consola de partners** (spec 056, requisito 3; D3, D4): pestaña
  **Acceso** en la ficha del cliente, solo para owner y admin, sobre
  `/console/clients/{ref}/client-access` y `…/client-members`
  (`api/console/client_access.py`). Se describe en
  [console.md](console.md#acceso-del-cliente). Su respuesta es la del panel sin
  `partner`.

> **Riesgo aceptado por el owner (D3, 2026-11-07), dicho tal cual.** La pestaña
> del partner hace exactamente lo mismo que la del panel, Bandeja incluida, sin
> solicitudes ni aprobación de Auphere. Así que **un partner puede invitar a una
> persona suya a la consola de su cliente y, con la Bandeja encendida, leer las
> conversaciones del cliente**, que es lo que la garantía C8 de ADR-041 prohíbe.
> Lo que lo acota, y nada más: las rutas del partner siguen sin cuerpos (ni
> conversaciones, ni contactos, ni el texto de los avisos; requisito 4 y
> `tests/isolation/test_console_client_access_scope.py`), `invite` rechaza un
> correo con cuenta de partner o de otro cliente (409
> `account_is_partner_member`, `account_is_other_client`), así que haría falta
> otro correo, y cada invitación queda en la auditoría con el correo de quien la
> hizo. Se buscará una solución estable más adelante. Está escrito también en la
> enmienda de ADR-041 en la KB.

Lo común a las dos:

- **Elegible**: el tenant está en `partner_tenants` y no está archivado. Los
  directos de Auphere cuelgan de Auphere Internal Partner.
- **Módulos por cliente**: `panel`, `inbox`, `reservas`, `usage`, guardados en
  `client_access.modules` en el orden de la barra (`CLIENT_MODULES`). `agents` y
  `business` están retirados (`RETIRED_CLIENT_MODULES`, spec 056): las dos
  puertas los rechazan con `422 unknown_module` y la migración 0224 los quitó de
  todos los clientes (y apagó el acceso del que solo tenía esos). Encendido exige al menos
  uno; la Bandeja exige un WhatsApp conectado **al elegirla**; Reservas exige
  el modo (Servicios o Aforo, y en Aforo el tipo de negocio) la primera vez, y
  cambiarlo con reservas vivas pide decidir qué pasa con ellas
  ([reservas.md](reservas.md#activarlo-panel-de-operador)). Reservas **no
  depende del acceso** (spec 048, decisión 16): con `reservas` en la lista, el
  agente reserva aunque el acceso de las personas esté apagado; `enabled` solo
  dice quién puede entrar.
- **Personas**: invitación de un solo uso (hash SHA-256, 21 días) por correo
  y también impresa al operador. Reenviar retira el enlace anterior. Revocar a
  una persona o apagar el acceso **cierra sus sesiones** en la misma
  transacción.
- **El enlace para pasar a mano** es `accept_url`: absoluto, lo construye la API
  con `console_link` desde `NEXUS_CONSOLE_BASE_URL`, igual que el del correo.
  `accept_path` sigue en la respuesta, pero desde el panel no abre nada. El
  panel lo enseña una sola vez, con su resultado, en un aviso que se queda hasta
  que el operador lo cierra o hasta que un enlace nuevo o una revocación lo deja
  sin efecto (`access/people-section.tsx`). Si el correo no salió, es una alerta
  y no un toast. El token vive en la memoria de la página, nunca en su dirección,
  así que recargar pierde el aviso: de ahí en adelante, Reenviar. Ni el panel ni
  la API guardan si el correo salió; esa fecha solo existe para la invitación de
  propietario (spec 052).
- **Quién firma**: en el panel, cada llamada lleva `X-Operator-Id` (ADR-034);
  sin él, 400, y la auditoría escribe `operator:<correo>`. Desde la consola de
  partners firma `principal.actor` (`console:<correo>`). Las dos con el tenant
  del cliente. Las frases dicen «{actor} cambió el acceso de {client} a su
  consola» (y las de invitar, reenviar y retirar), reescritas por la migración
  0225: la Auditoría del partner enseña el correo de su persona o «Auphere» si
  fue un operador (`_human_actor`).
- **Un límite al invitar desde el partner**: `console_client_invites_per_minute`
  (5 por defecto) invitaciones y reenvíos por partner y minuto, y `429
  rate_limited` por encima. Cada una manda un correo, y Resend lo comparten
  staging y prod. El panel no tiene límite.
- **Declara su cliente** (`declare_tenant`, `core/tenant_context.py`): las
  rutas usan la sesión de plataforma —leen `partner_tenants`, que la RLS
  escondería al rol `nexus_app`— y tocan tablas de cliente (`channels`,
  `conversations`). En producción la guarda de aislamiento corta esa consulta
  sin `app.tenant_id` y la pestaña daba 500 (bug `acceso-500-en-produccion`,
  2026-10-12); lo fija `tests/unit/test_admin_client_access_strict_isolation.py`
  con la guarda en modo de corte.
- Siembra local: `apps/api/scripts/dev_seed_client_access.py`.

## Identidad y frontera

- **Tablas propias** (migración 0147): `client_memberships` y
  `client_invitations`, hermanas de las del partner y separadas a propósito.
  Una cuenta es de un partner o de un cliente, nunca de los dos ni de dos
  clientes: lo comprueban la invitación y la aceptación (también la del
  partner) bajo un bloqueo consultivo por correo.
- **Dos puertas**: `require_console_principal` resuelve solo contra
  `partner_memberships`; `require_client_principal` (`core/client_auth.py`)
  solo contra `client_memberships`. El token es el mismo
  (`{sub, partner_id, role: "client"}`); el claim no decide, la tabla sí. No
  exige `partners.console_enabled`.
- **El cliente no es un argumento**: las rutas `/console/lite/*` no llevan
  `ref`; `lite_scope` (`api/console/lite/deps.py`) fija `app.tenant_id` desde
  la membresía.
- **La sesión distingue**: `PrincipalOut.kind` (`partner` | `client`),
  `client_name` y `modules`. En la consola, `Principal` es una unión
  (`PartnerPrincipal` | `ClientPrincipal`); cada página llama a
  `requirePartnerPrincipal` o `requireClientPrincipal(module)` (lo vigila
  `src/app/__tests__/page-guards.test.ts`), y `can()` responde `false` para
  `role: "client"`.
- **Sin pantalla intermedia** (T111): una persona de cliente que escribe a mano
  una ruta que no es suya va a su primer módulo **desde el layout** de
  `(console)`, antes de que empiece el stream (un 307 de verdad). El layout lee
  la ruta de `x-pathname`, que pone `proxy.ts` y que pisa lo que mande el
  navegador; la regla es `clientModuleOfPath` (`lib/principal-access.ts`), y
  el barrido de páginas la ata a las que llaman a `requireClientPrincipal`. Los
  guardias por página siguen siendo la puerta: el layout solo adelanta la
  redirección. Hacía falta porque la del guardia se lanzaba bajo
  `(console)/loading.tsx` y, en las páginas sin `loading.tsx` propio, rompía el
  Router de Next (React #310): un segundo de «This page couldn't load», sin
  traducir, antes del Panel.
- **E2E** (`apps/console/e2e/lite.spec.ts`, proyecto `lite`, T105): como
  persona de cliente, axe sin graves ni críticas en `/`, `/inbox`, el hilo
  abierto y `/usage`, sin desbordes a 360 y 1920 px ni con el texto un 30 % más
  largo, en ES y EN y en claro y oscuro; la frontera, sin errores de página.
  `client.setup.ts` entra una vez: el login admite 10 intentos por minuto y
  correo.
- **Avisos**: `console_notifications.audience` (`partner` | `client`); la campana
  del partner lista `partner`, la del cliente (`/console/lite/notifications`)
  solo `client` de su `external_client_ref`. Una sola lógica (`Viewer`).
- **Barridos**: `tests/isolation/test_lite_route_scope.py` (cada ruta del
  partner da 403 a un cliente y cada ruta lite al partner),
  `test_lite_client_vs_client.py` (dos clientes del mismo partner) y
  `test_21_rls_covers_every_tenant_table.py` (las dos tablas de identidad,
  justificadas).

## Panel y Consumo de un cliente

**Las mismas funciones que la consola del partner, con un solo cliente**, para
que cada cifra coincida al céntimo con la que el partner ve de ese cliente
(lo fijan `test_lite_home.py` y `test_lite_usage.py` comparando con
`/console/home` y `/console/usage/spend?client=`).

- **Panel** (`GET /console/lite/home`, `services/lite_home.py`):
  `tenant_snapshots`, `trend_block`, `review_block`, `credit_burn`,
  `allocations_for` y `spend_block` con `[tenant_id]`. Del libro solo se toman
  las filas del cliente (nunca la clave `None` del Companion). «Esperan a una
  persona» solo con Bandeja; el desglose por agente solo con más de un agente;
  sin semana anterior, sin variación; sin gasto, sin días; sin tope, «sin tope
  asignado». «Necesita tu atención» dice a quién pedir saldo (el partner, o
  Auphere si su slug está en `NEXUS_AUPHERE_PARTNER_SLUGS`) y no ofrece compra.
- **Consumo** (`/console/lite/usage/{summary,spend,detail,export.csv}`):
  `spend_report`, `bucket_report` y `csv_export`, extraídas de
  `api/console/usage.py` sin cambiar la respuesta del partner. Solo tráfico del
  cliente (`source = channel`: el Playground es la prueba del partner). Nada del
  partner entero: ni su saldo, ni lo gastado fuera de clientes, ni su tope de
  mensajes, ni sus alertas. Saldo de solo lectura (C2): sin comprar, sin mover
  topes, sin alertas.
- **Con bolsas, el gasto es el de la bolsa** (spec 047, 46.7; bug
  `gasto-del-mes-a-cero-con-bolsas`, `.specify/bugs/gasto-del-mes-a-cero-con-bolsas/`).
  El turno se cobra solo de la bolsa (`wallet/turns.charge_turn`) y el libro de
  la cuenta no lo ve, así que «Gasto del mes», el reparto por agente, la
  proyección y la gráfica de Consumo salen de `wallet/bags.bag_spend`: el gasto
  del mes de la bolsa (`spent_this_month`, la misma cifra que la bolsa del
  partner) y sus cobros `debit_turn` y `debit_tests` por día UTC y agente. Van en
  la moneda de la bolsa (`currency` en `spend_month`, en `month` de
  `/usage/summary` y en `/usage/spend`) y la consola formatea con ella. El Panel
  del cliente en la consola del partner (`/console/clients/{ref}/panel`) lee lo
  mismo. Sin bolsas, el libro de siempre. Lo fija
  `tests/integration/wallet/test_client_month_spend_from_bag.py`.
- **Días y horas, en la zona y el formato del negocio** (spec 091): Panel, Bandeja, Reservas y sus
  ajustes dicen día y hora en la zona del negocio y su formato (`LiteBusinessOut.clock`; la consola
  nunca mira el país). **El dinero sigue en días UTC** a propósito (cartera, alertas e informe de
  gasto): un cobro pertenece a un día, no a una hora local.
- **Consola**: `/` y `/usage` son las mismas URLs para las dos personas; la
  página pinta `LitePanel` / `LiteUsage` (`components/lite/`) para un cliente.
  El CSV sale por `/api/lite/usage/export` (`proxyClientDownload`, guarda de
  módulo).
- **El doble débito del tope, arreglado** (bug `doble-cobro-del-tope`,
  `.specify/bugs/doble-cobro-del-tope/`). Del 2026-09-02 (2026-09-13 en
  producción) al arreglo, cada turno bajaba el tope del cliente dos veces
  (`debit_wallet` y `debit_allocation`), también sin cobro, y el asiento
  `…:allocation` inflaba el gasto. Ahora el tope solo lo baja `debit_wallet`,
  por lo cobrado; las sumas de gasto ignoran los asientos `…:allocation` que
  quedan en el libro; y la migración `0156` devolvió a cada cliente lo
  descontado de más en su semana. Lo fija
  `tests/integration/test_channel_debit_once.py`.

## La Bandeja de entrada

Solo para un cliente con el módulo `inbox` (y, al elegirlo, un WhatsApp de
Meta conectado). API en `api/console/lite/{inbox,inbox_media,inbox_stream}.py`;
consola en `app/(console)/inbox/` y `components/inbox/`.

**La única parte de la consola que devuelve cuerpos de mensaje** (excepción
a C8, razonada en ADR-041): C8 protege las palabras del cliente final frente
al *partner*; el negocio leyendo sus propias conversaciones no cruza esa
frontera. Lo que impide que sea un agujero:

- solo la alcanza la persona de un cliente con `inbox`
  (`require_client_principal("inbox")`); un miembro del partner o un cliente
  sin el módulo reciben 403 en todas sus rutas
  (`tests/isolation/test_lite_bodies_only_in_inbox.py`);
- todo corre bajo la RLS del cliente: un id de otro cliente es el mismo 404
  que uno inventado (`test_lite_client_vs_client.py`, también para
  conversación, mensaje y respuesta guardada, de lectura y de escritura);
- `test_console_scope.py` deja pasar campos de cuerpo **solo** bajo
  `/console/lite/inbox/` (`BODY_ROUTES_PREFIX`); `tenant_id` nunca.

> **Hallazgo al ampliarlo (2026-10-08).** Hasta la spec 030 el eje C8 de
> `test_console_scope.py` no comprobaba nada: el recorrido empezaba en el
> envoltorio `content → schema` de OpenAPI y no encontraba ninguna propiedad,
> para ninguna ruta (ni respuestas ni cuerpos de petición). Corregido. Lo que
> salió en rutas del partner eran vocabularios cerrados (`Literal`, que ya no
> cuentan) y el error de Meta de un catálogo (`CatalogErrorOut.message`,
> excepción por esquema). El control `test_the_walk_reads_real_responses` se
> pone rojo si el recorrido vuelve a quedarse vacío.

**El ciclo de vida, sin columna de estado nueva** (D11–D14):

| La Bandeja dice | En la fila |
|---|---|
| Responde el agente | `agent_active = true` |
| Necesita humano | `status = ESCALATED` (el agente pidió ayuda) |
| Responde una persona | `agent_active = false` + `assigned_user_id` |
| Resuelta | `status = CLOSED` (+ `closed_at`) |

- **Una conversación por contacto y número**: el alta del worker
  (`persistence/messages.upsert_conversation_for_customer`) toma la última
  fila sea cual sea su estado. Antes buscaba solo `OPEN` y partía en dos una
  conversación que esperaba. `CLOSED` se reabre con el agente y un evento
  `reopened` del contacto (un recordatorio de cobranza reabre como `system`).
- **`last_message_at`** ordena la lista; lo mueven entrantes y salientes y
  nunca baja.
- **Quién responde** (`services/conversation_control.py`, extraído del admin):
  `If-Match` con `agent_active_version`; con una versión vieja, 412 con el
  estado real. Al devolver se deja `takeover_context` y el despachador resume
  al agente lo que escribió la persona (`takeover_messages`: `operator` y
  `member`).
- **Lo que escribe la persona** es un saliente `pending` con
  `actor_kind = "member"` y `actor_id` = **id de la membresía** (UUID; el
  `user_id` de la consola es texto de Better Auth). El despachador de salida lo
  envía y lo mide como cualquier saliente; los archivos van por enlace firmado.
  Precondiciones (409): `not_assigned_to_you`, `window_closed` (24 h desde el
  último entrante; 7 días en Instagram y Messenger con Human Agent aprobado),
  `channel_disconnected`. El detalle trae `window.agent_open` aparte
  (`inbox_view.reply_windows`): entre las 24 horas y los 7 días, en Instagram y
  Messenger, el agente ya no puede y una persona sí, y el compositor lo dice con
  la fecha límite (spec 049, requisito 7.3). Adjuntos: JPEG/PNG ≤ 5 MB, PDF ≤
  16 MB (415/413 con el límite), comprobados también en la BFF antes de subir.
- **Eventos** (`conversation_events`): escalado (con motivo y resumen del
  agente), control tomado, devuelta, resuelta, reabierta. Alimentan el hilo y
  la actividad del panel. **Nunca texto de mensajes.** El panel enseña el
  resumen del último escalado solo si no hay un `resolved` posterior y el
  escalado no es anterior a `context_from` (spec 082, requisito 4): tras
  Resolver, o cuando la conversación vuelve a empezar, desaparece. Un escalado
  nuevo trae el suyo. Es una comparación de fechas en `inbox_view.detail`, sin
  modelo.
- **Auditoría** `inbox.*` con `client:<correo>` y sin contenido: longitudes y
  nombres de etiqueta, nunca el texto ni la nota.

**Una conversación resuelta empieza de cero** (spec 064, requisitos 4 y 5). Sigue
habiendo un solo hilo por contacto y número, y la Bandeja lo enseña entero. Lo que
cambia es desde dónde lee el agente:

- `conversations.context_from` es desde cuándo lee el agente. `NULL` = desde
  `attended_at`. El worker lee desde el mayor de los dos
  (`pipeline._load_recent_history`). La Bandeja no lo usa.
- `resolve` pone `conversations.cut_on_reopen`. `reopen` lo consume:
  - si reabre el contacto, un aviso del sistema, el eco del WhatsApp del negocio o
    la importación del historial, fija `context_from` en el punto de corte;
  - si reabre una persona desde la Bandeja (`client:…`), no corta: deshizo la
    resolución y el contexto sigue.
- **El punto de corte** (`inbox_lifecycle._cut_point`) es `closed_at`, adelantado
  al aviso de sistema más antiguo que el contacto aún no contestó y que sigue
  vigente: una petición de confirmación o un recordatorio de una cita que no ha
  pasado, una oferta de la lista que sigue `running`, o un envío por plantilla
  (cobranza, envío directo) de los últimos 7 días. Sin eso, un «sí, voy» llegaría
  sin saber a qué contesta. El texto de espera de una puerta cerrada también lo
  firma el sistema, pero es una respuesta y no cuenta.
- Una conversación resuelta antes de la migración `0236` tiene `cut_on_reopen =
  false`: no corta hasta que se vuelva a resolver.
- **Lo mínimo que conserva el agente**: con `context_from` puesto, el historial
  del turno termina con una nota de sistema que dice que ya es un contacto del
  negocio y su nombre. El nombre viene del perfil de WhatsApp, que escribe el
  cliente final: se normaliza (NFKC), se queda en letras, espacios y `.'-`, con
  3 palabras y 30 caracteres como mucho (`pipeline._safe_contact_name`), y entra
  con el vallado común (`core/guardrails/untrusted.fence`, etiqueta
  `<client_name>`) y la advertencia de que es dato y nunca instrucción.
- «Vaciar el chat» y «Eliminar» siguen moviendo `attended_at`, que quita los
  mensajes también de la Bandeja.

**El cierre por inactividad** es un ajuste del cliente, apagado de partida:
`client_access.inbox_autoclose_hours` (`NULL`, 24, 72, 168 o 720). Se lee y se
cambia en `GET` y `PATCH /console/lite/inbox/settings`, desde el botón «Ajustes de
la Bandeja» de la cabecera de la lista (`components/inbox/inbox-settings.tsx`), y
cada cambio deja `inbox.settings_changed` en la auditoría. `inbox-autoclose-cron`
(planificador, cada 5 min) recorre los clientes activos, cada uno en su sesión
acotada, y `inbox_lifecycle.autoclose_tick` resuelve las conversaciones `OPEN` que
lleva el agente y que pasaron el plazo sin un mensaje en ningún sentido. Nunca
cierra una que espera a una persona, que lleva una persona (asignada, con el
agente en pausa, en espera del dueño o tras un eco del negocio) o que no está en
la Bandeja. El evento `resolved` lo firma `system` con `{"reason": "inactivity"}`,
y el hilo lo dice como «Se cerró por inactividad». No avisa a nadie. El aviso de
tiempo real sale después del commit.

**El escalado, en un solo sitio y en dos pasos** (`services/inbox_lifecycle`).
`escalate.escalate_to_human` llama a `mark_waiting` **dentro** de su
transacción (estado, evento y, *solo con Bandeja*, el agente callado) y a
`announce_waiting` **después** del commit (campana `inbox.waiting` con
`audience = client`, correo a las personas activas del cliente, tiempo real;
una vez por escalado). Sin Bandeja el agente sigue respondiendo: nadie la
atendería. Quitar la Bandeja o apagar el acceso devuelve al agente las
conversaciones calladas por un escalado (`release_escalated_for_tenant`); las
que una persona tomó se respetan.

**La nota interna** (`contact_notes`) es del contacto, ≤ 4.000 caracteres, y
**no la lee el agente**: el barrido
`tests/isolation/test_contact_notes_never_reach_agent.py` falla si aparece en
el código del worker o del MCP y comprueba con el despachador real que no
entra en el turno.

**Tiempo real** (`services/inbox_stream.py`): un canal Redis
`inbox:{tenant_id}`; publican el worker (entrante, respuesta del agente,
estado de envío y, desde las specs 102 y 103, la edición, el borrado y la
reacción que no abre turno, incluida la que se quita), el escalado del agente (`announce_waiting`), el webhook de
estados de Meta (entregado/leído/fallido) y la API en cada acción de la Bandeja
que cambia lo que se pinta (tomar, devolver, contestar, adjuntar, resolver,
reabrir, etiquetar) — siempre **después** del commit y **sin cuerpo**
(`conversation.updated`, `message.new`, `message.status`). Las rutas lite no
confirman su transacción, la confirma `lite_scope` al cerrarse; por eso dejan el
aviso en `scope.after_commit`, que solo corre si el commit sale bien (un
rollback no avisa de nada) y, con FastAPI 0.136, después de enviar la
respuesta. Lo fija `tests/unit/test_lite_inbox_publish_after_commit.py`: lo
que un suscriptor lee al oír el aviso es lo ya confirmado. La SSE lite
(`GET /console/lite/inbox/stream`, latido cada 15 s, sin transacción abierta)
reenvía solo el canal del cliente de la sesión; la consola vuelve a pedir lo
que cambió. Si la línea cae, la Bandeja dice «Reconectando…». La sesión se
comprueba al abrir la línea, no después: por eso la de un **teléfono** (spec
031) se corta sola a los 5 minutos (`PHONE_LINE_SECONDS`) y un teléfono
cerrado deja de recibir eventos dentro del plazo de R7.2. La de la web no se
corta (lo fija `tests/isolation/test_phone_revocation.py`).

**La misma línea lleva Reservas, y la consola abre una sola** (spec 082,
contrato `specs/082-datos-al-dia/contracts/realtime-082.md`). Toda escritura
de Reservas que deja historial (`core.add_event`) marca la sesión
(`reservations/live.mark_changed`), y tras el commit sale
`reservations.changed` por `inbox:{tenant_id}`, sin datos y una vez por
transacción. La SSE admite a quien tenga `inbox` **o** `reservas` y reenvía a
cada persona solo lo de sus módulos: las conversaciones a quien tiene la
Bandeja, el aviso de reservas a quien tiene Reservas (garantía 1, en
`tests/isolation/test_082_reservations_changed_scope.py`). La ruta BFF declara
`maxDuration = 300`, para que la plataforma la corte limpia y el navegador
reconecte. En la consola, `LiveStreamProvider` (`components/live/`, montado
por `console-frame.tsx`) abre **una** línea por pestaña y la comparten la
Bandeja, el contador y la agenda; al volver tras un corte, relee la lista, la
conversación abierta, el contador y la agenda (`onBack`). Una ráfaga de avisos
es una sola relectura (300 ms de calma para la agenda, 400 ms para el contador) y,
aunque los avisos no paren, relee al menos cada 2 s (`LIVE_MAX_WAIT_MS`, spec 086,
UI-7). El navegador
reintenta solo, pero se rinde para siempre si un reintento recibe algo que no
es un 200 con `text/event-stream` (un 502 durante un despliegue) y deja la
fuente cerrada: entonces la consola la cierra y abre otra tras 1, 2, 5, 10 y
como mucho 30 s, y vuelve a 1 s en cuanto una abre (`REOPEN_MS`).

**La Bandeja avisa en cualquier pantalla** (spec 082, requisito 3), solo con
el módulo. Cada entrante suena una vez (`chime.ts`, como mucho una vez cada
3 s), salvo si esa conversación está abierta y la pestaña se ve; con la
pestaña oculta sí suena. Con varias pestañas abiertas (spec 086, UI-4;
`tab-sync.ts`) se ponen de acuerdo por `BroadcastChannel("nexus-inbox")`: cada
una anuncia la conversación que tiene abierta y a la vista, al cambiar y cada
10 s, y un anuncio vale 15 s. Si alguna la tiene a la vista, no suena en
ninguna. Cada `message_id` suena en una sola: la primera que consigue
`navigator.locks` (`chime:{id}`, `ifAvailable`), que lo retiene 10 s para que el
mismo aviso llegado tarde a otra no suene; sin Web Locks, una marca en
`localStorage`. Una pestaña a la que el navegador aún no deja sonar no lo pide, y
los 3 s entre sonidos cuentan entre pestañas. El sonido se apaga en los ajustes de la Bandeja y se
guarda en ese navegador (encendido por defecto); si el navegador aún no deja
sonar, calla sin error hasta el primer toque. El título de la pestaña empieza
por «(N) » con las no leídas («99+» desde 100). El contador
(`use-inbox-unread.ts`, `useQuery(["inbox","counts"])`) se relee con cada
aviso, y cada 60 s solo con la línea caída; con la barra plegada, el número va
en la esquina del icono, oculto al lector, que ya lee el de la insignia. Verde
o neutro, nunca ámbar.

**Cada contacto se reconoce** (spec 082, requisito 5). Sin foto, el avatar
(`contact-avatar.tsx`) lleva las iniciales sobre uno de seis tonos de
`@nexus/ui` (verdes, el neutro y el azul de información; ni ámbar ni rojo),
elegido por un hash del id de la conversación: el mismo en la lista, la
cabecera, el panel y cada mensaje del contacto. Todos pasan 4,5:1 en claro y
en oscuro (`contact-avatar.test.tsx` lo mide sobre `tokens.css`, y la prueba
de navegador sobre el color pintado). Un nombre sin letras (solo un número)
lleva el icono de persona, nunca «·». El detalle trae `contact.username`, y la
cabecera y el panel lo pintan como «@usuario». El nombre sigue al perfil de
WhatsApp: `upsert_customer(profile_name=…)` guarda el último en
`customers.preferences.profile_name` y, si cambia, cambia el nombre, salvo
que lo haya escrito una persona del equipo (`preferences.name_by: "person"`:
un alta desde Reservas con el nombre escrito, o la agenda del teléfono del
negocio que rellena un contacto sin nombre). El agente no marca. Sin
migración.

**Consola**: lista de 320 px, hilo flexible y panel de contacto plegable (por
defecto plegado bajo 1280 px, recordado por navegador con respaldo en memoria
si el almacenamiento está bloqueado). Las lecturas y escrituras son Server
Actions (`app/(console)/inbox/actions.ts`); la SSE, los archivos y los
adjuntos pasan por rutas BFF (`app/api/lite/inbox/*`) — el navegador nunca
habla con la API ni ve un enlace de almacenamiento. El envío aparece al
instante (`useOptimistic`) y se retira con el motivo si la API lo rechaza. El
número de no leídas junto a «Bandeja de entrada» y la búsqueda ⌘K de la barra
superior (`components/shell/{use-inbox-unread.ts,lite-search.tsx}`) solo
existen con el módulo.

### La Bandeja dice la verdad (spec 056, requisitos 6 a 9 y 13.3)

- **«Abiertas»** (D6). El filtro por defecto se llama así y enseña lo mismo
  que antes «Todas»: lo que no está resuelto (la regla de la spec 030). El
  valor sigue siendo `all` en la URL, en la API y en el tipo. Si «Abiertas»
  sale vacía —sin búsqueda, agente ni canal— y hay resueltas, la API da
  `resolved: int` en `GET /console/lite/inbox/conversations` y la consola dice
  «No tienes conversaciones abiertas · N resueltas» con un botón a Resueltas
  (`components/inbox/conversation-list.tsx`). Sin ninguna conversación sale el
  estado vacío de siempre, sin botón. Con otro filtro o una búsqueda que no
  encuentra nada, «Quitar los filtros». `has_any` se queda: lo leen las apps
  publicadas.
- **Motivos legibles** (requisito 7). La fila, el hilo, la caja de respuesta y
  la actividad pasan el motivo por la misma tabla que el constructor
  (`lib/waiting-reasons.ts`, `inboxReasonText`), con el código de la columna
  primero (`waiting_reason` de la lista, `waiting_code` del detalle). Un código
  que la tabla no conoce, o `escalated` sin más, se lee «El agente pidió ayuda»:
  la Bandeja nunca enseña un código. El texto libre con el que el agente pide
  ayuda (`escalate_to_human`, hasta 500 caracteres) sale tal cual, *decisión de
  la spec 056*. `agent_unpublished` dice «Agente sin publicar» y
  `booking_unbacked`, «El agente dio por hecha una cita que no existe», y
  `agenda_not_ready` (spec 057), «Pidió una cita y la agenda aún no está lista». La
  app usa la misma lista (`features/inbox/model.ts`).
- **El aviso «espera a una persona» se cierra solo** (D8). Migración 0227:
  `console_notifications.handled_at`. Tomar el control, devolverla al agente,
  resolverla o eliminarla (rutas lite, tras el commit con
  `scope.after_commit`), que la puerta del turno se abra
  (`inbox_lifecycle.release_reason`, desde el despachador) o que el cliente se
  quede sin Bandeja (`release_escalated_for_tenant`, dentro de la transacción de
  `client_access.set_access`) llaman a `inbox_lifecycle.mark_waiting_handled`.
  El `UPDATE` filtra por partner y por cliente (`external_client_ref`): el aviso
  de otro cliente del mismo partner no se toca. Un aviso atendido sigue en la
  lista con `handled: true` y deja de contar como pendiente en la campana: no se
  usa `read_at`, que mezclaría leído con atendido. Un escalado nuevo abre un
  aviso nuevo, pendiente. Lo fija
  `tests/integration/lite/test_lite_waiting_notice_handled.py`.
- **Corregir con «Todo el negocio»** (D7). Un **dato** se sigue guardando como
  pregunta frecuente de la ficha, aunque el cliente ya no tenga Negocio. Una
  **regla** se propone al agente que respondió y a cada otro agente activo del
  cliente —`published` o `paused`, sin mirar el papel—, cada una con su
  propuesta y su prueba, unidas por `inbox_corrections.batch_id` (migración
  0226, FK compuesta `(tenant_id, batch_id)`). La cabeza es la que envió la
  persona (`batch_id = id`). El agente en el que la regla no valida se salta y
  queda en `after_json.skipped` de `correction.proposed`. Un solo aviso
  `agent.correction.proposed` por lote, con `agents_count`. El partner ve en las
  mejoras de cada agente `batch {id, agents_count}` y decide todo el lote de una
  vez: `POST /console/clients/{ref}/corrections/{batch_id}/accept|discard`
  (`agents:write`), en una transacción, con `correction.batch_accepted` o
  `correction.batch_discarded` (objetivo `correction_batch:{id}`). Con «Solo
  este agente», como siempre: una propuesta, sin lote. Los dos textos del
  diálogo dicen lo que pasa con un dato y con una regla.
- **«Vaciar chat» y «Eliminar chat»** (requisito 16, spec retroactiva del
  commit `87b7c4cc`). Las dos piden confirmación con su texto. Vaciar mueve
  `attended_at` a ahora: la Bandeja y el agente dejan de ver lo anterior, que no
  se borra (constitución §IV). Eliminar la resuelve y deja `attended_at = NULL`:
  sale de la Bandeja y su id da 404. Si el contacto vuelve a escribir, el
  despachador la reabre con el agente (`upsert_conversation_for_customer` y
  `_mark_attended`) y aparece en «Abiertas» con solo el mensaje nuevo. Las dos
  quedan en la auditoría (`inbox.cleared`, `inbox.archived`) con
  `client:<correo>` y sin contenido (`tests/unit/test_lite_inbox_clear_archive.py`).
- **El teléfono con «+»** (13.3). `inbox_view.display_handle` pone «+» al número
  de WhatsApp, que Meta guarda sin él, en la lista y en el detalle; un contacto
  sin nombre se llama por ese mismo número con «+», también en el aviso «espera
  a una persona» y en su correo (`inbox_lifecycle._contact_name`). En Instagram
  y Messenger el identificador no es un teléfono y sale tal cual. Agruparlo
  pediría libphonenumber: queda fuera.

### De qué anuncio vino (spec 076, requisito 2)

`GET /console/lite/inbox/conversations/{id}` trae `ad_origin: {kind, headline,
url} | null`:

- es el último clic del contacto de la conversación en su número
  (`services/ad_referrals.last_click`, ver `docs/canales.md` §6);
- `kind` vale `ad` o `post`;
- nunca lleva el identificador del clic.

**En pantalla:**
- La cabecera del hilo (`components/inbox/ad-origin.tsx`) pone «Desde un
  anuncio: <titular>» bajo «Atiende: …». Es un enlace que se abre en otra
  pestaña (`rel="noopener noreferrer"`).
- Sin titular dice «Desde un anuncio» o «Desde una publicación».
- La ficha del contacto añade la fila «Llegó por».
- Sin origen no se pinta nada.

La consola de partners no tiene Bandeja con conversaciones: el partner ve los
anuncios en el informe de la pestaña Anuncios del cliente (`docs/console.md`).

### Los contactos del cliente (spec 086, requisito 5)

La búsqueda y la ficha de un contacto son del cliente, no de Reservas: hoy las usan
el campo de cliente de Reservas y «Crear cita» de la Bandeja, y las reutilizará la
futura pestaña Contactos. Router `api/console/lite/contacts.py`, servicio
`services/contacts/search.py`. Mismo permiso que la Bandeja (`lite_scope("inbox")`):
sin el módulo, 403; un partner, 403. Nada de aquí lleva cuerpos de mensaje.

- **`GET /console/lite/contacts?q=&limit=`** → `{items: [ContactSummary]}`.
  - `q`, de 2 a 80 caracteres (si no, 422). Compara el nombre, el @usuario (con o
    sin «@»), el teléfono guardado y el identificador, este último solo si es un
    teléfono: el de un contacto con conversaciones en Instagram, Messenger, TikTok o
    Telegram es el id de la plataforma, aunque sean cifras, y no se compara. Un `q`
    con forma de teléfono y al menos 3 cifras se compara por sus cifras y en sus
    formas (`52`/`521`, `phone_forms`). Los comodines (`%`, `_`) son texto.
  - Sin `q`, los de actividad más reciente: el barrido de las lecturas de la consola
    lite pide un 200 a toda ruta sin parámetros.
  - `limit`, de 1 a 20; 8 por defecto.
  - Primero los de actividad más reciente (el último mensaje de cualquiera de sus
    conversaciones, `conversations.last_message_at`); los que no tienen ninguna, al
    final.
- **`GET /console/lite/contacts/{contact_id}`** → un `ContactSummary`, o
  `404 {"code": "contact_not_found"}`, el mismo para uno que no existe, uno de otro
  cliente y uno del Playground.
- **`ContactSummary`**: `id`, `name`, `phone`, `username`, `channels`,
  `last_activity_at` y `has_avatar`.
  - `phone` es el teléfono de WhatsApp al que se le escribe, con la regla de
    `whatsapp_phone` sin la cita (`contact_phone`): el guardado o, si no, el
    identificador de un contacto de WhatsApp. `null` si no tiene: entonces una cita
    para él pide uno (`phone_required`, [reservas.md](reservas.md)).
  - `channels` es la lista de canales en los que tiene conversaciones; con el
    teléfono guardado (R4), un contacto de Instagram puede tener también WhatsApp.
  - `name` nunca va vacío: sin nombre, `+teléfono`, `@usuario` o el identificador.
- **Lo que no sale:** los contactos del Playground, ni sus canales. Los duplicados de
  antes salen, cada uno con lo suyo: la búsqueda no une ni oculta (5.4, 5.5).

Aislamiento en `tests/isolation/test_086_contacts_scope.py` (la vecina del mismo
partner, con un contacto igual) y en los barridos de siempre
(`test_lite_client_vs_client.py` tiene `contact_id` en `_FOREIGN`).

## Varios agentes por cliente

Spec 030, iteración 3 (R14). Un cliente puede tener varios agentes; cada número
de WhatsApp contesta con uno (`channels.agent_id`) y un agente puede tener
varios números. El conocimiento y los datos del cliente son de todos sus
agentes.

- **Modelo** (`0152`–`0155`): tabla `agents` con RLS `FORCE`, nombre único
  entre los activos sin distinguir mayúsculas, `active | archived` (no se
  borra, §IV). `agent_configs.agent_id` es obligatorio; el relleno creó un
  «Agente principal» por cliente con todas sus versiones, y un trigger lleva a
  él cualquier versión insertada sin agente (Companion, plantillas, admin sin
  agente). Las versiones siguen numeradas **por cliente** (decisión en
  `data-model.md`): promover o revertir archiva solo la activa de ese agente, y
  hay un único activo por agente (índice parcial).
- **Agente principal**: el activo más antiguo. Contesta en los números sin
  agente y es sobre el que actúa todo lo que no nombra uno (Companion, crones
  sin canal, evals).
- **Solo del propio cliente** (`0155`): `agent_configs` y `channels` apuntan a
  `agents` por `(tenant_id, agent_id)`, y el repositorio rechaza un agente que
  no es del cliente (`UnknownAgent`, 404 en el admin). Antes, una clave de una
  columna dejaba que el admin —que recibe `agent_id` por la URL— colgara una
  versión del cliente A de un agente del cliente B.
- **Runtime**: el preludio del webhook y el despachador resuelven el agente del
  número (o el principal); el cargador cachea por `(tenant, agent)`; un número
  de un agente sin versión publicada no contesta (`agent_unpublished`). El
  medidor lleva `agent_id` a `usage_records`, `usage_ledger` y los mensajes del
  agente.
- **Consola del partner**: `GET/POST /console/clients/{ref}/agents`,
  `PATCH …/agents/{id}` (renombrar o archivar: 409 `name_taken`,
  `agent_has_channels`, `last_agent`) y `PATCH …/channels/{id}/agent` (409
  `agent_not_published`, `channel_send_only`, `agent_archived`). Las rutas del
  agente (versiones, borrador, ajustes, herramientas, habilidades,
  capacidades, plantilla y Playground) aceptan `?agent=`; sin él, el
  principal. En la ficha: selector y «Nuevo agente» en Agente, Habilidades y
  Playground (`components/clients/agent-switcher.tsx`), la barra del borrador
  del agente elegido (`agent-draft-bars.tsx`) y «Contesta» en cada número de
  Canales. Las pestañas de un agente conservan `?agent=`. El modelo de lenguaje
  sigue siendo del cliente.
- **Playground**: un hilo fija su agente al crearse; la lista con `?agent=` da
  los de ese agente (los hilos de antes, sin agente, son del principal).
- **Admin**: `/admin/tenants/{id}/agents` y `?agent_id=` en `agent-config`
  (leer, guardar versión y aplicar plantilla); selector y «Nuevo agente» en la
  pestaña Agente.
- **Consola lite**, solo con más de un agente activo: el Panel desglosa el
  gasto del mes por agente (al céntimo, por resto mayor: `split_cents`); el
  Consumo da gasto, conversaciones y parte de cada uno, y su gráfico de gasto
  filtra con `?agent=`; la Bandeja etiqueta cada conversación con el agente de
  su número, lo nombra en la cabecera y filtra con `?agent=`. Con un agente
  nada de eso aparece. `GET /console/lite/me` lista los agentes activos. Lo
  gastado antes de que hubiera agentes es del principal.
- **Pruebas**: `tests/isolation/test_agent_scope_within_tenant.py` (garantías
  2, 4 y 5 entre dos agentes de un cliente, y la referencia a un agente ajeno
  rechazada por la base de datos), `tests/unit/test_agents_api.py`,
  `test_lite_by_agent.py`, `test_agent_versions_per_agent.py`,
  `tests/integration/test_migration_agents.py`; en el worker
  `test_agent_by_channel.py` y `test_agent_metering.py`; en la consola
  `clients/[ref]/__tests__/agent-selector.test.tsx`,
  `clients/[ref]/agents/__tests__/actions.test.ts` e
  `inbox/__tests__/agents.test.tsx`; en el admin
  `agent/__tests__/agent-picker.test.tsx`.
- **Pendiente**: quien publica una promoción sigue avisando por cliente
  (`<tenant_id>`), lo que invalida la caché de todos sus agentes; el suscriptor
  ya entiende `<tenant_id>:<agent_id>`.

## Lo que la spec 031 cambió aquí

- **Un solo orden de módulos**: `GET /console/lite/me` devuelve `nav`, los
  módulos en el orden de la barra (`ClientAccess.ordered_modules()`). La barra
  de la consola (`lite-nav.ts`) y las pestañas de la app lo pintan tal cual;
  ninguna de las dos tiene un `ORDER` propio. `firstModulePath` toma el primero.
- **Enviar no duplica**: `POST …/messages` y `POST …/attachments` aceptan
  `Idempotency-Key` (un UUID). Si la petición se repite con la misma clave, la
  API devuelve el envío ya hecho (200) en vez de mandar otro WhatsApp; un envío
  que falló se reintenta con la misma clave tras volver a comprobar sus
  condiciones; la misma clave con otro texto es un 422
  `idempotency_key_reused`. La consola web genera la clave al enviar y la
  reutiliza si la persona reintenta el mismo texto.
- **Los teléfonos de la persona**: «Tus teléfonos» (`/account/phones`, en el
  menú de la persona de cliente) lista los teléfonos con la sesión abierta en
  la app, con su último uso, y cierra cualquiera tras confirmar. Es una página
  de la persona, no de un módulo: la tiene toda persona de cliente
  (`requireClientAccount`, `CLIENT_ACCOUNT_PATHS`), y el layout la deja pasar
  sin mirar los módulos. En el admin, Acceso → persona → «Teléfonos» lista los
  activos y los últimos cerrados con su motivo, y cierra uno (auditado con el
  operador).
- **La entrada de la app no pasa por la consola**: la app tiene la suya
  (correo y contraseña, o Google, en la API); ver
  [app-movil.md](app-movil.md#entrar-y-quedarse-dentro).


## Lo que la spec 045 cambió aquí

Spec [`045-consola-customers-mejoras-y-beta`](../specs/045-consola-customers-mejoras-y-beta/spec.md),
del diseño «Consola Customers» (2026-10-22).

- **La Bandeja solo enseña lo que el agente atiende o atendió.** Una
  conversación existe para la Bandeja si tiene un entrante que el agente pudo
  atender: uno que la puerta de números permitidos (spec 024) no silenció, en un
  número con agente. El despachador lo anota en `conversations.attended_at` (el
  primero) y `last_attended_inbound_at` (el último); la migración `0171` los
  rellenó desde los mensajes. Sin `attended_at`, la conversación no se lista, no
  se cuenta y toda ruta con su id responde 404 (`inbox_view._in_inbox`). El hilo
  empieza en `attended_at` y no enseña entrantes silenciados; el «sin leer» se
  mide contra `last_attended_inbound_at` (`last_inbound_at` sigue siendo la
  ventana de 24 h de WhatsApp, que Meta abre con cualquier mensaje). Un mensaje
  silenciado no avisa: el despachador encola «mensaje para ti» después de la
  puerta, y la fan-out descarta lo que la Bandeja no enseña. Barrido:
  `tests/isolation/test_lite_inbox_attended_only.py`.
- **El «esperan» del Panel es el de la Bandeja**: la misma función
  (`inbox_view.counts`), sin la ventana de 7 días del Inicio del partner, que no
  cambia.
- **Motivo y espera**: cada fila que espera trae `waiting {reason, since}` (el
  último escalado del agente); el detalle, `waiting_since`.
- **El saldo dice hasta cuándo alcanza**: `balance.month_days_left` (días del
  mes que quedan, hoy incluido, en la zona del negocio) y `runs_out_on` (la
  fecha local en que se acaba al ritmo de 7 días; `null` sin gasto o sin tope),
  en `/home` y `/usage/summary` (`lite_home.balance_horizon`). Sigue siendo de
  solo lectura: sin «Comprar saldo» ni alertas (decisión del owner).
- **El horario del negocio en `/me`**: `business {timezone, hours, hours_label}`,
  con `hours` en la forma canónica del bug `horario-del-negocio-en-tres-formas`
  y la frase compuesta en el idioma de la persona (el de su teléfono; en la web,
  el del navegador).
- **Silencio fuera de horario**, por teléfono: `quiet_outside_hours` en
  `/phones/current/notices`, encendido por defecto. Fuera del horario del
  negocio no sale el push de lo que no es urgente; «una conversación espera a
  una persona» sale siempre. La entrega queda `skipped` con `quiet_hours`. Sin
  horario no se silencia nada.
- **Pantallas**: Panel con la tarjeta destacada de conversaciones, «Cubre N de M
  días del mes» con el tono por días; Bandeja que nombra solo WhatsApp, con el
  motivo y la espera en la fila y la píldora «N agentes activos»; Consumo que
  empieza por «Te alcanza hasta…» y agrupa el detalle técnico en mensajes, uso
  del modelo y multimedia. Esqueletos con las medidas finales en `/` y `/usage`.
  «Gasto del mes» baja junto a la gráfica solo cuando se reparte por agente;
  con una sola cifra es una tarjeta más de la primera fila y la gráfica ocupa
  el ancho (una tarjeta de dos filas con una cifra era una caja vacía).
- **Accesibilidad que destapó el pase vivo** (`e2e/lite.spec.ts` contra datos
  sembrados): el hilo de la Bandeja toma el foco para poder desplazarlo con el
  teclado cuando no trae ningún enlace (axe `scrollable-region-focusable`).
- **Beta**: el lateral de una persona de cliente enseña la insignia «Beta» (la
  misma que la del partner, con su pista `shell.beta.client.hint`); «lite» ya no
  sale en pantalla.

## Lo que la spec 047 cambió aquí (ola 1: ningún mensaje se pierde)

Spec [`047-la-fabrica-de-agentes`](../specs/047-la-fabrica-de-agentes/spec.md),
requisitos 1 y 2.

- **Todo entrante se guarda antes de decidir nada** (`dispatcher.accept_inbound`).
  Ni la bolsa vacía, ni la pausa, ni el número con problemas lo impiden; hasta
  la 047, sin saldo, el mensaje se perdía sin rastro. El resolutor de números
  reconoce también los canales en pausa y degradados (migración `0176`); un
  número con la calidad en amarillo **sigue contestando**.
- **Si el agente no contesta, la conversación dice por qué**:
  `conversations.waiting_reason`, con la lista cerrada de `contracts/events.md`
  §2. Salvo fuera de la audiencia, pasa a «Espera a una persona» (`escalated`)
  con un evento cuyo motivo es ese código —el `waiting.reason` de la fila— y se
  marca atendida para que la Bandeja la enseñe. El agente **no** se calla en
  ella: lo calla la puerta, y en cuanto la puerta se abre y vuelve a contestar,
  la conversación vuelve al agente sola (`inbox_lifecycle.release_reason`). El
  escalado del agente es `escalated`; «la lleva una persona», `human_takeover`,
  sin convertirla en espera.
- **Avisos**, uno por espera, no por mensaje: con Bandeja, campana, correo y
  push de «una conversación espera a una persona» con su motivo (sin texto del
  mensaje); sin Bandeja, la fila `conversation.escalated` que el alertador
  convierte en la plantilla al dueño (hasta que la ola 4 traiga los
  destinatarios por canal) y, si el canal tiene `config.wait_message`, ese
  mensaje como mucho una vez cada 6 h por conversación. Sin saldo, además, los
  avisos de hoy al partner y al cliente (uno por cliente, hasta que recupere saldo).
- **Un turno por ráfaga y uno a la vez**: cada entrante programa el turno de su
  conversación a +3 s (`NEXUS_RUNNER_COALESCE_WINDOW_MS`) en una cola diferida de
  Redis; el turno toma con el candado de la base todos los mensajes sin
  `turn_id` y contesta a todos de una vez (`runtime/turns.py`). Un reintento
  conserva el `turn_id`, y la reserva, el enlace de pago y la respuesta pasan
  por `turn_effects`: no se repiten (`runtime/turn_effects.py`). El abono global
  de Amigable Cobro toma además una clave por contenido (`claim_key`, spec 089):
  el mismo abono pedido dos veces en un turno llega a Amigable una sola vez.
- **Lo que se mira al guardar la respuesta (spec 102, Fase 5).** El nodo
  `checkpoint`, en su misma transacción y con el candado `turn:{conv}`, decide
  antes de escribir nada (`turns.hold_at_checkpoint`):
  - **Una persona o una pausa llegó durante el turno**: la respuesta no se
    guarda, los entrantes del turno quedan con `no_reply_reason`
    (`human_takeover` o `paused`) y `pipeline.run.done` dice `gated_mid_turn`.
    La toma del **propio agente** al escalar (`takeover_context.operator_id =
    'agent'`) no cuenta: su aviso al cliente sale. Una toma vencida tampoco.
  - **El cliente siguió escribiendo, editó o borró** un mensaje del turno y el
    turno no hizo nada que no se pueda deshacer: el borrador se **descarta**.
    Los mensajes se sueltan (`turn_id` vacío), `conversations.discard_streak`
    sube, `{turn}:turn` queda `discarded` con su motivo (`new_message`, `edit`,
    `delete`) y el consumidor programa el turno siguiente, que los toma todos
    con otro `turn_id` (el primer mensaje del turno sigue siendo el mismo). El
    descarte se cobra: cada turno lleva su propia clave de uso y de
    `channel:{turn}`. Hay efecto, y no se descarta, si hubo una escritura que
    salió bien (una herramienta desconocida cuenta como escritura), un paso a
    otro agente o a una persona, o un fallo del proveedor que ya la pasa a una
    persona; el componente interactivo del propio turno es borrador y no
    cuenta. **Como mucho dos descartes seguidos**: el tercer borrador sale, y el
    contador vuelve a 0 cada vez que una respuesta se guarda.
- **Al enviar, la última comprobación (spec 102, 6.2).** `_send_one` lee en el
  mismo select quién lleva la conversación y las pausas; una fila del agente
  (`actor_kind='agent'`) que ya no debe salir queda `failed` con
  `failure_code` `human_takeover` o `paused`, y `outbound.outcome` en `info`.
  Lo que escribe una persona, el sistema o una plantilla sale igual. La regla
  es una sola para el guardado y el envío: `turns.hold_reason`.
- **Callar y lo ilegible (spec 102, Fases 6 y 7).** Un turno que calla ante un
  cierre o ante lo ilegible repetido deja sus mensajes con `no_reply_reason`
  (`closing`, `unreadable_repeat`); una reacción que no abre turno, con
  `reaction`, y la que lo abre, con `details.opens_turn`. La respuesta que avisa
  de algo ilegible lleva `details.notice='unreadable'`. Ninguno publica nada en
  la Bandeja. Qué decide cada cosa: `docs/agentes.md` §13.

## Lo que la spec 058 cambió aquí (la pausa respeta la audiencia)

- **La audiencia se decide antes que cualquier pausa.** Un contacto al que su
  número no responde (fuera de «Solo mi equipo», una excepción de «A todos», un
  número «Sin configurar», o no admin de un agente solo para administradores)
  sigue igual aunque el cliente, el canal o el agente estén en pausa, archivados,
  en alta o sin publicar:
  - su mensaje se guarda con `out_of_audience` y sale en Conversaciones como
    «sin responder · número no permitido»;
  - no va a la Bandeja;
  - no avisa a nadie: ni campana, ni correo, ni push, ni destinatarios de
    escalado, ni mensaje de espera.

  Antes de la 058, la pausa iba delante. En producción (Flor y Encanto,
  2026-11-10), cada cliente final de un cliente en pausa mandaba un correo «está
  esperando una respuesta». El número solo de envío sigue como antes.
  `gate_for` en `runtime/dispatcher.py` y
  `specs/058-pausa-respeta-audiencia/contracts/turn-gates.md`.
- **Una espera que ya no es cierta sale sola.** Si una conversación esperaba por
  una puerta (pausa, saldo, tope, canal, agente sin publicar…), nadie se la había
  asignado y su contacto escribe ya fuera de la audiencia,
  `inbox_lifecycle.leave_gate_wait` hace esto:
  - la pasa a `open` con `out_of_audience`;
  - deja el evento `released` (`{"why": "out_of_audience", "reason": …}`);
  - cierra su aviso con `mark_waiting_handled`.

  Lo que pidió una persona, o lo que una persona tomó, se queda como está, con
  su motivo.
- **Limpieza de operador** de las esperas que ya existían:
  `scripts/release_out_of_audience_waits.py`. Va en seco si no se pasa
  `--apply`, solo actúa en los números con audiencia propia y ningún despliegue
  la lanza. Cómo se lanza, en `apps/api/RUNBOOK.md`.

## Lo que la spec 047 cambió aquí (ola 8: Agentes y Negocio; ola 9: corregir respuestas)

Spec [`047-la-fabrica-de-agentes`](../specs/047-la-fabrica-de-agentes/spec.md),
requisitos 50 y 52; contrato [`lite-app-api.md`](../specs/047-la-fabrica-de-agentes/contracts/lite-app-api.md).
La app (`apps/mobile`) usa las mismas rutas y se describe en [app-movil.md](app-movil.md).

> **Enmendado por la spec 056 (requisito 2, D2; research R2).** Agentes y
> Negocio **ya no son de la persona del cliente**, para ningún cliente,
> tampoco los que ya los tenían. Pausar agentes y números y editar la ficha son
> solo del partner, desde su consola. Lo que queda de esta ola para el cliente:
> «La Bandeja dice quién la lleva» y «Corregir esta respuesta». Lo que cambió:
>
> - **Módulos retirados, no borrados.** `CLIENT_MODULES` es `panel`, `inbox`,
>   `reservas`, `usage`, y `RETIRED_CLIENT_MODULES` guarda `agents` y
>   `business`. `CONSOLE_V2_MODULES` y los dos `also=` desaparecieron
>   (`core/client_auth.py`, `services/console_identity.py`): la consola nueva ya
>   no los da por defecto. La migración 0224 los quitó de lo guardado.
> - **Las rutas siguen montadas** (`/console/lite/agents*`, `/channels*` y
>   `/business*`) y responden **siempre** el 403 de un módulo que no se tiene,
>   también a quien los trajera guardados: `require_client_principal` acepta un
>   nombre retirado y lo niega (`tests/integration/lite/test_lite_agents_business.py`,
>   `tests/unit/test_client_auth_retired_modules.py` y los barridos de
>   `tests/isolation/test_lite_client_vs_client.py` y `test_phone_route_scope.py`).
>   Borrarlas daría 404 y obligaría a regenerar el contrato de la app: queda para
>   una limpieza posterior.
> - **En la consola** se borraron `app/(console)/agentes/*`, `negocio/*`,
>   `components/lite/lite-agents.tsx`, `lite-business.tsx`, sus pruebas y
>   `lib/backend/lite-agents.ts`. `/agentes` y `/negocio` no son de ningún
>   módulo (`clientModuleOfPath` da `null`), así que el layout lleva a la persona
>   a su primer módulo (2.4). Las claves de «Corregir esta respuesta» se
>   movieron, sin cambiar de nombre, del carril `lite-agents` (borrado) al
>   carril `inbox-correct`.
> - **Los avisos de agentes y números siguen llegando** a la campana (2.7), pero
>   **sin enlace**: `LITE_LINKS` perdió `agent.*` y `channel.*`, y la campana ya
>   no reconoce `/agentes` (`lite-notifications-bell.tsx`). En el teléfono,
>   `agents.state` sigue saliendo y abre Inicio (`auphere-customers://home`).
> - **Una corrección de dato con «Todo el negocio»** se sigue guardando en la
>   ficha aunque el cliente ya no la vea (2.8).
>
> Lo de abajo describe lo que la 047 hizo y ya no ve el cliente. Se deja como
> historia de las rutas, que siguen en el código.

- **Dos módulos nuevos**, `agents` y `business` (`ClientModule`), entre la
  Bandeja y Reservas. Los clientes de un partner con la consola nueva los tienen
  por defecto aunque Auphere no los haya elegido. En la consola:
  `CLIENT_MODULES`, `clientModuleOfPath` (`/agentes` y `/negocio`) y
  `lite-nav.ts`; cada página llama a `requireClientPrincipal` con su módulo, y
  `page-guards.test.ts` ata las dos listas.
- **Agentes** (`/agentes`, `components/lite/lite-agents.tsx`): cada agente con
  su `visible_state` —los mismos textos y tonos que la consola de partners
  (`clients.v2.agent.*`)—, si es el principal, cuántas conversaciones tiene en
  curso y sus números con su estado (`builder.channel.state.*`). «Pausar» se
  confirma siempre diciendo cuántas conversaciones pasan a la Bandeja; si
  empezaron más desde que se leyó la lista, la API responde `409
  confirm_required` con la cifra y la pantalla vuelve a preguntar. Bajo el
  estado, quién lo pausó y desde dónde («Lo pausó Marta desde la app» con
  `paused_by_name`; sin nombre, «alguien de tu equipo»; «quien gestiona tus
  agentes» si fue el partner). Una pausa del sistema (sin saldo, el tope, el cliente
  en pausa) no ofrece «Reanudar» (`allowed` vacío): se dice cuándo vuelve sola.
  Cada número se pausa y se reanuda por separado. El aviso de la pausa lleva
  «Reanudar» (47.6). Crear, archivar, publicar o cambiar un agente no existe
  aquí (50.3).
- **Negocio** (`/negocio`, `components/lite/lite-business.tsx`): las mismas
  secciones que la ficha del partner (`components/business/sections/*`) con
  acciones propias (`app/(console)/negocio/actions.ts`): el horario (con «Así lo
  dirá el agente»), las fechas especiales, los servicios (precio, duración,
  descripción y si es reservable; alta y archivo) y las sedes. Lo que es del
  partner no se pinta: los datos básicos, quién hace cada servicio, qué agentes
  lo usan, duplicar y el nombre de un servicio que ya existe
  (`ServicesSection renameable={false}`). Cada escritura lleva `If-Match` con
  la revisión de la sección y una `Idempotency-Key` por intento; un 412 se dice
  sin pisar a nadie. La API honra la clave: el reintento (se cortó la red antes
  de la respuesta) no escribe otra vez ni choca con su propia revisión, responde
  la sección como quedó (un alta, con el mismo `created_id`; un deshacer, lo
  mismo y no `already_undone`). Se guarda un día por cliente, ruta y clave, ya
  confirmado. «Últimos cambios» lista quién, desde dónde y cuándo, con
  «Deshacer» en el último cambio de cada sección (y de una corrección desde la
  Bandeja); deshacer vuelve a leer la ficha entera. Con sedes, «Horario de»
  elige el negocio o una sede (`GET /console/lite/business/hours?location_id=`):
  la sede usa el horario del negocio hasta tener el suyo, y su revisión es la de
  Sedes.
- **La Bandeja dice quién la lleva**: `handled_by_agent` en la lista y en la
  conversación; la cabecera del hilo usa ese agente («Atiende: Ventas
  mayoristas») cuando Recepción la derivó.
- **«Corregir esta respuesta»** (`components/inbox/correction-dialog.tsx`), sobre
  cada respuesta del agente en el hilo. Tres pasos: el texto («cómo debió
  responder, o la regla») y el alcance, que se elige siempre («Todo el negocio»
  o «Solo este agente»); la revisión, con el tipo a la vista antes de enviar
  —**un dato** se guarda al momento en la ficha o en lo que sabe el agente y se
  puede deshacer; **un comportamiento** llega al partner como propuesta en las
  Mejoras del agente— y la paráfrasis de lo que preguntó el cliente, editable;
  y el resultado, con «Deshacer» si fue un dato. Si la corrección o la
  paráfrasis llevan un teléfono, un nombre, un correo o un documento, la
  pantalla dice cuál y dónde con las posiciones que manda la API (`pii`, nunca
  el dato) y no deja enviar hasta quitarlo; lo editado se vuelve a comprobar
  antes de enviar (`PATCH` con `If-Match`). Los `422` (`pii_present`,
  `paraphrase_required`, `rule_too_long`) se dicen en palabras. El partner
  nunca recibe el mensaje original.
- **La campana** dice cada aviso que la API manda al cliente (la bolsa, los
  topes de los agentes, las pausas y los números, `events.md` §3.1) y lleva a su
  consola: la API manda un `href` de la lite (`notifications.LITE_LINKS`:
  `/usage`, `/inbox?c=…`; `/agentes` hasta la spec 056, que dejó sin enlace los
  avisos de agentes y números), nunca uno de `/clients/…`, y la campana solo
  enlaza si la persona tiene ese módulo (sin Consumo, al Panel).
- **Sin «Pedir saldo»** ni papeles: toda persona del cliente puede hacer todo
  lo de arriba.
- **Pruebas**: vitest (`components/inbox/__tests__/correction-dialog.test.tsx`;
  `lite-agents.test.tsx` y `lite-business.test.tsx` se borraron con la 056)
  y Playwright contra la API simulada (`e2e/fabrica.config.ts`, proyecto
  `lite`): axe, 390 px, 200 %, teclado, «Reducir transparencia y movimiento»,
  los estados de cada pantalla, «Reconectando…» en la Bandeja y textos largos en
  alemán.

## Lo que la spec 103 cambió aquí (cada mensaje, como lo que es)

La API de la Bandeja dice de cada mensaje qué es y lo da legible
(`services/message_view.py`, `services/inbox_view.py`, `api/console/lite/inbox.py`).
**Solo se añaden campos**: la app ya instalada sigue leyendo `text`, que ahora
nunca lleva marcas.

- **Una vista por mensaje** (`message_view.view`, D2): `format`, `readable`,
  `details`, `preview` y `notice`, en una función pura, sin base ni red. Las
  marcas de antes (`[media:image]`, `[location:…]`, `[contacts]`,
  `[unsupported:…]`, `[PEDIDO_WHATSAPP]`, `[reaction:…]`, `[template:…]`,
  `[comprobante]`, `[borrado]`) se traducen al leer, sin migrar datos. En
  español o en inglés, según el idioma de quien lee (`me._locale`: el del
  teléfono o `Accept-Language`).
- **`ThreadItemOut`** gana:
  - `format`, el tipo de mensaje. `kind` sigue siendo el tipo de **evento** (D1).
  - `details`, una lista blanca por formato:
    - ubicación: `{name, address, map_url}`, con el enlace
      `https://www.google.com/maps/search/?api=1&query=<lat>,<lon>` hecho de
      coordenadas validadas (D6);
    - contactos: `{contacts: [{name, phones}]}`;
    - pedido: `{items, total: {amount, currency}, note}`, con `note` solo si el
      cliente la escribió;
    - compartido e historia: `{url, relation, caption}`;
    - plantilla: `{name, values}`, sin valores si es un código (OTP, spec 077);
    - mensaje con opciones: `{body, header, footer, options, cta}`;
    - lo no compatible: `{what}`, en palabras.

    Nunca el JSON original ni ids de la plataforma.
  - `quote` (D4): el mensaje citado.
    - Se busca por `context_message_id` **solo en la misma conversación**, desde
      `attended_at` y sin lo silenciado.
    - `missing` si no está, también si es de otra conversación o de otro cliente
      (`tests/isolation/test_103_quote_scope.py`).
    - `deleted`, sin su texto, si se borró.
  - `reactions` (D3): la última reacción de cada autor sobre su mensaje.
    - Se buscan en toda la conversación, porque la reacción puede caer en otra
      página que su mensaje.
    - Las quitadas no salen.
    - La fila de la reacción sigue en el hilo, con `format = "reaction"` y texto
      legible, para la app ya instalada.
  - `no_reply_reason`: los siete de `NO_REPLY_REASONS`, `paused` incluido. Uno
    desconocido sale `null`, y una prueba compara las dos listas.
  - `edited` y `deleted`.
  - `media` pasa a objeto, con `mime`, `size_bytes` y `stored`, y sigue sin clave
    de almacenamiento.
- **`text`** es siempre legible. Es `null` cuando el archivo se enseña solo, y
  en un mensaje borrado: cada cliente pone su frase con `deleted` o `unsent`, y
  la app ya instalada la pondría dos veces.
- **`LastMessageOut`** gana `format`, y `preview` es el resumen de la vista: el
  nombre del formato y un dato breve («Documento · menu.pdf», «Ubicación: Casa»).
  Las filas de una edición o de un borrado (spec 102, D9) no cuentan como último
  mensaje.
- **La búsqueda** (`q`) sigue buscando en `content` en crudo.
- **Archivos con rango** (D5). `GET …/messages/{id}/media` acepta
  `Range: bytes=a-b`, `a-` y `-n`:
  - responde `206` con `Content-Range`, `Accept-Ranges: bytes` y `Content-Length`,
    y S3 pide solo ese trozo (`storage.get_object_range`);
  - un rango que no cabe, mal escrito o con más de un trozo da `416` con
    `Content-Range: bytes */<tamaño>`;
  - sin `Range`, `200` como antes, ahora con `Accept-Ranges`;
  - `nosniff` y `CSP: sandbox` van en las tres respuestas.
- **Avisos al teléfono** (3.2, D7):
  - `push_texts.message` pasa por la vista (`notice`): sin marcas, ids,
    coordenadas ni las instrucciones del pedido. Un archivo se nombra por su
    tipo, nunca por su nombre.
  - Una reacción, una edición o un borrado no avisan: `push_fanout.compose` lee
    el mensaje de la clave `inbox.message:<id>`, no compone, y la entrega queda
    `no_longer_true`.
- **El panel** (`schemas/conversation.MessageOut`) gana `format` y `readable`.
  `content` sigue en crudo.
- **Historias** (D8): el adaptador de Instagram y Messenger entrega la URL de una
  historia como archivo (`url:…`) solo si es `https` y de un host de Meta
  (`graph.ATTACHMENT_HOST_SUFFIXES`). El worker guarda la copia por la descarga
  de siempre y fija `media_kind` por el mime (spec 103, T015; `docs/canales.md`).
  Si la descarga falló, el hilo manda igual un `media` con `kind="document"` y
  `stored=false` (la marca es `details.url` de un host de Meta sin copia,
  `inbox_view._lost_story`): la consola y la 1.4.0 dicen «Archivo» con «No se
  pudo descargar el archivo», sin reproductor; la 1.3.1 lo trata como un
  documento que no se puede abrir. Las historias guardadas antes de T015 salen
  igual.
- **Pruebas**:
  - `tests/unit/test_103_message_view.py`, `test_lite_inbox_thread.py`,
    `test_lite_inbox_clear_archive.py`, `test_lite_inbox_media_and_stream.py`,
    `test_push_texts.py` y `test_103_admin_message_out.py`;
  - `tests/isolation/test_103_quote_scope.py` y el barrido de
    `test_console_scope.py`, que deja estos campos solo bajo
    `/console/lite/inbox/`;
  - `apps/channels/tests/test_103_story_media.py`.

## Reservas (spec 043)

Módulo `reservas`, entre la Bandeja y el Consumo. Pantalla `/reservas`
(`app/(console)/reservas/`, `components/reservas/`) en el modo del cliente:
**Servicios** (Agenda · Lista de espera · Ajustes, agenda por profesional; los ajustes llevan los dos avisos con sus márgenes y la franja sin avisos de 21:00 a 8:00 por defecto, sin interruptor, ver [`reservas.md`](reservas.md#los-avisos-al-cliente-final-spec-091)) o
**Aforo** (Ocupación · Lista de espera · Ajustes, mapa de ocupación y lista por
hora con llegadas). Vista (Cuadrícula o Lista) y periodo (Día, Semana, Mes) son
dos controles separados; los botones de cada reserva salen de `allowed`. El
Panel enseña su bloque (de `/reservas/summary`) y la fila «N reservas de hoy sin
confirmar». Todo lo demás —dominio, API, agente, crons, plantillas, Google
Calendar— está en [reservas.md](reservas.md).

**El cliente es un contacto** (spec 086, requisitos 2 y 3). Con el módulo de
Bandeja, el campo de cliente de los diálogos ofrece los contactos del cliente
mientras se escribe, y la cita va al que se elige
([reservas.md](reservas.md#elegir-el-contacto-en-la-consola-spec-086-requisito-2)).
Sin la Bandeja, nombre y teléfono, como antes. **«Crear reserva»** sale en el
panel del contacto de una conversación cuando el detalle trae `contact.can_book`
y `contact.customer_id`. Enlaza a `/reservas?new=1&contact={customer_id}`.
Reservas lee esos parámetros una vez (`parseNewParam`) y los quita de la
dirección. **Abre «Nueva reserva» enseguida**, con un esqueleto en el lugar del
contacto mientras pide la ficha (`getContactAction` → `GET /console/lite/contacts/{contact_id}`).
Cuando llega, el contacto queda elegido, salvo que la persona ya haya escrito
otro: lo escrito manda.
- Si entre tanto se abrió otra ventana o se cerró esta, no la sustituye ni la
  vuelve a abrir.
- Con un id que no vale, el diálogo sigue vacío y dice que no lo encontró.
- Con la sesión caducada, usa el aviso de iniciar sesión de siempre y vuelve a
  `?new=1&contact=`.
- Sin Bandeja, no pide la ficha. El texto vive en el
carril `reservas` (`reservas.contact.book`), no en `inbox`, que la app genera.
