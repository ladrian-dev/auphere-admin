# Canales: alta, coexistencia, página del canal y enlace del dueño

Spec 047 (requisitos 28 a 34). Un **canal** es un número de WhatsApp, una cuenta
de Instagram o una Página de Facebook (Messenger, spec 049) que atiende **un
agente** (`channels.agent_id`). Este documento cuenta cómo se
conecta, cómo se configura y qué pasa cuando el negocio sigue usando su app.

## 1. Conectar un número

- **Desde la consola** (Embedded Signup v5 de Meta,
  `api/console/channel_signup.py`) o **con el enlace del dueño** (sección 4).
- **Modos** (`services/channel_signup_links.MODES`): `coexistence` (el negocio
  sigue con su app WhatsApp Business y Auphere responde a la vez), `cloud_api` (el
  número pasa entero a la API) y `whatsapp_login` (beta por país, nunca en la UE
  ni en el EEE; la activa Auphere en el admin, `whatsapp_login_beta_countries`).
  El `config_id` de Meta del modo beta es `NEXUS_META_CONFIG_ID_WA_LOGIN` (si no
  está, el de `cloud_api`).
- Un número nuevo empieza **en prueba**: «Solo mi equipo» con el teléfono del
  dueño, para que nadie de fuera hable con un agente a medio hacer.
- **La espera de la ventana de Meta se puede cancelar** (047, 30.4; 049, 7.2,
  enmienda del 2026-11-26). Vale para WhatsApp, Instagram y Messenger.
  - **Dónde.** En WhatsApp, en las cuatro superficies que abren el alta: el
    velo de «Conectar WhatsApp» del agente (`connect-whatsapp-dialog.tsx`), el
    de la página Canales del cliente (`whatsapp-connect.tsx`), «Volver a
    conectar» de la medición de anuncios (`ad-measurement-section.tsx`) y el
    diálogo del panel (`meta-signup-dialog.tsx`).
  - **Cómo.** Con «Cancelar», Escape o la ×. Un clic fuera no cancela, para no
    perder lo hecho en la ventana de Meta al volver a la consola. Cancelar
    deja la espera, no cierra la ventana de Meta.
  - **Lo tardío se descarta.** Cada intento lleva su número y su
    `AbortController`. Lo que Meta devuelva a uno cancelado no llega a la API:
    `runWhatsAppSignup` no la llama.
  - **El canje no se cancela.** Cuando Meta devuelve, el velo pasa a
    «Conectando…» sin «Cancelar» (`onMetaDone`).
  - **`loginWithMeta`** (consola y panel) sale por un único sitio que quita el
    oyente y el plazo.
    - El plazo de 5 minutos arranca antes de cargar el SDK.
    - Un intento nuevo cierra el anterior.
    - Cerrar la ventana sin código se dice «Se cerró la ventana de Meta».
  - **Queda fuera** la página del dueño (`/connect/whatsapp`), sin velo ni
    «Cancelar»: al cerrar la ventana, su botón vuelve a estar listo y no
    muestra ningún error.

### Llegar a la configuración del número (spec 063, requisito 2)

- **Quién atiende un número sin agente:** el **principal** del cliente, es decir,
  el marcado por defecto o, si ninguno lo está, el activo más antiguo
  (`services/agents.principal_agent_id`, la regla del turno). Lo usan la página
  del número (`_agent_of`), la pestaña Canales de cada agente (`agent_channels`) y
  las tarjetas de Agentes. El canal interno del probador no sale en ninguna.
- **Desde Canales del cliente:** cada tarjeta lleva a la configuración del número
  («Configurar», `/clients/{ref}/channels/{id}`, que redirige dentro de su agente).
  - **«Sin configurar»:** dice «No responde a nadie» en vez de «Activo», y su
    acción principal es «Decidir a quién responde».
  - **Sin agentes en el cliente:** la tarjeta lleva a crear uno.
  - **Al conectar un número aquí:** al terminar, la consola abre su configuración,
    después de la oferta del catálogo si la hay (047, 30.6).
- **Desde un agente:** todo enlace a «los canales» lleva a su pestaña Canales
  (`?tab=channels`), nunca a Canales del cliente. Eso incluye su tarjeta cuando
  espera un número, «Guardar y conectar un canal» y el arreglo «canal» de la
  revisión.
  - **Por qué importa:** antes, un agente «Listo · sin canal» llevaba a la página
    del cliente. El número se conectaba allí sin agente, se quedaba «Sin
    configurar» y el partner no volvía a ver su configuración (prod, 2026-11-18).
- **«Listo · número sin configurar»:** así sale un agente publicado cuyo único
  número no responde a nadie (`visible_state` con `reason="unconfigured"`).

## 2. La página del canal

`api/console/channel_config.py`, `services/channel_config.py`,
`/console/clients/{ref}/channels/{channel_id}`:

- **Audiencia**: `unset` (sin configurar: no responde a nadie), `team_only` («Solo
  mi equipo», con sus números de prueba) o `everyone` («A todos», con sus
  excepciones). La regla de audiencia se aplica de forma **estricta** en WhatsApp
  para los partners con la consola nueva; los demás siguen con las políticas de
  `admin_access` de la versión (`core/admin_gate.audience_suppresses`).
  «A todos» exige saldo en la bolsa del cliente (`bag_empty`).
- **Escalada**: cuándo se pasa a una persona (pide hablar con alguien, intentos
  fallidos, una queja o un motivo propio), a quién se avisa (campana, correo o
  WhatsApp) y el mensaje de espera. **El aviso de escalado por WhatsApp sale solo
  del propio número** (spec 095, que enmienda el 33.3 de la 047 y el 7.1 de la
  049): si su WABA tiene la plantilla `alert_escalation_v1` aprobada, en el
  idioma en que está aprobada (el español primero si hay varios). Si no la
  tiene, **no sale de ningún otro número**, tampoco del de avisos de Auphere:
  `notify_from` vale `none`, el aviso no se da por enviado
  (`escalation_whatsapp_unavailable` en `operator_notifications.last_error` y un
  evento `operator_alerter.whatsapp_unavailable` al día por cliente) y el correo
  y la Bandeja siguen igual. Vale también para el canal sin destinatarios
  propios (avisa al dueño y a los revisores).
  - **La plantilla se crea desde la página del canal.** Con alguien a quien
    avisar por WhatsApp y sin la plantilla aprobada, la sección de escalado
    enseña una alerta en línea (`escalation-notice.tsx`) que la nombra, dice su
    estado (no existe, en revisión, rechazada con el motivo de Meta, pausada o
    con otra forma) y ofrece «Crear la plantilla de aviso»: el editor de la 075
    con el nombre y las variables fijos y un texto propuesto. La alerta y la
    tabla de plantillas leen la misma lista (`useTemplateList`). La comprobación
    `escalation_template_missing` lleva a esa alerta
    (`fix: create_escalation_template`).
  - **La forma del aviso:** en el cuerpo `{{1}}` (el cliente) y `{{2}}` (el
    motivo), y nada más que rellenar al enviar (ni cabecera con imagen o
    variable, ni botones con variable). Crear o editar `alert_escalation_v1`
    con otra forma da `422 system_variables` o `escalation_shape`, en la consola,
    en el panel y por la API (`check_system_shape`). Con el resumen apagado, las
    variables valen «un cliente» y «lo verás en la Bandeja».
  - Los demás avisos al dueño (`alert_needs_reauth_v1`, coste, etc.) no
    cambian: del número del cliente con la plantilla aprobada en su WABA y, si
    no, del número de avisos de Auphere (el predeterminado de
    `auphere_owner_channels`, en el idioma
    `NEXUS_AUPHERE_ALERT_TEMPLATE_LANGUAGE`, `es_CL` por defecto).
- Cada cambio lleva `If-Match` (`412` con lo que cambió), queda en el historial
  y se puede **deshacer**. **Mover** el número a otro agente, **pausar** y
  **reanudar** avisan al partner y quedan en la auditoría.
- Los checks de la página dicen qué falta para «A todos» y qué bloquea, y
  avisan (sin bloquear) si las pruebas no están al día, si nadie recibe el
  escalado o si el aviso por WhatsApp no puede salir.
- **Instagram y Messenger** (spec 049) usan la misma página con tres
  diferencias, y la página las dice en vez de copiar el texto de WhatsApp
  (`channel-page.tsx`, `social`):
  - **Sin modo de prueba ni excepciones:** escriben con un IGSID o un PSID, no
    con un teléfono, así que solo hay «A todos». El texto manda probar el agente
    en sus pruebas antes de elegirlo.
  - **Avisos por correo y por la Bandeja:** no tienen número desde el que
    avisar por WhatsApp (spec 095, requisito 5). «Por dónde» no ofrece WhatsApp,
    y un destinatario por WhatsApp de antes lleva una nota para cambiar su vía.
    El worker no intenta avisarle por WhatsApp.
  - **Desconectar borra:** el token se borra al momento y lo recibido por el
    canal se anonimiza a los 30 días (`meta_social_retention`, requisito 5.3).
    Volver a conectarlo antes lo cancela. El diálogo de «Desconectar» y el
    aviso de canal desconectado lo dicen.
  - **Conectar se puede cancelar,** como en WhatsApp (sección 1): «Cancelar» y
    Escape mientras la ventana de Meta está abierta, y lo que Meta devuelva a
    un intento cancelado se descarta (`meta-social-connect.tsx`, requisito 7.2).
  - **Pasar a otro agente** dice «Pasar el canal».
  - **Comentarios** (Instagram y Messenger): responder sí o no y la respuesta
    pública bajo el comentario (`_COMMENT_CHANNELS` en
    `api/console/channel_config.py`).

## 3. Coexistencia

El webhook de Meta deja tres streams en Redis y responde enseguida; tres
consumidores del worker los procesan con la RLS del cliente
(`wk/streams/meta_*_consumer.py`):

- **Ecos** (`smb_message_echoes`): lo que el negocio escribe desde su app se
  guarda como mensaje de una persona (`origin = business_app_echo`) y la
  conversación pasa a «La lleva una persona» **2 horas**: el agente calla. Pasado
  el plazo, el siguiente mensaje del contacto lo atiende el agente.
- **Historial**: solo si el canal lo pidió (`config.history_import`); entra como
  `origin = history_import`.
- **Contactos** (`state_sync`): pasan a clientes del negocio.

Los avisos de cuenta de Meta (`account_update`) marcan el canal `degraded` con su
motivo: `PARTNER_REMOVED` → `auth_expired`; `ACCOUNT_OFFBOARDED` y
`PARTNER_APP_UNINSTALLED` → `coexistence_inactive`; `ACCOUNT_DELETED`,
`ACCOUNT_RESTRICTION` y `DISABLED_UPDATE` → `meta_error`. Cada uno deja la
auditoría `channel.problem` y el aviso `channel.problem` al partner. Los tics azules
no se mandan a quien queda fuera de la audiencia.

## 4. El enlace del dueño

`services/channel_signup_links.py`, `api/console/channel_signup.py`: el partner
genera un enlace para un agente (uno pendiente a la vez, `409
link_pending_exists`), el dueño conecta su número desde el móvil, el número queda
asignado a ese agente y empieza en prueba con el teléfono del dueño. Al conectar
se avisa al partner (`channel.connected`). Revocar el enlace lo invalida al
momento.

### Un enlace por canal: también Instagram y Messenger (spec 085)

El mismo enlace, no un flujo aparte. La tabla `channel_signup_links` lleva
`channel` (`whatsapp`, `instagram` o `messenger`; migración `0244`).

- **Los modos.** WhatsApp guarda uno de sus tres modos. Instagram y Messenger
  guardan siempre `meta_login`: el partner no elige nada y el dueño decide en
  su página cómo entra a Meta. Un CHECK liga cada canal a sus modos.
- **Uno vivo por cliente y canal.** Crear un enlace sin agente anula los
  vivos del cliente de ese canal, no los de los demás: uno de Instagram deja
  vivo el de WhatsApp.
- **Uno pendiente por agente y canal.** El índice
  `uq_channel_signup_links_one_pending` va sobre `(tenant_id, agent_id,
  channel)`. Antes de crear, se anulan los caducados de ese agente y canal (motivo
  `expired`): el índice no puede mirar la hora, y un caducado sin anular hacía
  fallar el siguiente con un 500.
- **Dónde se crea.**
  - En Canales del cliente, «Enviar enlace de Instagram al cliente» (y de
    Messenger), con `POST /console/clients/{ref}/channels/{kind}/signup-link`.
    Sale también en la app de escritorio.
  - En el agente, con `POST …/agents/{id}/channels/owner-links` y `channel`.
    `AgentChannelsOut` trae `pending_links` (uno por canal) y conserva
    `pending_link` (el de WhatsApp). Se llega igual que en WhatsApp (AU-1,
    2026-12-07): «Conectar» en la tarjeta de Instagram o Messenger abre el
    diálogo del canal (`ConnectSocial`, sobre el `ConnectMethodDialog` que
    también usa WhatsApp), y «Compartir un enlace» lleva al enlace del dueño.
    Con un enlace pendiente de ese canal, la tarjeta avisa y no abre nada.
  - Pide `channels:write` y que el partner tenga el canal (`enabled_kinds`).
    Sin el canal, la ruta da 404 y la consola no ofrece el botón.
  - El panel de operador sigue solo con WhatsApp: su lista filtra
    `channel = 'whatsapp'`.
- **La página del dueño:** `/connect/instagram/{token}` y
  `/connect/messenger/{token}` (`app/connect/[kind]/`). La ruta mueve el token a
  la cookie de su canal (`nx_owner_link_instagram`, `nx_owner_link_messenger`) y
  redirige a `/connect/{kind}`, que nunca lleva el token en la dirección.
  - La página usa la conexión de la consola, `useMetaSocialConnect`, con las
    acciones del enlace. Pregunta lo mismo («¿Cómo entras a Meta?», solo en
    Instagram y si hay configuración con Página), usa el mismo diálogo para
    elegir y da los mismos motivos.
  - `GET /console/channel-signup/{token}` da `channel`, `meta_config_id` y
    `meta_page_config_id` sacados de `meta_social_service.offer(partner)`.
    Si el partner del cliente ya no tiene el canal, responde `state: unknown`.
- **Conectar:** `POST …/{token}/meta-social` con `{code}` y
  `POST …/{token}/meta-social/complete` con `{nonce, account_id}`.
  - Corren bajo `tenant_scoped_session` del cliente del enlace, con el enlace
    bloqueado (`FOR UPDATE`), como WhatsApp.
  - Sin cuota de números (spec 049).
  - Si el enlace viene de un agente, el canal pasa a él con
    `channel_config.move_channel`, la misma función que «Mover» de la consola.
    Si esa función lo rechazaría (un agente que ya no está publicado), el canal
    se queda en el cliente.
  - Auditan `channel.{kind}.connect` con el actor `link:{id}` y avisan al
    partner con `channel.connected` y `via: owner_link`.
  - Un motivo de Meta (409 `{code, help}`) o Meta sin responder (502) no
    consumen el enlace.
  - La ruta de WhatsApp responde 409 `link_channel_mismatch` a un enlace de
    otro canal, sin consumirlo.
- **La elección pendiente sabe de dónde viene.** En Redis, el valor cifrado de
  `nexus:meta_social:pending:{tenant}:{nonce}` lleva `origin`: `console` o
  `link:{id}`. `MetaSocialConnector.complete` responde `pending_expired` si no
  coincide. Así, una elección iniciada en la consola no se completa desde un
  enlace, ni la de un enlace desde otro. Un valor sin `origin` cuenta como
  `console`.

### Un destino más: el calendario de un profesional (spec 097)

El mismo enlace sirve para que un profesional del cliente conecte su Google Calendar:
`channel = 'calendar'`, `mode = 'google_calendar'` y `staff_id` (FK compuesta, nunca de otro
cliente). No es un canal: no sale en la lista de enlaces de WhatsApp del partner, su `DELETE
signup-links/{id}` da 404, y crear uno de canal no toca los de calendario ni al revés. Su página es
`/connect/calendar` y sus rutas, `…/{token}/calendar/*`. Lo cuenta
[reservas.md](reservas.md#el-enlace-para-mandar-al-profesional-spec-097).

## 5. Instagram y Messenger: quién los ve y por dónde llegan

Spec 049. Meta aprobó los permisos el 2026-11-19 (solicitud del 2026-11-03).

- **Quién los ve:** con `NEXUS_META_SOCIAL_GENERAL_AVAILABILITY=true`, todos los
  partners. Sin ella, solo los que tienen el canal en `partners.beta_channels`
  (panel → Partners → Módulos → Canales en beta). La bandera vive en el entorno
  común de `infra/terraform/20-services/taskdefs.tf` y llega con un
  `terraform apply` por workspace: el despliegue no la cambia.
- **Human Agent:** con `NEXUS_META_HUMAN_AGENT_APPROVED=true`, una persona del
  equipo responde hasta 7 días después del último mensaje del contacto, con la
  etiqueta `HUMAN_AGENT`. El agente sigue con 24 horas (`services/meta_window`).
  La leen la API y el worker que envía.
- **Configuraciones de Facebook Login for Business** (`config.py`,
  `meta_config_id_instagram`, `meta_config_id_instagram_page` y
  `meta_config_id_messenger`). Las tres dan un token de usuario del sistema
  que no caduca.
  - **Instagram: «Auphere Instagram» `29353122964304011`.** Solo pide la
    cuenta de Instagram y `instagram_basic`, `instagram_manage_messages` e
    `instagram_manage_comments`, y Meta la marca como compatible con el inicio
    de sesión con Instagram: el negocio puede entrar con Instagram o con
    Facebook. La consola le añade `prompt=login`, porque sin él quien tiene una
    sesión de Facebook abierta entra con ella y no ve la opción de Instagram
    (spec 049, requisito 8).
  - **No puede pedir Páginas.** Entrar con Instagram no puede conceder
    Páginas, y una configuración que las pide deja de ser compatible. Le pasó
    a la anterior, `1157578836735566`, cuando se le añadieron por INC-53
    (2026-11-01). Las cuentas conectadas con ella siguen funcionando.
  - **Instagram con su Página: «Auphere Instagram + Página»
    `1468805387916611`** (spec 081). Pide la Página y la cuenta de Instagram
    como activos obligatorios, los tres permisos de Instagram y
    `pages_show_list`. Solo se entra con Facebook, sin `prompt=login`.
    - **Por qué existe.** Si el negocio comparte la cuenta de Instagram pero
      no la Página de Facebook vinculada, Meta no manda `messages`. Los
      comentarios sí llegan (guía «Set up Instagram Webhooks» de Meta, parte
      de Unified Login). Le pasó a Gali Artist en producción el 2026-11-26.
    - **Qué hace la consola.** Si la oferta trae `page_config_id`, al pulsar
      «Conectar Instagram» pregunta cómo se entra: «Con Facebook y tu Página»
      (esta configuración) o «Con Instagram» (la de arriba, para cuentas sin
      Página vinculada).
    - **No se suscribe la Página:** basta con que el token lleve la Página
      concedida. La de Auphere no tiene ninguna app suscrita y recibe DMs.
  - **Messenger: «Auphere Messenger» `2188508105420190`** (7 permisos). Solo
    se entra con Facebook, sin `prompt=login`.
- **Webhooks:** Meta admite **una sola URL por app** para los objetos `page` e
  `instagram`. El entorno que recibe un evento de una cuenta que no es suya lo
  reenvía al otro, con el cuerpo y la firma intactos (`meta_webhook_peer`). Si
  el reenvío falla, se registra y Meta recibe igualmente su 200.
  - Del 2026-10-30 al paso a producción apuntaron a staging, para grabar la
    revisión (`docs/qa-canales-meta-2026-10-30/07-webhooks-a-staging.md`).
  - En producción tienen que apuntar a `https://webhooks.auphere.com/webhook/meta`.
    Si no, producción depende de que staging esté encendido para recibirlos.
- **Campos suscritos:** Página, 9 (`messages`, `message_echoes`,
  `message_reactions`, `message_reads`, `messaging_handovers`,
  `messaging_postbacks`, `messaging_referrals`, `messaging_policy_enforcement`,
  `feed`). Instagram, 8 (`comments`, `mentions`, `message_reactions`, `messages`,
  `messaging_handover`, `messaging_postbacks`, `messaging_referral`,
  `messaging_seen`).
  - **Las ediciones se piden aparte** (spec 102, T011a): Instagram
    `message_edit` y Messenger `message_edits` van en
    `INSTAGRAM_OPTIONAL_FIELDS` y `MESSENGER_OPTIONAL_FIELDS`. Al conectar se
    pide todo; si Meta rechaza un campo opcional, se reintenta sin él
    (`meta_social.subscribe.optional_refused`) y el canal se conecta igual.
    La revisión de salud vuelve a pedirlos a los canales que no los tienen, y
    un rechazo nunca marca el canal como enfermo. **Falta que Luis los marque
    en el panel de la app de Meta**: sin eso, Meta no manda las ediciones.

## 6. De qué anuncio viene cada persona (spec 076)

Cuando alguien escribe desde un anuncio de clic a WhatsApp, o desde una
publicación, Meta manda en ese primer mensaje un objeto `referral`.

- **El webhook lo filtra** antes de que salga del proceso
  (`services/ad_referrals.clean_referral`):
  - solo pasan `source_type` (`ad` o `post`), `source_id`, `source_url`,
    `headline`, `body`, `media_type`, `ctwa_clid` y `ref`, cada una con su tope;
  - viaja en la clave `referral_json` del stream;
  - el worker lo vuelve a filtrar al leerlo, y un JSON roto deja
    `inbound.referral_unreadable` y el mensaje sigue.
- **El worker guarda una fila por clic** en `customer_ad_referrals`
  (`persistence/ad_referrals.store_referral`), en la transacción del mensaje:
  - el contacto y el número los fija el servidor;
  - `UNIQUE (tenant_id, provider_message_id)`, así que un reintento del
    webhook no duplica.
- **Qué lo usa:**
  - *La Bandeja lite*: enseña el último clic del contacto en ese número
    (`ad_origin`, ver `docs/consola-lite.md`).
  - *El agente*: recibe el titular y el texto del anuncio como dato, cercados
    con `<ad_referral>` (`pipeline._ad_note`). Solo si el clic es del ciclo
    actual de la conversación, después de `coalesce(context_from, created_at)`.
    Nunca recibe el `ctwa_clid` ni la URL.
- **El `ctwa_clid` es un identificador personal:**
  - nunca va a un log ni a una respuesta de la API;
  - el cron `ad-referral-retention-cron` (planificador, una vez al día y por
    tenant) lo pone a NULL a los `retention_ad_click_days` (90);
  - el resto del origen se queda.
- **Garantía 8:** el clic de un contacto no aparece nunca en la conversación ni
  en el turno de otro, ni en otro número del mismo negocio
  (`tests/isolation/test_076_ad_click_customer_axis.py`).

## 7. Enviar los resultados a Meta (spec 076)

Cada reserva o pedido que el agente consigue en un número se le puede decir a
Meta por la API de conversiones de mensajería, para que los anuncios del
cliente aprendan. Está apagado en todos los números hasta que un partner lo
enciende.

- **Dónde se ofrece** (`services/ad_measurement.available`): números de
  WhatsApp de Meta conectados por Cloud API, no desconectados, de un tenant de
  la lista `NEXUS_AD_MEASUREMENT_TENANTS` o con
  `NEXUS_AD_MEASUREMENT_GENERAL_AVAILABILITY`. La coexistencia no: Meta no lo
  admite. Donde no se ofrece, la página del número no tiene la sección ni la
  explica.
- **Encenderlo** (`PUT /console/clients/{ref}/channels/{id}/ad-measurement`):
  - pide `confirm_data_sharing: true` (`422 confirm_required` sin ella);
  - comprueba con `debug_token` que el token del número tiene
    `whatsapp_business_manage_events`. Si no, `409 reauthorize`, la marca queda
    en `channel_ad_measurement` y la consola pide «Volver a conectar»;
  - crea u obtiene el conjunto de datos de la cuenta (`POST /{waba_id}/dataset`)
    y lo guarda. Si Meta falla, `502 meta_unavailable` y no se enciende nada;
  - queda en la auditoría (`console.channel.ad_measurement`) con quién y la
    confirmación.
- **Volver a conectar** (no con el número en pausa: el alta lo reanudaría) es
  el mismo alta de Meta que conectar el número, con la
  configuración que dice `reconnect_config_id` (la de pruebas del modo si
  `NEXUS_META_CONFIG_ID_WA_EVENTS_TEST_*` está puesta, si no la normal). No
  gasta cuota de canales: `api/console/whatsapp.py` no cuenta el
  `phone_number_id` que el cliente ya tiene.
- **Qué se encola** (`services/ad_conversions.py`, en un savepoint, así que
  medir nunca rompe una reserva):
  - reserva del agente con precio → `Purchase`, sin precio → `LeadSubmitted`;
  - su cancelación, la haga quien la haga, si el original salió o está en cola
    → `OrderCanceled`;
  - pedido o enlace de pago del agente (WooCommerce) → `OrderCreated`;
  - nada de lo creado fuera del chat, nada de quien tiene una baja en ese
    número, y nada si no hay clic ni teléfono.
- **El despachador** (`conversion-events-dispatcher`, en `egress`, cada
  `conversion_dispatch_tick_seconds`): reserva por tenant con plazo y
  `SKIP LOCKED`, envía **un evento por petición** fuera de la transacción y
  anota el resultado.
  - El cuerpo lleva el clic (`ctwa_clid`) si sigue guardado; si no, el teléfono
    normalizado y cifrado con SHA-256 y el número. `partner_agent: auphere`.
  - Un pasajero se reintenta con espera (hasta 6 intentos). Un token o permiso
    retirado deja `reauthorize` en el número. Sin clic ni teléfono,
    `no_identity`. Otro error deja `meta_<código>`. `page_required` aún no lo
    produce nada: falta saber qué código de Graph lo dice (T026).
  - Un evento de más de 6 d 23 h no sale (`too_old`): Meta rechazaría el lote.
  - Apagar descarta lo pendiente. Una cancelación espera a que su original sea
    final.
- **Garantías:** cada evento sale con el conjunto de datos y el token de su
  tenant (`tests/isolation/test_076_conversion_events_tenant.py`), los logs
  llevan el tenant y nunca el clic, el teléfono ni su hash
  (`test_076_logs_carry_no_click.py`), y el evento de un contacto nunca lleva el
  clic de otro (`test_076_ad_click_customer_axis.py`).

## 8. Plantillas: crear, editar y borrar (spec 075)

La consola de partners (Canales → WhatsApp → Plantillas) y el panel de operador
(cliente → integraciones → Plantillas de WhatsApp) crean, editan y borran las
plantillas de la cuenta de WhatsApp del cliente. Meta es la fuente de verdad: la
lista se lee de Meta en vivo y el espejo `whatsapp_template_status` guarda lo que
dicen sus avisos (motivo de rechazo, calidad, recategorización).

**Un solo editor** (spec 075, requisito 10). Crear, «Duplicar» y editar usan el
`TemplateEditor` de `@nexus/ui`, en la consola y en el panel. También lo usan
los clientes de solo envío (spec 077), que crean en el mismo diálogo que
cualquier otro cliente. No hay otro formulario de plantillas.

- **Crear.** Se elige la categoría: Utilidad, Marketing o Autenticación.
  - Con Utilidad o Marketing se escriben la cabecera, el cuerpo, el pie, los
    botones y un ejemplo por variable.
  - Con Autenticación, Meta fija el texto. Solo se eligen el botón de copiar
    código, la caducidad (de 1 a 90 minutos, o ninguna) y el aviso de
    seguridad. La vista previa es el texto fijo de Meta, en español solo si la
    plantilla es en español.
- **Una sola forma de alta.** Las dos pantallas mandan a la API la misma forma
  (`TemplateCreateIn`, en `nexus_api/schemas/whatsapp_templates.py`). Las dos
  rutas crean con `services/whatsapp_templates.submit_template`, que arma lo que
  va a Meta con `to_components` y `parameter_format`. El alta del panel ya no
  acepta los `components` de Meta tal cual.

**Editar** cambia el contenido con el mismo nombre. Meta no deja cambiar el
nombre ni el idioma; para eso sigue «Duplicar». Las reglas viven en un solo
sitio, `services/whatsapp_template_edit.py`, y la consola y el panel las usan
igual:

- **Qué se puede editar.** Plantillas aprobadas, rechazadas o pausadas, cuyo
  contenido el editor sepa pintar entero: cabecera de texto sin variables,
  cuerpo, pie y hasta tres botones de respuesta, URL sin variable o teléfono.
  Lo demás sale sin «Editar» y con una línea que dice por qué y que se edita en
  WhatsApp Manager: en revisión, de autenticación, con imagen, vídeo o documento,
  botones de código, carrusel, o algo que el viaje de ida y vuelta no reproduce.
  Meta sustituye el contenido entero al editar, así que lo que no se pinta se
  perdería.
- **Aprobadas.** Antes de mandar se pide confirmación: vuelve a revisión, y
  mientras está «en revisión» Auphere no la manda (agentes, Reservas y cobros
  exigen `APPROVED`). Meta limita las ediciones de una aprobada; Auphere no lleva
  la cuenta y enseña el motivo que dé Meta. La categoría de una aprobada no se
  cambia.
- **Variables.** Si una edición quita o renombra variables y hay envíos en cola
  con esa plantilla, el aviso dice cuántos fallarán y deja guardar.
- **Plantillas que Auphere manda por su nombre.** Las seis de Reservas
  (`reserva_*`) llevan exactamente las variables de su catálogo. Las dos de
  cobros (`recordatorio_pago_proximo` y `recordatorio_pago_vencido`) no pueden
  ganar una variable fuera de `cliente`, `negocio`, `monto` y `fecha`, ni perder
  una de las que ya llevan.
- **Cambio ajeno.** Cada fila trae una huella de su contenido. Si la plantilla
  cambió en Meta desde que se abrió el editor, por otra persona o por WhatsApp
  Manager, no se pisa: se avisa y se ofrece recargar.
- **Después de guardar.** Se vacía la caché de plantillas de la cuenta, se vuelve
  a leer de Meta y el espejo pasa al estado nuevo sin el motivo de rechazo, salvo
  que el aviso de Meta haya llegado antes. La pantalla de Reservas de la consola
  lite lo ve enseguida.
- **Rastro.** Cada edición deja `console.template.edit` (la persona de la
  consola) o `admin.template.edit` (el operador de la cabecera `X-Operator-Id`),
  con el antes y el después. El texto de error de Meta va a la pantalla, nunca a
  los registros.

## 9. Dónde mirar si algo falla

- El estado visible del canal sale de `services/agent_lifecycle.channel_visible_state`
  (`pending_link`, `disconnected`, `problem`, `paused`, `unconfigured`,
  `team_only`, `everyone`).
- La conciliación diaria de mensajes con Meta queda en `meta_reconciliation_runs`
  y sus diferencias se ven en el admin (`GET /admin/reconciliations`).
- Los consumidores de coexistencia mandan lo que falla a su buzón de descarte con
  el error.
- **Una marca interna nunca sale hacia el cliente** (bug `ubicacion-sale-como-texto`,
  2026-12-10). Las marcas son `[location:…]`, `[image]`, `[media:…]`, `[template:…]`…:
  texto para el modelo y el panel. La gramática vive en `nexus_channels/markers.py`.
  - Si el texto de una fila saliente es una marca, el despachador no la envía: queda
    `failed` con `internal_marker` y `outbound.outcome` = `internal_marker`.
  - Un pie que es una marca se envía como «sin pie».
  - Un `internal_marker` en los registros es siempre un fallo de quien escribió la
    fila, nunca del canal.
- **La ubicación va en texto**: el agente da la dirección de la sede de la ficha
  (nota `_LOCATION_NOTE` del runtime).
  - `notification.send_location` está retirada (0253) y el runtime no la ofrece
    aunque una lista blanca la nombre.
  - No hay pin nativo: las sedes no guardan coordenadas.

## 10. Quién es cada persona y a qué teléfono se le escribe (spec 086)

**Una sola regla para encontrar a una persona** (`services/contacts/identity.py`,
`find_person`). Cada paso que no encuentra pasa al siguiente:

1. por su BSUID;
2. por su teléfono: sus formas contra `customers.phone`, el identificador y
   `+identificador`;
3. por su identificador.

Con varias coincidencias gana la más antigua (`created_at`, luego `id`). Nunca
reescribe el identificador ni une dos contactos (spec 050, D2; garantía 8). La
usan Reservas (cita y lista de espera, `contact_customer`), el outbox de avisos y
el worker al recibir.

- **Al recibir** (`nexus_worker/persistence/messages.py`, `upsert_customer`): la
  búsqueda es `find_person` con el BSUID, el teléfono que da Meta y el
  identificador. Así, un contacto creado desde la agenda con `52…` recibe el
  WhatsApp de `521…`, y un contacto de Instagram o Messenger con el teléfono
  guardado recibe los WhatsApp de ese número, en una conversación aparte de la de
  Instagram (la memoria va por canal). Solo se compara como teléfono el que da
  Meta: el identificador solo puede ser un id de Meta. Lo demás no cambia: pone el
  BSUID, el teléfono y el @usuario que falten, sigue las reglas del nombre y, si
  el BSUID y el teléfono (en cualquiera de sus formas) son de contactos distintos,
  gana el del BSUID, no le pone el teléfono y avisa `customer.identity_conflict`.
  Prueba: `tests/isolation/test_086_inbound_identity.py`, por el despachador.

- **Formas de un teléfono** (`phone_key`, `phone_forms`): solo las cifras, al
  menos 7, sin `+`, espacios, guiones ni paréntesis. **Solo México** tiene
  equivalencia: `52` + 10 cifras es el mismo móvil que `521` + esas 10 (WhatsApp
  escribe `521`; la persona, `52`). Ningún otro país: una equivalencia de más
  junta a dos personas. Se guardan las cifras tal cual llegan; la equivalencia
  actúa solo al comparar.
- **Guardar un teléfono** (`attach_phone`): solo en un contacto sin teléfono ni
  BSUID (al de BSUID el envío le escribe por él; con un `phone` escrito, todas sus
  respuestas irían a ese número), y solo si ningún otro contacto del cliente lo
  tiene en alguna de sus formas. Deja `preferences.phone_by` (`person` o `agent`) y
  `phone_at`. Desde entonces, los WhatsApp de ese número caen en ese contacto
  (riesgo aceptado, spec 086), pero ese teléfono no prueba nada más: el alta de
  Quédate y las conversiones de Meta solo usan el que dio Meta (`verified_phone`,
  `verified_whatsapp_phone`; `tests/isolation/test_086_quedate_unverified_phone.py`).

**A qué teléfono se escribe** (`services/contacts/reach.py`, `whatsapp_phone`):
el de la cita; si no, `customers.phone`; si no, el identificador, solo si tiene
forma de teléfono y el contacto tiene alguna conversación de WhatsApp y ninguna en
Instagram, Messenger, TikTok o Telegram. El id de Meta y el BSUID nunca son un
teléfono, tampoco cuando una cita del agente de antes de la spec 086 los guardó
como teléfono de la cita. Lo usan los avisos de Reservas y `reservas.create` y
`reservas.join_waitlist` del agente. El alta de Quédate usa la misma regla sin un
`customers.phone` escrito (`verified_whatsapp_phone`).

**El envío** (`streams/outbound.py`), en WhatsApp: con `phone`, al teléfono; con
solo BSUID, por el BSUID (spec 050); con un identificador sin punto, solo si
`whatsapp_phone` lo da por teléfono. Si no (el id de Meta de un contacto de
Instagram o Messenger), el mensaje queda `failed` con `no_whatsapp_phone`, sin
reintento.

## 11. Qué tipo de mensaje llegó (spec 102)

Cada entrante se guarda con su tipo (`messages.kind`) y sus datos
(`messages.details`). La forma de cada tipo está en
`specs/102-cuando-responder/data-model.md`. **El texto que lee el modelo
(`content`) no cambia:** lo fija `tests/unit/test_102_render_content_golden.py`.

- **Una sola conversión:** el adaptador dice qué llegó con `InboundMessageKind`
  (el tipo «del cable»). `nexus_channels.message_kinds.stored_kind` lo pasa al
  de la base: `interactive` se guarda como `interactive_reply`. Un tipo que la
  base no conoce deja la columna vacía, y el mensaje se guarda igual.
- **Por el stream:** `kind` como siempre, y `details` como un único campo JSON.
  Si falta o está roto, el worker lo deja en `NULL` y sigue.
- **Los datos son del cliente final.** Una ubicación, unos teléfonos o el JSON
  de lo no soportado (`details.raw`, 8 KB como mucho) **nunca van a los
  registros**. Borrar a una persona (`erase_customer_in_channel`) vacía
  `details`, `previous_content` y `edited_at`. `kind` se queda: dice qué era,
  no qué decía.
- **Nada se abre.** Una URL compartida o una ubicación se guardan tal como
  llegaron, sin pedir nada a esa dirección. Solo se guardan URL `http(s)`.
  **Una excepción: el archivo de una historia** (spec 103, D8). Meta lo borra a
  las 24 h, así que la mención y la respuesta a una historia guardan una copia
  por la descarga de siempre (`url:…`), solo si la URL es `https` de un host de
  Meta (`ATTACHMENT_HOST_SUFFIXES` de `graph.py`). El webhook no manda
  `media_kind`: el worker lo fija por el mime (`image`, `video`, y `document` si
  no es ninguno). Si la descarga falla, la historia queda sin copia y la Bandeja
  lo dice («No se pudo descargar el archivo», con `stored=false`). La copia no
  va a visión ni a ningún modelo, y el turno lee la historia como antes.
- **Las descargas de medios no salen de Meta** (spec 102 D13, `/cso` del
  2026-12-11). Se cumplen tres reglas, que fijan
  `apps/channels/tests/test_103_attachment_redirects.py` y
  `apps/api/tests/unit/test_103_download_transport.py`:
  - **Instagram y Messenger** (adjuntos, historias y la foto de perfil:
    `MetaSocialClient.download_attachment`):
    - las redirecciones se siguen a mano, como mucho tres;
    - cada salto pasa la misma regla que la primera URL
      (`graph.attachment_url_allowed`): `https`, un host de
      `ATTACHMENT_HOST_SUFFIXES`, sin usuario y en el puerto por defecto;
    - una redirección a la IP de metadatos, a un host interno o a otro esquema
      se corta sin pedirla, y la descarga cuenta como fallida.
  - **Por debajo**, el cliente se construye solo en
    `meta_social_service.new_client`, tanto en la API como en el worker (el
    arranque y el cron). Descarga por `PublicTransport`, que solo conecta a
    direcciones públicas en los puertos 80 y 443, así que un nombre de Meta
    que resuelva a una dirección privada también se rechaza.
  - **WhatsApp** (`MetaClient.download_media`):
    - el token solo viaja por `https`;
    - un 3xx es un error: ni se sigue ni se guarda su cuerpo como archivo.
- **Lo que cambió de tipo** (el texto para el modelo es el mismo):
  - WhatsApp:
    - el carrito del catálogo es `order`;
    - una edición del cliente es `edit`, porque Meta manda `unsupported` con
      `type=edit`, sin el mensaje original ni el texto nuevo;
    - unas coordenadas fuera de rango son `unsupported`, y el modelo lee
      `[unsupported:location]`.
  - Instagram y Messenger:
    - lo compartido (`share`, `ig_reel`, `fallback`) es `shared`, con su URL,
      y ya no pierde el texto que lo acompaña;
    - la mención en una historia y la respuesta a una historia son `story`.
- **El borrado de WhatsApp no se conoce todavía.** Todo `unsupported` que no
  sea una edición se guarda con `details.subtype` y `details.raw`, que es de
  donde se leerá cuando se capture uno (spec 102, T001).

### Ediciones y borrados (spec 102, D9)

- **Un solo sitio los aplica: el worker** (`runtime/message_changes.py`, desde
  `accept_inbound`). La API los encola como un entrante más, con quien los
  manda: la edición con `edit:{mid}:{n}` y el borrado con `delete:{mid}`. La
  API ya no toca filas (`_mark_unsent` desapareció).
- **El original tiene que ser un entrante del mismo cliente, del mismo canal y
  de la misma conversación**, y no una edición, un borrado ni una reacción. Si
  no aparece, la edición o el borrado se guardan igual, sin origen
  (`details.has_target = false`).
- **Siempre queda una fila del cambio**: `kind` `edit` o `delete`, contenido
  vacío, `no_reply_reason` con el mismo nombre y `details.target_provider_id`.
  No abre turno, no manda los ticks azules, no mueve la ventana de 24 h ni el
  orden de la Bandeja y no reabre una conversación cerrada. Una edición o un
  borrado de alguien sin conversación no crea nada.
- **Edición:** el original guarda el texto nuevo, `previous_content` (el
  anterior) y `edited_at`. Si el original aún espera su turno, el turno lee el
  texto nuevo.
- **Borrado:** el original se vacía (texto, `details`, `previous_content` y el
  archivo, que también se borra de S3 tras el commit), queda con `deleted_at`
  y sale del turno que lo esperaba. La Bandeja lo enseña como eliminado
  (`deleted_at` o el `unsent` antiguo). El archivo solo sale de S3 si ninguna
  otra fila del negocio usa su clave: la copia «[comprobante]» que una revisión
  de pago reenvía al revisor la comparte y sigue viéndose.
- **WhatsApp:** la edición llega sin origen ni texto, así que solo queda la
  fila del cambio. El borrado, cuando se capture uno (T001), irá por el mismo
  camino.
- **La Bandeja se entera:** cada cambio publica `conversation.updated`. Una
  reacción que no abre turno, también (spec 103, 1.5): tras guardarse, sin el
  emoji, y una sola vez aunque llegue repetida.
- **Lo que lee el modelo:** el historial deja fuera reacciones, ediciones,
  borrados y lo no soportado, y no repite los mensajes del turno en curso. Un
  sticker suelto no se manda a describir: el modelo lee `[sticker]`.
