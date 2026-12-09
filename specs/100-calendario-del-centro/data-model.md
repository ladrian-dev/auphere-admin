# Modelo de datos: el calendario del centro

Migración `0252_center_calendar`, sobre `0251_calendar_signup_links`.

**RLS:** las dos tablas nuevas siguen a `reservation_staff_calendars` (0174). Las dos llevan:
- `ENABLE` y `FORCE ROW LEVEL SECURITY`;
- la política `<tabla>_tenant_isolation`, con `USING` y `WITH CHECK` sobre `NULLIF(current_setting('app.tenant_id', true), '')::uuid`;
- `GRANT SELECT, INSERT, UPDATE, DELETE … TO nexus_app`.

Las dos se leen y se escriben con SQL directo, como las del calendario de los profesionales, sin modelo ORM.

## `reservation_center_calendar` — la conexión del centro

Una fila por cliente como mucho.

| Columna | Tipo | Reglas |
|---|---|---|
| `tenant_id` | `uuid` | Clave primaria. Clave ajena a `tenants (id) ON DELETE CASCADE`. |
| `calendar_id` | `varchar(255)` | Nulo hasta que se elige. Lo vigila el disparador de exclusividad. |
| `calendar_name` | `varchar(255)` | Solo lo ve el cliente (097, 11.3). |
| `connection_id` | `varchar(255)` | La conexión del proveedor. Nunca sale por la API. |
| `connection_user_id` | `varchar(255)` | `tenant_<slug>_center`. Nunca sale por la API. |
| `connection_status` | `varchar(16)` | CHECK: `pending`, `connected`, `needs_reauth` o `disconnecting`. Es el vocabulario de 0228. |
| `status_since` | `timestamptz` | Desde cuándo está en ese estado. Sirve para la hora de 12.9. |
| `account_label` | `varchar(255)` | La cuenta: el id del calendario principal, que es su correo. |
| `previous_connection_id`, `previous_user_id` | `varchar(255)` | La conexión que funcionaba mientras se autoriza otra (rota, 4.4). |
| `connection_started_by` | `text` | `link:<id>`, `client:<correo>` o `console:<correo>` (097, T045). |
| `last_error` | `varchar(200)` | Código del último fallo: `auth`, `calendar_gone`, `write`, `slow` o nulo. |
| `last_sync_at` | `timestamptz` | La última pasada del centro que terminó sin error. |
| `created_at` | `timestamptz` | |

Son los nombres y tipos de `reservation_staff_calendars` (0174 y 0228), para que el código que lee una fila sirva para las dos.

**Estados en pantalla** (9.1), derivados de esta fila y del enlace vivo:

| Estado | Cuándo |
|---|---|
| sin conectar | No hay fila, o la fila está en `disconnecting`. |
| enlace enviado | Hay un enlace vivo del centro y ninguna fila que funcione. |
| esperando la autorización | La fila está en `pending`, dentro de su hora. |
| elegir calendario | La fila está en `connected` sin `calendar_id`. |
| conectado | La fila está en `connected`, con `calendar_id` y sin `last_error`. |
| permiso perdido | La fila está en `needs_reauth`, o `last_error = 'auth'`. |
| error | Cualquier otro `last_error`, como `calendar_gone` o `write`. |

**Transiciones:** son las de `reservation_staff_calendars`.
- **El enlace** lleva a `pending`.
- **De `pending`:**
  - a `connected` sin calendario cuando la autorización está activa. El centro no elige solo (D9).
  - al estado anterior, si la autorización no se completa en una hora (12.9).
- **De `connected`:**
  - a `needs_reauth` si se pierde el permiso;
  - a `disconnecting` al desconectar.
- **De `disconnecting`:** la fila se borra cuando la pasada quita los eventos y revoca.

## `reservation_center_events` — dónde está el evento de cada reserva

| Columna | Tipo | Reglas |
|---|---|---|
| `tenant_id` | `uuid` | Clave ajena a `tenants(id) ON DELETE CASCADE`, como las demás tablas por cliente (barrido de `test_22_tenant_delete_leaves_nothing.py`). |
| `reservation_id` | `uuid` | Clave primaria `(tenant_id, reservation_id)`. Clave ajena compuesta a `reservations (tenant_id, id) ON DELETE CASCADE`. |
| `calendar_id` | `text` | El calendario donde se escribió. Si no es el del centro, hay que moverlo (6.5). |
| `event_id` | `text` | El id de Google, o `UNKNOWN_EVENT` si el proveedor no lo devolvió. |
| `fingerprint` | `char(32)` | La huella de `(calendar_id, inicio, fin, título)`. No guarda el texto. |
| `written_at` | `timestamptz` | |

**Reglas:**
- Se escribe y se borra **solo en `_own_tx`** (D2), nunca en la transacción de la pasada.
- Una reserva tiene evento en el centro si y solo si tiene fila aquí.
- La pasada compara cada fila con lo que toca:
  - **reserva viva en la ventana, con la misma huella:** nada.
  - **reserva viva, con otra huella u otro calendario:** borrar y volver a escribir.
  - **reserva que ya no está viva, o fuera de la ventana por delante:** borrar el evento y la fila.
  - **centro en `disconnecting`:** borrar los eventos de reservas por venir y las filas. Las de citas pasadas solo pierden la fila.

## Exclusividad de calendario (6.1)

- **La función** `reservation_calendar_owner_check()` es `plpgsql` con `SECURITY INVOKER` y corre bajo la RLS del llamante. Hace esto:
  1. toma `pg_advisory_xact_lock(hashtextextended(NEW.tenant_id::text || '|' || NEW.calendar_id, 0))`;
  2. si `NEW.calendar_id` no es nulo y la otra tabla tiene esa fila en ese cliente, lanza `unique_violation` con `CONSTRAINT = 'uq_reservation_calendar_owner'`.
- **Los disparadores** van en `reservation_staff_calendars` y en `reservation_center_calendar`:
  - `BEFORE INSERT`, cuando `NEW.calendar_id IS NOT NULL`;
  - `BEFORE UPDATE OF calendar_id`, `WHEN (NEW.calendar_id IS DISTINCT FROM OLD.calendar_id AND NEW.calendar_id IS NOT NULL)`.

  Así, un `UPDATE` de la pasada que no cambia el calendario no toma el candado.
- **Se ignora el lado que se está desconectando:** una fila en `disconnecting` no cuenta, igual que en `uq_staff_calendars_calendar` (0228).
- **En el código:** la violación llega como `IntegrityError`, y los caminos que ya hay la atrapan dentro de un `begin_nested()`:
  - `_activated`, en `calendar_sync.py:909`;
  - elegir, en `calendar_sync.py:1037`.

  El centro usa el mismo patrón, así que un choque no aborta la transacción de la pasada.
- **Dentro de la tabla de los profesionales** sigue valiendo el índice `uq_staff_calendars_calendar`.

## `channel_signup_links` — canal nuevo `calendar_center`

| Cambio | Detalle |
|---|---|
| CHECK de canal | Añade `calendar_center`. |
| CHECK de modo por canal | Añade `(channel = 'calendar_center' AND mode = 'google_calendar')`. |
| CHECK nuevo `ck_channel_signup_links_center` | `channel <> 'calendar_center' OR (staff_id IS NULL AND agent_id IS NULL)`. |
| Índice `uq_channel_signup_links_one_live_center` | Único `(tenant_id) WHERE channel = 'calendar_center' AND consumed_at IS NULL AND revoked_at IS NULL`. |

`ck_channel_signup_links_calendar_staff` (0251) no cambia. La tabla sigue sin RLS, a propósito (097): todo lo que se hace con un enlace corre bajo `tenant_scoped_session` del cliente del enlace.

## Vocabulario de auditoría

Siete acciones en `console_audit_vocabulary`, con categoría `reservations`, severidad `info` y texto en español y en inglés:

- `reservations.center_calendar_link_created`
- `reservations.center_calendar_link_revoked`
- `reservations.center_calendar_link_used`
- `reservations.center_calendar_link_closed` (se conectó por otra vía y el enlace pendiente deja de servir, como `calendar_link_closed` de la 097)
- `reservations.center_calendar_connected`
- `reservations.center_calendar_chosen`
- `reservations.center_calendar_disconnected`

## Lo que no cambia

- `reservations` no recibe columnas.
- `reservation_staff_calendars` no recibe columnas: solo el disparador.
- `reservation_busy` no cambia: el centro no escribe ocupado (3.5).
