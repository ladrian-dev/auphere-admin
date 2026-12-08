# Contrato — forma de una línea de log (spec 096)

Lo que leerán los monitores de la spec A3 y, hasta entonces, CloudWatch. Vale
para todo proceso de las imágenes `api` y `worker`, en staging y prod (JSON). En
local (`environment = dev`) el renderizador es el de consola y los campos son
los mismos.

## 1. Campos de toda línea

| Campo | Tipo | Siempre | Qué es |
|---|---|---|---|
| `event` | texto | sí | Nombre del evento, `dominio.accion` en minúsculas |
| `level` | texto | sí | `debug`, `info`, `warning`, `error`, `critical` |
| `timestamp` | texto ISO-8601 UTC | sí | |
| `version` | texto | sí | Commit de la imagen (`NEXUS_GIT_SHA`); `unknown` sin él (criterio 5.1–5.2) |
| `tenant_id` | UUID | cuando hay negocio | Del contexto (turno, tarea de fondo, petición resuelta) o explícito (criterio 2.1–2.3) |
| `channel_id` | UUID | cuando hay canal | Ídem |
| `request_id` | texto | en peticiones HTTP | Del middleware de la API |
| `logger` | texto | solo en líneas de `logging` estándar | Nombre del logger de origen (`uvicorn.error`, `sqlalchemy.engine`…) |

## 2. El objeto `error`

Aparece cuando la línea lleva una excepción o un argumento `error`. Anidado,
nunca con claves con punto.

| Campo | Tipo | Qué es |
|---|---|---|
| `error.kind` | texto | Nombre cualificado del tipo de excepción; sin excepción, el argumento `error_kind`, o el nombre del evento |
| `error.message` | texto | `str(exc)` con el Requisito 1 aplicado; **vacío** dentro de una zona sin texto; con un **error de Postgres que puede repetir la fila** en la cadena, solo lo que el driver da con nombre: su tipo, `sqlstate`, restricción, tabla y columna |
| `error.stack` | texto | Traza completa con el Requisito 1 aplicado; vacía si no hubo excepción viva; **solo marcos y tipos** dentro de una zona sin texto o con ese error de Postgres en la cadena |
| `error.code` | texto | El argumento `error_code`: código del proveedor (Meta, OpenAI, Anthropic, Stripe) o uno propio |

**Zona sin texto** (criterio 4.4): mientras se ejecuta una herramienta, se
validan sus argumentos o se llama a un modelo. Se abre con un gestor de contexto
y la marca vive en una variable de contexto, así que alcanza a cualquier módulo
que registre un error dentro.

Al salir de la zona, la excepción que la atraviesa queda marcada, y cualquier
log posterior que registre esa excepción **o una que la encadene** la trata
igual, aunque ya esté fuera.

Cómo se pasa un error desde el código:

| Argumento | Para qué |
|---|---|
| `error=exc` | La excepción. Nunca `str(exc)`, `repr(exc)` ni un f-string con ella: una prueba lo barre |
| `error_kind="Timeout"` | Solo el tipo, sin mensaje (lo que hoy hace `error=type(exc).__name__`) |
| `error="texto"` | Un error sin excepción |
| `error_code="131026"` | Un código del proveedor o propio |

Ninguna línea lleva ya el campo `exception` que escribía `format_exc_info`.

**Errores de Postgres** (enmienda del 2026-12-08). `hide_parameters` oculta los
parámetros, pero el valor rechazado vuelve en el texto de la excepción por
otros caminos: Postgres lo repite en `DETAIL` (`Key (phone)=(…) already
exists`, `Failing row contains (…)`) o en la primera línea (`invalid input
syntax for type uuid: "…"`), y asyncpg lo cita si no puede codificar un
argumento (`invalid input for query argument $1: '…'`). Por eso, si algo de la
cadena trae un `sqlstate`, se resume como arriba. Se exceptúan las clases que
no repiten datos y se leen tal cual: conexión (08), autorización (28, el filtro
`password authentication failed` de R8), transacción (40), recursos (53),
operador (57) y sistema (58). La misma excepción en otro campo sale como su
tipo.

## 3. `http.request` (solo la API)

| Campo | Tipo | Qué es |
|---|---|---|
| `http.method` | texto | `GET`, `POST`… |
| `http.route` | texto | Plantilla de la ruta (`/v2/conversations/{conversation_id}`); `unmatched` si no casó ninguna |
| `http.status_code` | entero | 500 si la petición acabó en una excepción no controlada |
| `duration_ms` | número | Desde que entra en el middleware hasta que sale la respuesta |

Nunca lleva la ruta concreta, la cadena de consulta, cabeceras ni cuerpo (ni
heredados del contexto). Las rutas `/health` y las que cuelgan de ella no
escriben `http.request` cuando responden con estado < 400.

## 4. El seudónimo

`p_` seguido de 16 caracteres hexadecimales en minúscula:
`HMAC-SHA256(NEXUS_LOG_PSEUDONYM_KEY, identificador normalizado)[:16]`.

- Teléfono: se normaliza a solo dígitos (sin `+`, espacios ni guiones).
- BSUID de WhatsApp (`ES.100000000000000001`), identificador de Instagram,
  Messenger o TikTok, `wamid`: tal cual.

Dónde aparece:

1. En los campos que llevan el identificador del cliente final, por nombre
   (lista cerrada en `data-model.md` §1). El valor entero se sustituye.
2. En `thread_id` y en cualquier texto que contenga uno: lo que va detrás de
   `:user:` hasta el final del identificador se sustituye; el resto queda igual.
3. En cualquier texto (también dentro de `error.message`, `error.stack`, listas
   y diccionarios anidados): toda secuencia de 8 a 20 dígitos, con `+` o un
   prefijo de país de BSUID (`ES.`) delante o sin nada, que no esté pegada a
   una letra, otro dígito, `-` ni `_`. La entrada del HMAC son solo los
   dígitos; con prefijo de BSUID, el BSUID entero, para que dé el mismo
   seudónimo que en un campo.
4. En cualquier texto: todo `wamid.` seguido de base64 (el identificador de un
   mensaje de WhatsApp lleva dentro el número del cliente). El identificador
   entero es la entrada del HMAC.

Antes de todo esto, un `Decimal` pasa a número (`float`), y cualquier valor
que no sea texto, número, booleano, nulo, lista o diccionario (una excepción, un modelo de Pydantic, un UUID) se
convierte a texto, para que la red lo vea.

Quedan fuera de la red de los puntos 3 y 4 los valores numéricos, `Decimal`
incluido (no se convierten a texto) y los campos de la lista de exentos (`data-model.md` §2).
