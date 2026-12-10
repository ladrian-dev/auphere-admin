# Modelo de datos: spec 102

Migración `0254_messages_kind_and_reasons` (revisa `0253_retire_send_location`). Si al fusionar `main` aparece otra cabeza, se renumera antes de fusionar.

## `messages`

Esta tabla ya existe, está particionada por `created_at` y lleva RLS por `tenant_id`.

| Columna | Tipo | Nulo | Qué es |
|---|---|---|---|
| `kind` | `varchar(20)` | sí | Tipo del mensaje **entrante**, de la lista `ck_messages_kind`. Es nulo en las filas antiguas y en las salientes, que se describen por `template_payload`, `interactive_payload` y `media_kind`. |
| `details` | `jsonb` | sí | Datos estructurados del tipo (abajo). En una saliente solo lleva `{"notice": "unreadable"}`. |
| `edited_at` | `timestamptz` | sí | Última edición aplicada. |
| `previous_content` | `text` | sí | El texto anterior a la última edición (decisión 3 sin Luis). |
| `deleted_at` | `timestamptz` | sí | El cliente borró el mensaje. Se vacían `content`, `details`, `previous_content` y los `media_*`. |
| `no_reply_reason` | `varchar(40)` | sí | Por qué este entrante no tuvo respuesta del agente, de la lista `ck_messages_no_reply_reason`. |

**`ck_messages_kind`**: `kind IS NULL OR kind IN (…)`, con estos valores:

- `text`, `image`, `sticker`, `audio`, `video`, `document`, `location`, `contacts`
- `reaction`, `interactive_reply`, `edit`, `delete`, `order`, `shared`, `story`, `unsupported`

**`ck_messages_no_reply_reason`**: `no_reply_reason IS NULL OR no_reply_reason IN (…)`, con estos valores:

- `reaction`, `edit`, `delete`, `closing`, `unreadable_repeat`, `human_takeover`, `paused`

Cada código y el motivo que nombra la spec (9.1):

| Código | Motivo en la spec |
|---|---|
| `reaction` | reacción |
| `edit` | edición |
| `delete` | borrado |
| `closing` | cierre |
| `unreadable_repeat` | ilegible repetido |
| `human_takeover` | persona al mando |
| `paused` | agente, canal o cliente en pausa (6.1) |

**Espejo en Python:** `MessageKind` y `NO_REPLY_REASONS` en `db/models/conversation.py`. Una prueba compara los dos con la restricción.

**`skipped_reason` no cambia** (`opted_out`, `not_admin`). Significa «no entró en ningún turno», y la Bandeja oculta los de audiencia.

### `details` según `kind`

| `kind` | Forma |
|---|---|
| `location` | `{"lat": float, "lon": float, "name": str?, "address": str?}`, tal como llega. Las coordenadas se validan como números en rango. Si una no es válida, el mensaje pasa a `unsupported`. |
| `contacts` | `{"contacts": [{"name": str, "phones": [str]}]}`, hasta 10 contactos y 5 teléfonos por contacto. |
| `interactive_reply` | `{"reply_id": str, "title": str, "source": "button" \| "list" \| "template_button" \| "quick_reply" \| "postback"}`. |
| `order` | `{"catalog_id": str?, "items": [{"product_id": str, "quantity": int, "price": str?, "currency": str?}]}`. |
| `shared` | `{"url": str?, "platform_type": str}`: publicación, reel o enlace compartido. La URL se guarda y no se abre. |
| `story` | `{"url": str?, "relation": "mention" \| "reply"}`. El archivo, si lo hay, va por `media_*`. |
| `edit` | `{"target_provider_id": str?, "has_target": bool}`. Cuando el original existe, el cambio queda aplicado en él. |
| `delete` | `{"target_provider_id": str?, "has_target": bool}`. |
| `reaction` | `{"opens_turn": bool}`. El emoji y el destino siguen en sus columnas. |
| `unsupported` | `{"platform_type": str, "subtype": str?, "raw": str}`. `raw` es el JSON original, cortado a 8 KB. **Nunca va a los registros.** |
| `text`, `image`, `sticker`, `audio`, `video`, `document` | `null`. El archivo va por `media_*` y la cita por `context_message_id`. |

## `conversations`

| Columna | Tipo | Nulo | Qué es |
|---|---|---|---|
| `discard_streak` | `smallint` | no, `DEFAULT 0` | Borradores descartados seguidos. Se pone a cero al guardar una respuesta o al callar. |

## `turn_effects`

Sin cambio de esquema. La fila `{turn}:turn` gana el estado `discarded` en su resultado, con `reason`:

- `new_message`
- `edit`
- `delete`

## `platform_settings`

Sin cambio de esquema. Clave nueva `agent_silence_mode`, con valor `{"mode": "off" | "shadow" | "on"}`. Si falta, vale `off`.

## Quién vacía qué

| Función | Qué vacía |
|---|---|
| `meta_social_retention.erase_customer_in_channel` | Además de lo de hoy: `details`, `previous_content` y `edited_at`. |
| Borrado del cliente (`_mark_unsent` y el nuevo borrado de WhatsApp) | `content`, `details`, `previous_content` y los `media_*`. Pone `deleted_at`. Sigue escribiendo `{"unsent": true}` mientras quede código viejo. |
