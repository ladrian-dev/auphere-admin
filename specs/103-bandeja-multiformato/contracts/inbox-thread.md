# Contrato: el hilo y la lista de la Bandeja (spec 103)

`GET /console/lite/inbox/conversations/{id}/thread` y la lista de conversaciones. **Solo se añaden campos.** Nada cambia de nombre ni de forma, para que la app 1.3.1 siga funcionando (5.2).

## `ThreadItemOut`: campos nuevos (todos opcionales)

| Campo | Tipo | Qué es |
|---|---|---|
| `format` | `"text" \| "image" \| "sticker" \| "audio" \| "video" \| "document" \| "location" \| "contacts" \| "interactive_reply" \| "order" \| "shared" \| "story" \| "edit" \| "delete" \| "unsupported" \| "template" \| "interactive" \| "reaction"` | El formato del mensaje. `kind` sigue siendo el tipo de **evento**. |
| `details` | objeto o `null` | Lo que se puede enseñar, según el formato (abajo). Nunca incluye el `raw` de lo no soportado ni el código de un OTP. |
| `quote` | `{ "text": str, "author": AuthorOut } \| { "missing": true } \| { "deleted": true } \| null` | El mensaje citado, solo de la misma conversación. Si está borrado, no se da su texto. |
| `reactions` | `[{ "emoji": str, "author": AuthorOut }]` | La última reacción de cada autor. Las quitadas no salen. |
| `no_reply_reason` | `"reaction" \| "edit" \| "delete" \| "closing" \| "unreadable_repeat" \| "human_takeover" \| null` | El motivo de la 102. |
| `edited` | `bool` | El mensaje se editó. |
| `deleted` | `bool` | El cliente lo borró. Es verdad con `deleted_at` **o** con `unsent`. `unsent` sigue saliendo como hoy. |

`text` sigue siendo un texto legible y sin marcas en todos los casos.

Las filas de reacción **siguen saliendo** como elementos propios, con `format="reaction"` y un `text` legible, para que la 1.3.1 no pierda nada. Además salen dentro de `reactions` del mensaje al que apuntan. La consola y la 1.4.0 no pintan las filas `reaction` como burbuja.

### `media`: campos nuevos

| Campo | Tipo | Qué es |
|---|---|---|
| `mime` | `str \| null` | El tipo del archivo. |
| `size_bytes` | `int \| null` | El tamaño del archivo. |
| `stored` | `bool` | Hay archivo guardado. Con `false`, el cliente enseña «No se pudo descargar el archivo» sin pedirlo. |

### `details` según `format`

| `format` | Forma |
|---|---|
| `location` | `{name?, address?, map_url}`. `map_url` se construye con las coordenadas validadas. |
| `contacts` | `{contacts: [{name, phones: [str]}]}` |
| `interactive_reply` | `{title}` |
| `order` | `{items: [{product_id, quantity, price?, currency?}], total?}` |
| `shared`, `story` | `{url?}`, solo `http(s)` |
| `interactive` | `{body, header?, footer?, options: [str], cta?: {text, url}}`, del agente |
| `template` | `{name, values: [{name?, value}]}`. Un OTP da `values: []`. |
| `unsupported` | `{what}`: el nombre de lo que es, en palabras. |

## `LastMessageOut`: campos nuevos

- `format`.
- `preview` pasa a ser el resumen de `MessageView`. Hoy es el contenido cortado a 140 caracteres, con marcas.

## Archivos: `GET /console/lite/inbox/messages/{id}/media`

- Con `Range: bytes=a-b`, la respuesta es `206` con `Content-Range`, `Accept-Ranges: bytes` y `Content-Length`.
- Sin `Range`, la respuesta es `200`, como hoy.
- Las cabeceras de seguridad (`nosniff` y `CSP: sandbox`) no cambian.
