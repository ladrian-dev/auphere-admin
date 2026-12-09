# Investigación: el calendario del centro

Fase 0 del plan. Cada decisión dice qué se eligió, por qué y qué se descartó. El mapa del código de partida está en la nota de KB `[[research/2026-12-09-calendario-del-centro]]`.

## D1 — Dónde vive la conexión del centro

- **Decisión:** una tabla nueva, `reservation_center_calendar`, con una fila por cliente como mucho (clave `tenant_id`). Tiene las mismas columnas, con los mismos nombres, que `reservation_staff_calendars` (0174 y 0228): calendario y su nombre, conexión, estado, desde cuándo, cuenta, conexión anterior, quién la empezó, último error y última pasada.
- **Por qué:** `reservation_staff_calendars` tiene como clave `(tenant_id, staff_id)`, con clave ajena a `reservation_staff`. Todo `calendar_sync` da por hecho que una fila es una persona.
- **Descartado:** una fila con `staff_id` nulo en la tabla de los profesionales. Rompe su clave y cada consulta que la lee.

## D2 — La referencia de cada evento del centro

- **Decisión:** una tabla nueva, `reservation_center_events`, con una fila por reserva que tiene evento en el calendario del centro.
  - Columnas: `tenant_id`, `reservation_id`, `calendar_id`, `event_id`, `fingerprint` y `written_at`.
  - Clave ajena compuesta `(tenant_id, reservation_id)` a `reservations (tenant_id, id)`, que ya es única (`uq_reservations_tenant_id`), con `ON DELETE CASCADE`.
  - **Se escribe siempre en `_own_tx`**, una transacción corta aparte, nunca en la de la pasada.
- **Por qué va en su propia transacción:** la clave ajena toma `FOR KEY SHARE` sobre la fila de la reserva. Si eso quedara en la transacción de la pasada, que puede durar hasta 300 s, un `move_booking` o un `cancel_booking` con `FOR UPDATE` esperaría hasta que la pasada termine. Es el mismo bloqueo que 043, 12.18 evita con `reservations`.
- **Descartado:** una segunda columna en `reservations` (`center_event_id`). Obliga a escribir en `reservations` desde la pasada, que es justo lo que 12.18 prohíbe.

## D3 — Cambiar el título o la hora: borrar y volver a escribir

- **Decisión:**
  - **La huella.** `fingerprint` es la huella de `(calendario, inicio, fin, título)`. Para saber si hay que reescribir, la pasada calcula el título que toca y la compara con la guardada.
  - **Si cambia:** se borra el evento viejo con la conexión actual y luego se escribe el nuevo, como al mover una reserva de un profesional.
  - **Si el evento ya no estaba:** un 404 al borrar cuenta como borrado.
- **Por qué:**
  - Reutiliza las dos acciones del proveedor que ya usamos y probamos: `GOOGLECALENDAR_CREATE_EVENT` y `GOOGLECALENDAR_DELETE_EVENT`.
  - Los cambios de una reserva son raros comparados con su número.
  - La huella no guarda texto: el nombre del cliente no queda copiado en otra tabla.
- **Descartado:** `GOOGLECALENDAR_UPDATE_EVENT`. Sería una acción más del proveedor que no hemos probado contra Google, y sus argumentos no están en el código. Si más adelante se quiere conservar el id del evento, se cambia en la puerta sin tocar el resto.

## D4 — La marca del centro y quién la ignora

- **Decisión:** el centro usa la marca `auphere:centro:<id de la reserva>`, con su propia expresión regular, y solo cuenta si el evento lo organiza la propia cuenta (`organizer.self`), igual que `_marker_of`.
  - **Cuando se lee un ocupado** (`busy()`), un evento con marca del centro organizado por la cuenta no bloquea nunca. Vale para los profesionales y para el «Google del negocio» antiguo, y cumple 8.2 aunque el calendario del centro esté en la misma cuenta que la conexión de la spec 023.
  - **`_settle_marked`** de los profesionales solo busca `auphere:reserva:`, así que la marca del centro no lo toca.
- **Por qué:** sin una marca distinta, un evento del centro leído por la pasada de un profesional se adoptaría o se borraría como si fuera suyo (043, 13.6).

## D5 — La identidad del proveedor

- **Decisión:** `tenant_<slug>_center`. Es distinta de `tenant_<slug>`, la conexión antigua de la spec 023 que encuentra `_business_google`, y de `tenant_<slug>_staff_<id>`. La misma autorización de Google en Composio, porque solo puede haber una (`ComposioAuthConfigAmbiguous`).
- **No puede chocar con otra:**
  - el slug de un cliente no lleva guion bajo (`schemas/tenant.py`, `_SLUG_RE = ^[a-z0-9]+(?:-[a-z0-9]+)*$`), así que `tenant_x_center` nunca es la identidad antigua de otro cliente;
  - una prueba lo deja fijado, porque la base no lo impide (no hay CHECK sobre `tenants.slug`).

## D6 — El enlace de un solo uso

- **Decisión:** un canal nuevo en `channel_signup_links`, `calendar_center`, con modo `google_calendar`, sin `staff_id` ni `agent_id`.
  - **Las restricciones se amplían**, no se aflojan:
    - el CHECK de canales añade `calendar_center`;
    - el de modo por canal añade `(channel = 'calendar_center' AND mode = 'google_calendar')`;
    - uno nuevo exige `channel <> 'calendar_center' OR (staff_id IS NULL AND agent_id IS NULL)`.
  - **Un enlace vivo por cliente:** índice único parcial `(tenant_id) WHERE channel = 'calendar_center' AND consumed_at IS NULL AND revoked_at IS NULL`.
  - **Se crea, se anula y se consume** con las funciones de `channel_signup_links.py`, ampliadas para un destino sin profesional.
- **Por qué:**
  - Es un flujo por concepto: la misma tabla, la misma huella del token y las mismas reglas de 7 días y un uso.
  - El CHECK de 0251, `(channel = 'calendar') = (staff_id IS NOT NULL)`, sigue intacto.
- **Qué toca el canal nuevo** (barrido de `'calendar'` y de `CALENDAR` en la API, la consola y el panel):
  - **Pantalla de Canales:** `CHANNELS = ("whatsapp", "instagram", "messenger")` y `recent_links` solo lista esos, así que un enlace del centro no sale ahí. `mint_link` rechaza `calendar_center` (`unknown_channel`): el centro tiene su propia función, como `mint_calendar_link`.
  - **Sitios que hay que abrir al centro:**
    - `revoke_link`: el texto de auditoría para `calendar_center`;
    - `channel_signup.py`: líneas 179, 322, 328 y 342;
    - `app/connect/calendar/page.tsx`: líneas 37 y 40;
    - `app/connect/calendar/actions.ts`: línea 38;
    - el tipo `channel` de `lib/backend.ts:858`.
  - **La cookie** `ownerLinkCookie("calendar")` sirve igual: la ruta es la misma.
  - **El índice `uq_channel_signup_links_one_pending`** (0244) es por `(tenant_id, agent_id)`. El enlace del centro lleva `agent_id` nulo, y en un índice único los nulos no chocan.
- **Descartado:** reutilizar `channel = 'calendar'` con `staff_id` nulo. Obliga a aflojar ese CHECK, y un enlace de profesional podría quedarse sin profesional.

## D7 — La página pública

- **Decisión:** las mismas rutas.
  - En la API: `GET /console/channel-signup/{token}` y `POST|PUT …/calendar/*`. Despachan por el canal del enlace.
  - En la consola: `/connect/calendar/{token}` y `/connect/calendar`. Pintan la variante del centro (negocio, aviso de que verá los nombres, cuenta del negocio).
  - Ni la cookie (`nx_owner_link_calendar`) ni el límite de intentos cambian.
- **Por qué:** es un flujo por concepto, y la superficie `1` ya está abierta y revisada por el `/cso` de la 097.

## D8 — Un calendario no puede ser de dos

- **Decisión:** una función disparadora, `reservation_calendar_owner_check()`, en las dos tablas (`BEFORE INSERT OR UPDATE OF calendar_id`).
  - Toma `pg_advisory_xact_lock` sobre `(tenant_id, calendar_id)`.
  - Si la otra tabla ya tiene ese calendario en ese cliente, lanza `unique_violation` (SQLSTATE `23505`) con la restricción `uq_reservation_calendar_owner`.
  - El servicio lo traduce a 409 `calendar_in_use`, como hoy con `uq_staff_calendars_calendar`.
- **Por qué:** 043, 12.4 pide que lo impida la base, y un índice único no cruza dos tablas. El candado evita la carrera de dos elecciones a la vez.
- **Descartado:** una tabla de «calendarios reclamados» que las dos referencien. Habría que escribir en dos sitios y mantenerlos iguales.

## D9 — El principal no se elige solo, y un profesional no se lleva el del centro

- **Decisión:**
  - **En el centro,** al activarse la conexión, la fila queda en «elegir calendario» aunque el principal se pueda escribir (5.3).
  - **En los profesionales,** `_using()` mira también la tabla del centro. Así `_activated`/`_pick` no le asignan el calendario del centro (6.3), y la fila del profesional pide elegir.

## D10 — La pasada del centro

- **Decisión:** `sync_tenant` llama a `_sync_center` después de las tres partes de los profesionales y antes de `_record_outcome`.
  - **Pasos, cada uno con su propio `try`:**
    1. asentar lo pendiente (la autorización);
    2. quitar: reservas que ya no están vivas, referencias de otro calendario y la desconexión en curso;
    3. terminar la desconexión;
    4. escribir y reescribir, como mucho `CENTER_WRITES_PER_PASS = 100` por pasada;
    5. leer los eventos con marca del centro en la ventana, para reparar los que faltan, se movieron o sobran.

    Un fallo del centro se guarda en su fila y no para a los profesionales (3.8).
  - **Va después de todo lo de los profesionales**, también después de `_read_business_busy`, y **con un tope de tiempo**:
    - el centro tiene hasta `CENTER_BUDGET = 90 s` de reloj monótono (`time.monotonic()`), y lo que no llegue a escribir queda para la pasada siguiente, con `last_error` vacío;
    - si una pasada entera no avanza nada, la fila dice `slow`.
  - **Por qué el tope:** `make_process` envuelve `sync_tenant` en `asyncio.wait_for(…, 300 s)`. Si salta, `each_tenant` (`core/periodic.py`) lo cuenta como `tenant_failed` y la transacción del cliente se deshace entera, con el ocupado de los profesionales y `_record_outcome` incluidos. Un centro lento no puede llevarse eso por delante.
  - **Qué reservas entran:** las vivas, `pending` o `confirmed`, con `ends_at > now` y `starts_at < now + SYNC_AHEAD` (60 días), de cualquier modo y profesional. Las demás no tienen evento, o se les quita.
  - **El botón «Comprobar» del centro** no pasa por `only`, que hoy es el UUID de un profesional. Llama a una función propia, `refresh_center()`, que asienta la autorización, lee el estado y escribe como mucho 10 eventos, con un tope de 10 s. El resto queda para el cron, porque una petición HTTP no puede esperar 100 escrituras.
  - **`has_work`** es cierto si hay fila del centro o quedan referencias del centro por quitar.
- **Por qué 100 por pasada:** si cada llamada al proveedor tarda de 0,5 a 1 s, 100 escrituras caben en los 90 s del tope. Con 200 reservas por venir, quedan escritas en dos o tres pasadas de 120 s (CE-003). Lo que de verdad manda es el tope de tiempo. El ritmo real se mide en staging (quickstart).

## D11 — El título

- **Decisión:** lo arma una función pura, `center_title(reservation, staff_name, customer_name)`, que se prueba por sí sola.
  - **Modo servicios:** «‹service_name› · ‹contact_name› (con ‹staff›)». `service_name` es el nombre que quedó en la reserva al darla. `staff` es el nombre actual del profesional, así que renombrar a alguien reescribe sus eventos.
  - **Modo aforo:** «‹N› personas · ‹contact_name›».
  - **Pendiente:** «Por confirmar · » delante.
  - **El nombre del cliente:** `contact_name` de la reserva; si no hay, el nombre del contacto (`customer_id`), el mismo que pinta la agenda. Si tampoco hay, sin ese trozo.
  - **El idioma:** en español. El negocio no tiene hoy un idioma propio guardado:
    - `businesses` tiene país, zona y formato de hora, pero no idioma;
    - los recordatorios de Reservas van solo en español (`templates.LANGUAGE = "es"`);
    - el idioma que existe es el de cada persona en la consola (`console_identity.locale`), y el calendario es del negocio, no de quien lo conecta.

    Está en «Decisiones tomadas sin Luis».
  - **El modo** es el de la reserva (`reservations.mode`), no el del cliente. Así, después de cambiar de modo, cada reserva sigue con su forma.
- **El evento:**
  - inicio y fin en la zona horaria del cliente (`ctx`), con `timezone` del negocio;
  - `transparency: opaque` y `send_updates: none`;
  - sin asistentes;
  - descripción, solo la marca.

## D12 — Ciclo de vida

- **Cambio de modo:** `apply_choice` desconecta a los profesionales al salir de Servicios y no toca la fila del centro (7.3). Las reservas que cancela el cambio de modo se quitan del centro en la pasada siguiente, por su estado.
- **Apagar el módulo:** el cron recorre a todo cliente con `reservation_settings`, encendido o no (`run_for_reservation_tenants`). El centro sigue sin código nuevo (7.4).
- **Borrar el cliente:** `tenant_lifecycle` reúne la conexión del centro, y su `previous_connection_id` si la hay, junto con las de los profesionales, y se las pasa a `let_go_of` (7.5).
- **Aforo:** `settle_pending` y los pasos de los profesionales no miran el modo, porque leen filas de `reservation_staff_calendars`, que en aforo no hay. La pasada del centro tampoco lo mira. Una prueba en aforo lo deja fijado.
- **Desconectar:** como `disconnect` de un profesional:
  - la fila pasa a `disconnecting` y deja de escribir al momento;
  - la pasada borra los eventos de reservas por venir que guarda `reservation_center_events`, y luego revoca;
  - si borrar falla por permiso, revoca igual y suelta las referencias (7.1).
- **Cambiar de calendario** (solo el cliente): las referencias con otro `calendar_id` se borran con la conexión actual y se escriben en el nuevo (6.5).

## D13 — Pantallas

- **Consola del partner:**
  - `team-section.tsx` deja de montar `StaffCalendarsSection` y sus acciones.
  - `reservas-business-section.tsx` monta al final un bloque «Calendarios de Google». Dentro, primero `CenterCalendarSection` y, en servicios, `StaffCalendarsSection` con las cuatro acciones del partner que hoy inyecta Equipo.
- **Consola del cliente:**
  - en `services-settings.tsx`, `CenterCalendarSection` va encima de `StaffCalendarsSection`, en la columna de la derecha;
  - `capacity-settings.tsx` la monta en su propio bloque.
- **La pieza** `center-calendar.tsx` va junto a `staff-calendars.tsx`. Reutiliza su fila, sus estados, `settleAction` y el diálogo de confirmación.
- **Textos** nuevos en `i18n/lanes/reservas.ts`, en español y en inglés, sin punto y coma (`words.test.ts`).

## D14 — App móvil

- **Decisión:** sin pantalla nueva (fuera de alcance). La API añade `center_calendar` a la lectura de Reservas, así que se regenera el esquema: `export_openapi.py`, `pnpm gen` y `verify.sh mobile`.

## D15 — Auditoría

- **Decisión:** vocabulario nuevo en `console_audit_vocabulary`, en la misma migración:
  - `reservations.center_calendar_link_created`
  - `…_link_revoked`
  - `…_link_used`
  - `…_connected`
  - `…_chosen`
  - `…_disconnected`

  Cada una con su texto en español y en inglés. El actor es `console:<correo>`, `client:<correo>` o `link:<id>`. La cuenta solo va en `…_link_used` y `…_disconnected` (097, 10.2). La identidad del proveedor no va nunca.

## D16 — Migración

- **Decisión:** `0252_center_calendar`, sobre `0251_calendar_signup_links`.
- **Lo que hace:**
  - crea las dos tablas, con RLS forzada (`ENABLE` + `FORCE`) y la política `<tabla>_tenant_isolation` con `USING` y `WITH CHECK` sobre `NULLIF(current_setting('app.tenant_id', true), '')::uuid`, como `reservation_staff_calendars` (0174);
  - crea la función y los dos disparadores;
  - amplía los CHECK y añade el índice del enlace;
  - añade el vocabulario.
- **La bajada** lo quita todo en orden inverso.
- **Ojo con las otras ramas:** `098-cada-evento-su-negocio` y `099-envio-a-datadog` llegan a 0250 y 0251. Si una de ellas fusiona antes otra 0252, se renumera al traer `develop`.
