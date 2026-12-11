# Contrato: el hilo y la lista de la Bandeja (spec 103)

`GET /console/lite/inbox/conversations/{id}/thread` y la lista de conversaciones. **Solo se añaden campos.** Nada cambia de nombre ni de forma, para que la app 1.3.1 siga funcionando (5.2).

## `ThreadItemOut`: campos nuevos (todos opcionales)

| Campo | Tipo | Qué es |
|---|---|---|
| `format` | `"text" \| "image" \| "sticker" \| "audio" \| "video" \| "document" \| "location" \| "contacts" \| "interactive_reply" \| "order" \| "shared" \| "story" \| "edit" \| "delete" \| "unsupported" \| "template" \| "interactive" \| "reaction"` | El formato del mensaje. `kind` sigue siendo el tipo de **evento**. |
| `details` | objeto o `null` | Lo que se puede enseñar, según el formato (abajo). Nunca incluye el `raw` de lo no soportado ni el código de un OTP. |
| `quote` | `{ "text": str, "author": AuthorOut } \| { "missing": true } \| { "deleted": true } \| null` | El mensaje citado, solo de la misma conversación. Si está borrado, no se da su texto. |
| `reactions` | `[{ "emoji": str, "author": AuthorOut }]` | La última reacción de cada autor. Las quitadas no salen. |
| `no_reply_reason` | `"reaction" \| "edit" \| "delete" \| "closing" \| "unreadable_repeat" \| "human_takeover" \| "paused" \| null` | El motivo de la 102 (`paused`: el silencio del agente, 102, 6.2). Uno que la API no conoce sale `null`. |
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

#### La historia sin copia (6.1, D8)

Una historia (`format="story"`) que traía una foto o un vídeo y se quedó sin copia trae igualmente `media`:

- `kind="document"`, `stored=false`, y `mime`, `size_bytes` y `filename` a `null`.
- Pasa cuando la descarga falló, cuando no cabía, y en las historias guardadas antes de la 103.

Sin archivo no se sabe si era una foto o un vídeo, y por eso:

- `kind` es `document`, el tipo que ya da un mime desconocido (`_story_media_kind`). De los cuatro que conoce la 1.3.1, es el único que pinta sin pedir nada al abrir el hilo. Un valor nuevo le haría decir «undefined».
- La consola y la 1.4.0 **no deciden por `kind`**, sino por `format="story"` con `stored=false`. Enseñan «No se pudo descargar el archivo» con el nombre neutro «Archivo» (`inbox.row.media`), sin reproductor y sin enlace al archivo. La tarjeta de la historia y el texto del cliente siguen igual.

La marca es `details.url`, sin migración. Hubo archivo si es `https`, sin usuario y de un host de Meta: es la misma regla con la que el adaptador ofrece la copia (`_story_media`). Una URL de fuera nunca se intentó y da `media: null`. Un borrado o la retención vacían `details` y también dan `media: null`.

El esquema no cambia, porque `kind` ya es `str`.

### `details` según `format`

| `format` | Forma |
|---|---|
| `location` | `{name?, address?, map_url}`. `map_url` se construye con las coordenadas validadas. |
| `contacts` | `{contacts: [{name, phones: [str]}]}` |
| `interactive_reply` | `{title}` |
| `order` | `{items: [{product_id, quantity, price?, currency?}], total?, note?}`. `note` es la nota que el cliente escribió con el carrito, también en `text`. |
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
