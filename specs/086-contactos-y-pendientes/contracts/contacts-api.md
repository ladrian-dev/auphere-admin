# Contratos: spec 086

Todo va por la superficie `0`, con las sesiones y permisos de siempre. Los esquemas de la consola del cliente (`/console/lite`) entran en el OpenAPI de la app. Al cambiarlos hay que regenerarlo (`apps/api/scripts/export_openapi.py` y `pnpm gen`; `verify.sh mobile` lo comprueba).

## 1. Buscar contactos: `GET /console/lite/contacts`

**Quién:** una persona del cliente con el módulo de Bandeja (`lite_scope("inbox")`). Un partner, o alguien sin Bandeja, recibe `403`, como el resto de la Bandeja.

| Parámetro | Tipo | Qué hace |
|---|---|---|
| `q` | texto, de 2 a 80 caracteres; **opcional** | Busca en el nombre, el @usuario, el teléfono y el identificador (este último solo si tiene forma de teléfono). Si es un teléfono, compara sus formas (R2). **Sin `q`, devuelve los de actividad más reciente** (lo pide el barrido de rutas de la consola del cliente, que espera un 200; sirve también a la futura lista de Contactos). |
| `limit` | entero, de 1 a 20; por defecto 8 | Cuántos devuelve. |

**200:**

```json
{
  "items": [
    {
      "id": "uuid",
      "name": "Gali",
      "phone": "34600111222",
      "username": "gali.ok",
      "channels": ["instagram"],
      "last_activity_at": "2026-11-28T18:02:00Z",
      "has_avatar": true
    }
  ]
}
```

- Primero los de actividad más reciente; los que no tienen ninguna conversación van al final.
- `phone` es el teléfono de WhatsApp al que se le puede escribir (R3); puede ser `null`, igual que `username`.
- `name` nunca es `null`: si no hay nombre, sale el teléfono con `+`, el @usuario o el identificador.
- `channels` es una lista y puede venir vacía. Con la vinculación por teléfono (R4) un contacto ya puede tener dos canales.

**422:** `q` demasiado corto o demasiado largo.

## 2. La ficha de un contacto: `GET /console/lite/contacts/{contact_id}`

El parámetro se llama `contact_id`: el barrido de rutas prohíbe `customer_id` en la dirección.

Mismo permiso. Responde `200` con un `ContactSummary`, o `404` si no existe o no es del cliente; la respuesta es la misma en los dos casos.

## 3. Crear con un contacto elegido (cambian rutas que ya existen)

### `POST /console/lite/reservas/bookings`

`NewBookingIn.contact` gana `customer_id`, opcional:

```json
{ "contact": { "name": "Gali", "phone": "+34600111222", "customer_id": "uuid" } }
```

### `POST /console/lite/reservas/waitlist`

`WaitlistIn` gana `customer_id`, opcional.

### `POST /console/lite/reservas/walkins`

`WalkinIn` gana `customer_id` y `phone`, los dos opcionales.

### Reglas comunes

| Caso | Respuesta |
|---|---|
| Hay `customer_id` y quien llama no tiene el módulo de Bandeja | `403` |
| El `customer_id` no existe o es de otro cliente | `404 {"detail": {"code": "contact_not_found"}}`, igual en los dos casos, sin crear nada |
| El contacto no tiene teléfono y no se escribe uno (cita o lista de espera) | `422 {"detail": {"code": "phone_required"}}` |
| Se escribe un teléfono y el contacto no tenía | Se guarda en el contacto, salvo que sea de otro |
| El teléfono escrito ya es de otro contacto | `201`, la cita va al elegido con ese teléfono en la cita, y la respuesta lleva `"phone_kept_on_booking": true` |
| Sin `customer_id` | Como hoy: el contacto sale del teléfono, con la regla única (R1); sin teléfono, la cita queda sin contacto |

Las respuestas de cita y de entrada ganan `phone_kept_on_booking: bool`, que por defecto es `false`.

## 4. El detalle de la Bandeja: `GET /console/lite/inbox/…`

El `contact` de la conversación (`ContactDetailOut`) gana:
- `customer_id` (uuid);
- `can_book` (bool): `true` si quien mira tiene Reservas.

«Crear cita» enlaza a `/reservas?new=1&contact={customer_id}`.

## 5. Los clientes en Consumo: `GET /console/usage/clients` (UI-5)

**Quién:** `usage:read`, que tienen owner, admin, builder, analyst y billing.

**200:** `{"items": [{"ref": "barberia-cultor", "name": "Barbería Cultor"}]}`. Son todos los clientes del partner, ordenados por nombre. No devuelve nada que el resumen de dinero no dé ya a quien tiene `usage:read`.

## 6. La herramienta del agente `reservas.create` (cambia)

`CreateInput` gana `phone`, opcional. Es el teléfono **del cliente del turno**; nunca identifica a otro contacto.

| Caso | Lo que devuelve al modelo |
|---|---|
| El contacto no tiene teléfono al que escribir (R3) y no viene `phone` | No reserva; da el código `phone_required` y un texto para que pida el teléfono |
| Viene `phone`, nadie lo tiene y el contacto no tenía | Reserva y guarda el teléfono en el contacto del turno |
| Viene `phone` y es de otro contacto | Reserva con el teléfono en la cita y no lo guarda en el contacto. **La respuesta es idéntica a la del caso anterior**: no hay oráculo |
| El contacto ya tiene teléfono | Como hoy; un `phone` distinto va solo a la cita |

El contacto sigue saliendo del contexto del turno (`current_customer_or_refuse`, garantía 8).
