# Contrato: Reservas del cliente desde la consola del partner

Todas cuelgan de `/console/clients/{ref}/reservas` y usan `client_scope`: el cliente sale de `ref` por la membresía del partner, con el 404 opaco de siempre, y la RLS se fija en la misma transacción.
- **Lectura:** `clients:read`.
- **Escritura:** `clients:write`. El analista recibe 403.
- **Actor de auditoría:** `console:<correo>`.
- **Esquemas:** son los de la lite (`lite/reservas_schemas.py`) salvo donde se dice. Ninguno devuelve `tenant_id`, la identidad del proveedor ni datos de clientes finales.
- **Errores comunes:**
  - 409 `not_configured`: Reservas apagado;
  - 409 `wrong_mode`: la ruta es de otro modo;
  - 404: un profesional, bloqueo o enlace de otro cliente, igual que uno inventado.

## Ajustes

### `GET /settings`
- **200** `SettingsOut`, el mismo de la lite, con `version`.

### `PATCH /settings`
- **Cabecera** `If-Match: <version>`, obligatoria. Sin ella, 428; si no es un número, 400.
- **Cuerpo:** `SettingsPatchIn`, el de la lite. `mode` y `capacity_kind` están prohibidos (422).
- **200** `SettingsOut`, con la versión nueva.
- **412** `{code: "stale", version}`: alguien lo cambió.
- **422:** el campo fuera de rango (043, 2.7).

## Equipo (modo servicios)

- **`GET /staff`:** 200, `{items: list[StaffOut]}` (`StaffListOut`, como la lite; ajuste a lo implementado, 2026-12-09). El calendario de cada uno lleva su estado, la cuenta y el enlace vivo, si lo hay: `{expires_at, created_by}`.
- **`POST /staff`:**
  - Cabecera `Idempotency-Key`, opcional. Con la misma clave, la misma respuesta.
  - Cuerpo: `StaffIn`.
  - 201, `StaffOut`.
- **`PATCH /staff/{id}`:** 200, `StaffOut`.
- **`POST /staff/{id}/archive`:**
  - 204 (como la lite): desconecta y revoca el calendario y anula el enlace vivo.
  - 409 `{code: "live_reservations", count}`.

## Calendario de un profesional

### `POST /staff/{id}/calendar/link`
- **Cuerpo:** vacío.
- **201** `{url, expires_at}`. La dirección es `{console}/connect/calendar/{token}` y se enseña una sola vez.
- **409** `calendar_already_connected`: la fila está `connected`, una conexión que funciona. Primero se desconecta. Con `none`, `pending`, `needs_calendar`, `needs_reauth` o `error` sí se crea.
- **409** `calendar_disconnecting`: se está desconectando.
- **409** `calendar_unavailable`: el proveedor no está configurado.
- **Efecto:** anula el enlace vivo anterior de ese profesional.

### `DELETE /staff/{id}/calendar/link`
- **204:** anula el enlace vivo. Si no hay ninguno, también 204.

### `DELETE /staff/{id}/calendar`
- **204:** el mismo efecto que el `PUT` con `null` de la lite (043, 12.8). Audita `reservations.calendar_disconnected`.
- **404:** el profesional no tiene calendario.

### `POST /staff/{id}/calendar/refresh`
- La de la lite, con su freno de 5 s. La clave pasa a `reservas:calendar:refresh:{tenant}:{staff}`.

**No hay** `GET /staff/{id}/calendars` ni `PUT /staff/{id}/calendar` para el partner (spec 9.3 y 11.3).

## Modo mesas

- **`GET /blocks`:** 200.
- **`POST /blocks`:** cabecera `Idempotency-Key`; 201.
- **`POST /blocks/{id}/remove`:** 204 (como la lite).

Son las de la lite. Capacidad, turnos y la regla de liberar van por `PATCH /settings`.

## Plantillas

- **`GET /templates`:** 200, la vista de la lite: el estado de las plantillas de Reservas, y solo esas.

## Servicios (ya existen, en `business.py`)

`POST /console/clients/{ref}/business/services` y `PATCH …/services/{id}` ya aceptan `staff: "all" | list[UUID]`. No cambian:
- un profesional archivado o de otro cliente da 422;
- la respuesta trae `staff` y `warnings` (`no_staff`, `does_not_fit`).

Lo que cambia es la consola, que ahora lo envía.

## Ruta de la lite que cambia

### `POST /console/lite/reservas/staff/{id}/calendar/link` (nueva)
- Igual que la del partner, con la persona del cliente y el actor `client:<correo>`.

### `POST /console/lite/reservas/staff/{id}/calendar/connect` (existe)
- Con `share: true` responde 422 `use_calendar_link`: el enlace para mandar es el de arriba.
- Sin `share`, sigue igual: «Ir a Google» desde la consola del cliente.

Las dos cambian `apps/mobile/src/api/openapi.json`: hay que regenerarlo.
