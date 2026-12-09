# Investigación: el partner deja las reservas del cliente listas

Fuentes: el diseño publicado (https://claude.ai/artifact/F7iNCVWiB59dLbRP8f1EQ2), la nota de KB `research/2026-12-08-reservas-del-partner.md`, las specs 040, 043, 048, 057, 060, 064, 085 y 091, y el código de la rama (mapa en «Lo que hay en el código»).

## D1 — Rutas nuevas del partner sobre los servicios de la lite, no abrir la lite

- **Decisión:** las rutas cuelgan de `/console/clients/{ref}/reservas/*`, con el alcance de cliente del partner, y llaman a los mismos servicios que la lite.
- **Por qué:** las rutas lite están cerradas al partner a propósito (`test_lite_route_scope.py`): su alcance es la persona del cliente. Abrirlas mezclaría dos identidades en una ruta.
- **Descartado:** un parámetro «como partner» en las rutas lite, que rompería esa prueba de alcance y su razón.

## D2 — Despegar los servicios de quién llama

- **Decisión:** lo que hoy recibe el alcance de la lite pasa a recibir el cliente y el actor. Las rutas lite y las del partner llaman a lo mismo.
- **Por qué:** «un flujo por concepto». Dos copias de las reglas de Reservas divergen, y la spec pide las mismas reglas y los mismos mensajes (requisito 1.4).
- **Qué cambia:** el actor de auditoría, las claves de Redis con prefijo de la lite y la dirección de vuelta del proveedor.

## D3 — El enlace del calendario es un destino más de los enlaces de la 085

- **Decisión:** la tabla de enlaces de la 040/085 gana el destino «calendario» y la referencia al profesional, con FK compuesta. No hay tabla nueva.
- **Por qué:** el ciclo de vida ya es el que pide la spec: huella, 7 días, un uso y anular. También la página pública, la cookie, la redirección 303, el límite por token, la credencial de servicio y el bloqueo `FOR UPDATE`. Una tabla aparte repetiría todo eso.
- **Descartado:** reutilizar el enlace crudo del proveedor con una caducidad más larga. Composio no la ofrece, y aun así no se podría anular ni saber quién lo pidió.

## D4 — El enlace del proveedor se crea al pulsar «Conectar con Google»

- **Decisión:** la página pública pide a la API, con el token, que cree en ese momento la autorización del proveedor para el profesional. La API devuelve la dirección de Google, y la página navega a ella.
- **Por qué:** la autorización del proveedor caduca en una hora. Crearla al abrir el enlace, y no al pedirlo, es lo que deja que el nuestro dure 7 días.
- **Consecuencia:** cada pulsación crea una autorización nueva. El límite por token, 10 por minuto, impide abusar.

## D5 — El enlace se consume al quedar conectado, no al pulsar

- **Decisión:** el enlace queda usado cuando la conexión del profesional pasa a «conectado», sea al volver a la página o en la pasada siguiente.
- **Enmienda del 2026-12-09 (T045, `/cso`):** solo si esa conexión la empezó el enlace (`connection_started_by = link:{id}`). Si el profesional queda conectado por otra vía con el enlace vivo, el enlace se anula y se audita `reservations.calendar_link_closed`.
- **Por qué:** si se consumiera al pulsar, un profesional que cancela en Google se quedaría sin enlace. La spec lo pide en el requisito 8.6.

## D6 — Elegir calendario, solo en la página del profesional y en la consola del cliente

- **Decisión:** la página pública gana dos llamadas con el token: listar los calendarios de esa cuenta y elegir uno. Valen mientras el enlace no está usado, anulado ni caducado, y su profesional sigue siendo el del enlace.
- **Por qué:** es la lectura de la decisión 4. El partner desconecta, pero no ve la lista de calendarios de nadie (requisito 11.3).
- **Consecuencia:** si el principal no se puede usar, el enlace no se consume hasta que el profesional elige (requisito 8.3).

## D7 — Desconectar desde el partner reutiliza el servicio del cliente

- **Decisión:** el partner llama al mismo servicio que hoy desconecta desde la lite. Se audita como `console:<correo>`.
- **Por qué:** el requisito 9.1 pide exactamente el mismo efecto que en el cliente.

## D8 — Con una conexión sana no se crea enlace

- **Decisión:** pedir un enlace de un profesional con una conexión que funciona da 409. Si la conexión está rota, sí se crea.
- **Por qué:** sustituir a alguien obliga a desconectar antes, y eso queda en la auditoría como un acto aparte. Es la mitigación que queda tras la decisión 4.

## D9 — El cliente usa el mismo enlace

- **Decisión:** «Copiar enlace» de la consola del cliente pasa a crear el enlace de 7 días. La ruta lite que entregaba el enlace crudo deja de hacerlo.
- **Por qué:** un solo camino. Con dos, el cliente seguiría mandando enlaces de una hora.
- **Ojo:** la app móvil. Ver «Lo que hay en el código».

## D10 — Las pantallas son las del cliente, con las acciones inyectadas

- **Decisión:** las piezas de `components/reservas/settings` reciben sus acciones por props, como ya hace la página del enlace de la 085. Negocio del partner las monta con acciones que llaman a las rutas del partner.
- **Por qué:** mismas reglas, mismos textos y una sola pieza que mantener (requisito 1.4).
- **Consecuencia:** cada acción inyectada se envuelve en `settleAction` donde se llama, porque la regla de lint no ve las acciones que llegan por props (AU-5).

## D11 — «Necesita tu atención» queda fuera

- **Decisión:** solo cambia la tarjeta «Agenda (Reservas)» del agente.
- **Por qué:** «Necesita tu atención» no tiene hoy ningún aviso de Reservas (`ATTENTION_REASONS` no los tiene). Añadirlos es otra cosa que la spec no pide.

## D12 — Los ajustes del partner exigen `If-Match`

- **Decisión:** `PATCH /settings` del partner exige la versión. Sin ella responde 428, como el resto de Negocio (`business.py`, `required_revision`). Si la versión no coincide, 412 `stale`.
- **Por qué:** en la lite la versión es opcional, y un partner y un cliente cambiando a la vez es justo el caso que la spec quiere cubrir (requisito 4.3).

## D13 — Desconectar es `DELETE /staff/{id}/calendar`

- **Decisión:** el partner desconecta con un `DELETE`, sin cuerpo. No hereda el `PUT` con `calendar_id: null` de la lite.
- **Por qué:** el partner no elige calendario (D6). Un `PUT` que solo acepta `null` sería una ruta con un valor válido y el resto prohibido.

## Lo que hay en el código (rama a 8c9be4f6)

**Rutas lite** (`api/console/lite/reservas.py`):
- El alcance es `lite_scope("reservas")`, con la persona del cliente.
- Ayudantes atados a la lite:
  - `_actor` y `_ficha_actor`;
  - `_idem` y `_remember`, con la clave `lite:idem:{tenant}:{kind}:{key}`;
  - `_calendar_audit`, con el actor `client:<correo>`;
  - `_return_url`, que vuelve a `/reservas` o a la página pública del proveedor `/connectors/oauth-callback`.
- Conectar (`POST /staff/{id}/calendar/connect`, `share`) llama a `calendar_sync.start_connection`. **Crea el enlace del proveedor en ese momento** y pone la fila en espera; la hora de vuelta atrás cuenta desde ahí. Por eso el enlace nuestro llama a `start_connection` al pulsar, no al crearse (D4).
- Desconectar es `PUT /staff/{id}/calendar` con `null`. Llama a `calendar_sync.disconnect` y audita `reservations.calendar_disconnected`. **La auditoría vive en la ruta, no en el servicio.**
- Archivar llama a `calendar_sync.disconnect` y audita.

**Rutas del partner:**
- `client_scope(*permisos)` saca el cliente de `ref` por la membresía, con 404 opaco, y fija la RLS.
- Los permisos: `clients:read` para dueño, admin, constructor y analista; `clients:write` para dueño, admin y constructor.
- `ConsolePrincipal.actor` es `console:<correo>`.
- **Ninguna ruta del partner toca hoy profesionales, ajustes ni calendarios.**
- Los servicios de Negocio (`business.py`) **ya aceptan `staff`**. La consola no lo envía: el `serviceBody` de `business/actions.ts` no tiene `staff`, y `services-section.tsx` no tiene dónde elegirlo.

**Enlaces de la 085** (`channel_signup_links`, migraciones 0160, 0191 y 0244):
- Sin RLS. Restricciones: `channel IN (whatsapp, instagram, messenger)` y `mode` por canal.
- El índice de un enlace vivo es solo por agente. Un enlace vivo por cliente y canal lo asegura el código (`mint_link`, que anula los anteriores).
- Las rutas públicas (`api/console/channel_signup.py`) piden la credencial de servicio, admiten 10 por minuto por token y bloquean el enlace con `FOR UPDATE`.
- **Choques con un destino nuevo:**
  - `link_info` cae a la configuración de WhatsApp para cualquier canal que no sea social;
  - `recent_links` no filtra por canal, así que la lista de enlaces de WhatsApp enseñaría los del calendario;
  - `connect/[kind]/[token]` da 404 a lo que no es Instagram o Messenger;
  - `client_ownership._live_signups` anula los enlaces vivos al mover un cliente de partner, y eso conviene que incluya los del calendario.
- **La última migración es `0250_client_partner_move`.**

**Consola:**
- Las piezas de `components/reservas/settings/*` **importan las acciones de la lite directamente**: no las reciben por props. Leen los datos de `useReservas()`. Hay que inyectarles las acciones (D10), y la página del partner tiene que darles el mismo contexto de datos.
- La página del enlace: `app/connect/[kind]/[token]/route.ts` pone la cookie (`path=/connect`, 1 h) y redirige con 303 a `/connect/[kind]`. Un segmento fijo `connect/calendar` gana al dinámico `[kind]`.
- La tarjeta del agente: `components/builder/agenda-model.ts` (`reasonLink`) da `null` a `no_staff` y `no_capacity` porque «lo completa el cliente».

**App móvil:** no llama a la conexión del calendario. La ruta sale en `apps/mobile/src/api/openapi.json` porque `export_openapi.py` exporta todo `/console/lite`. Al cambiar su esquema hay que regenerarlo (`export_openapi.py`, `pnpm --dir apps/mobile gen`) y pasar `verify.sh mobile`.

**Pruebas que ya existen y entran solas:** `test_console_scope.py` (las escrituras nuevas necesitan su cuerpo en `_minimal_body`), `test_087_console_sweep.py`, `test_088_move_console_sweep.py`, `test_lite_route_scope.py`, `integration/test_channel_signup_links.py` e `integration/reservas/test_calendario_por_profesional.py`.
