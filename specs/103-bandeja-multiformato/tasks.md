---

description: "Tareas de la spec 103: la Bandeja muestra cada formato"
---

# Tareas: la Bandeja muestra cada formato

**Entrada**: `specs/103-bandeja-multiformato/` (spec enmendada el 2026-12-10), con research, plan y contracts.

**Depende de**: la Fase 2 de la 102 (columnas y tipos) y su T018 (ediciones y borrados).

**Pruebas**: son obligatorias. Cada bloque se escribe y se ve en rojo antes de implementar.

## Reglas de este repo *(constitución)*

- Cada tarea cita sus requisitos (`_Requisitos: N.m_`) y se anota al entregarla.
- **Aislamiento**: el barrido de `test_console_scope.py` y T008. Si uno está en rojo, no se fusiona.
- **Base propia para pytest**: `nexus_test_102`, la misma de la rama, y nunca dos suites a la vez.
- **Consola**: toda llamada del navegador va por `settleAction`. Textos en español y en inglés, sin punto y coma. Nada de colores ni espacios fuera de los tokens de `@nexus/ui`.
- **Móvil**:
  - en RNTL 14, `fireEvent` lleva `await`;
  - si cambia la API o los textos, se regenera: `export_openapi.py`, `pnpm gen` y `verify.sh mobile`;
  - antes de compilar en nativo, se mide el disco;
  - Android se compila solo para arm64.

**Rutas**: `api/` = `apps/api/src/nexus_api/`, `console/` = `apps/console/src/`, `mobile/` = `apps/mobile/`.

---

## Fase 1: API (P1)

### Pruebas (en rojo primero)

- [x] **T001** `apps/api/tests/unit/test_103_message_view.py`.
  - Con `kind` y `details`, cada formato da su `format`, un `readable` sin corchetes, sus `details` y un `preview`. Hay un caso por cada formato de la lista.
  - Lo no soportado da su nombre en palabras.
  - Un OTP no enseña el código.
  - Un archivo del agente cuyo contenido es solo una marca (`[image]`) da `readable` vacío.
  - _Requisitos: 1.1, 1.2, 2.2, 2.3_
  - Entregado: sin commit, 2026-12-11.
  - Decisión: `MessageView` gana `notice` (el texto del aviso al teléfono) y `label` (el nombre del formato), y `deleted`. Un audio no da duración: no se guarda.
- [x] **T002** `…::test_legacy_markers`. Cada marca de la lista R12 da el mismo resultado, sin columnas:
  - las entrantes y las salientes;
  - `[PEDIDO_WHATSAPP]`;
  - `[borrado]`;
  - `[mensaje]`.
  - _Requisitos: 5.1_
  - Entregado: sin commit, 2026-12-11.
- [x] **T003** `apps/api/tests/unit/test_lite_inbox_thread.py` (ampliar).
  - Campos nuevos: `format`, `details`, `quote`, `reactions`, `no_reply_reason`, `edited`, `deleted` y `media.{mime,size_bytes,stored}`.
  - `text` y los campos de hoy no cambian.
  - Las reacciones van sobre su mensaje: la última de cada autor, y sin las quitadas.
  - Las filas de reacción siguen en el hilo, con `format="reaction"` y un `text` legible: la 1.3.1 no pierde nada.
  - Una cita a un mensaje borrado da `quote.deleted`, sin su texto.
  - Un mensaje con texto y adjunto da los dos.
  - _Requisitos: 1.3, 1.5, 2.4, 4.1, 5.2_
  - Entregado: sin commit, 2026-12-11.
  - Decisión: las reacciones se buscan en toda la conversación, no solo en la página, porque pueden caer en otra que su mensaje.
  - Decisión: un mensaje borrado sigue con `text` vacío, como hoy. La app 1.3.1 pinta su frase con `unsent` y además el `text`: con la frase en `text` saldría dos veces.
- [x] **T004** `apps/api/tests/unit/test_lite_inbox_clear_archive.py` (ajustar). El `preview` de la lista sale de la vista: sin marcas, con el nombre del formato y su dato breve.
  - _Requisitos: 3.1_
  - Entregado: sin commit, 2026-12-11.
  - Decisión: las filas de una edición o de un borrado (102, D9) no son el último mensaje de la lista.
- [x] **T005** `apps/api/tests/unit/test_push_texts.py` (ajustar, con contenidos reales).
  - El push de una imagen, una ubicación, un pedido o una reacción no lleva marcas, ids, coordenadas ni instrucciones.
  - Una reacción, una edición o un borrado no generan push.
  - _Requisitos: 3.2_
  - Entregado: sin commit, 2026-12-11.
  - Decisión: el aviso de un entrante nombra su mensaje en la clave (`inbox.message:<id>`); si es una reacción, una edición o un borrado, `compose` no compone y la entrega queda `no_longer_true`. `_last_inbound` también se salta las reacciones de antes de la 102, sin `kind`.
- [x] **T006** `apps/api/tests/unit/test_lite_inbox_media_and_stream.py` (ampliar).
  - Con `Range` da `206` con `Content-Range` correcto, y `416` si el rango no es válido. Sin `Range` da `200`.
  - Las cabeceras de seguridad se mantienen.
  - _Requisitos: 1.1, 6.1_
  - Entregado: sin commit, 2026-12-11.
  - Decisión: se aceptan `a-b`, `a-` y `-n`. Un rango mal escrito o con varios trozos también da `416`, con `Content-Range: bytes */<tamaño>`.
- [x] **T007** `apps/api/tests/unit/test_103_admin_message_out.py`. El `MessageOut` del panel lleva `format` y `readable`, y `content` sigue como está.
  - _Requisitos: 9.1_
  - Entregado: sin commit, 2026-12-11.
- [x] **T008** `tests/isolation/test_103_quote_scope.py`. Una cita con el id de un mensaje de otra conversación del mismo negocio, o de otro negocio, da `quote.missing`.
  - _Requisitos: 1.4_
  - Entregado: sin commit, 2026-12-11.
- [x] **T008a** `apps/api/tests/integration/channels/test_103_story_media_saved.py`. Una mención en una historia y una respuesta a una historia con imagen o vídeo guardan su copia por la descarga de siempre. Una URL fuera de la lista de hosts no se descarga.
  - _Requisitos: 6.2_
  - Entregado: sin commit, 2026-12-11. El camino entero: `POST /webhook/meta` firmado, la entrada del stream, `_to_event` y `accept_inbound`, con el `fetch_media_bytes` real del adaptador de Instagram sobre un CDN simulado (`lookaside` redirige a `cdninstagram.com`, como en vivo).
  - Decisión: la entrada lleva `media_provider_id` y ningún `media_kind`. Si la descarga falla, la historia se guarda sin copia y sin `media_kind`: no se inventa si era foto o vídeo. Un mime que no es imagen ni vídeo queda como `document`.
  - Además, `apps/worker/tests/unit/test_103_story_copy.py`: la copia no pasa por visión ni registra `media.<tipo>`, y `content_facts` y el mensaje del turno son los mismos con copia o sin ella.
- [x] **T009** `tests/isolation/test_console_scope.py`. El barrido pasa con los campos nuevos, que solo salen bajo `/console/lite/inbox/`.
  - _Requisitos: —_
  - Entregado: sin commit, 2026-12-11.
  - Decisión: dos pruebas nuevas en el barrido. Los esquemas y campos de la 103 no salen fuera de la Bandeja, y `NoReplyReason` es la lista de la base.

### Implementación

- [x] **T010** `api/services/message_view.py` y su uso en `inbox_view.py`: el hilo, la lista, la cita, las reacciones y los motivos.
  - _Requisitos: 1.1–1.5, 2.1–2.4, 3.1, 4.1, 5.1, 5.2_
  - Entregado: sin commit, 2026-12-11.
  - Decisión: el idioma de la vista es el de `me._locale` (el teléfono o `Accept-Language`).
- [x] **T011** `api/api/console/lite/inbox.py`: los esquemas, según el contrato.
  - _Requisitos: 5.2_
  - Entregado: sin commit, 2026-12-11.
  - Decisión: `no_reply_reason` incluye `paused`, que está en la base y no en el contrato; un motivo desconocido sale `null`. `details` de lo compartido y la historia lleva `caption`; el `total` de un pedido es `{amount, currency}`, y su nota también va en `details.note`. El contrato (`contracts/inbox-thread.md`) recoge `paused` y `note`.
- [x] **T012** `api/services/push_fanout.py` y `push_texts.py`.
  - _Requisitos: 3.2_
  - Entregado: sin commit, 2026-12-11.
- [x] **T013** `api/services/media_storage/storage.py` (`get_object_range`) y `inbox_media.py` (`206`).
  - _Requisitos: 1.1, 6.1_
  - Entregado: sin commit, 2026-12-11.
- [x] **T014** `api/schemas/conversation.py`: `format` y `readable` en `MessageOut`.
  - _Requisitos: 9.1_
  - Entregado: sin commit, 2026-12-11.
  - Decisión: un validador `wrap` calcula la vista desde la fila (o desde un `dict`); `content` no cambia.
- [x] **T015** Copia de las historias. `story_mention` y la respuesta a una historia con archivo se descargan por la vía de siempre, con id `url:`.
  - _Requisitos: 6.2_
  - Entregado: sin commit, 2026-12-11, sin migración. La ruta (`api/webhooks/meta_social.py`) pasa `media_provider_id` de una historia, sin `media_kind`, así que un worker anterior no la descarga. El worker (`accept_inbound`) la descarga y fija `media_kind` por el mime (`image`, `video` o `document`), dentro de `ck_messages_media_kind`. `_process_media` se salta las filas `story` y `content_facts` no las trata como archivo: ni visión ni unidades de medio, y el turno lee la historia como en la 102. `docs/canales.md` §11 lo recoge.
  - Antes, el 2026-12-11: el adaptador (`meta_social/webhook_adapter.py`) entrega `media` (`url:…`, con el texto de pie) solo para una URL `https` de un host de Meta (`apps/channels/tests/test_103_story_media.py`); el tipo, los datos y el texto no cambian.
  - Decisión: también se toca `content_facts` (fuera de `_process_media`). Sin esa guarda, una respuesta a una historia con texto y copia contaría como archivo sin leer y el turno pasaría a `mixed`.
  - Después, el 2026-12-11: la historia sin copia dice «No se pudo descargar el archivo» (6.1), sin migración y sin tocar el worker.
    - La marca es `details.url`, con la regla de `_story_media` (`https`, sin usuario y de un host de Meta): `inbox_view._lost_story`.
    - El hilo manda `media` con `kind="document"` y `stored=false`. `document` es el único de los cuatro que la 1.3.1 pinta sin pedir nada; uno nuevo le daría «undefined».
    - La consola decide por `format="story"` con `stored=false` y dice «Archivo», sin reproductor. El contrato lo recoge, y el esquema no cambia.
    - Pruebas: `test_lite_inbox_thread.py`, la descarga fallida de `test_103_story_media_saved.py` hasta el hilo, y `formats.test.tsx`. `test_102_no_fetch.py` fija el camino de verdad: solo se pide la URL de la historia.
    - Se ve también en las historias de antes de la 103, que nunca tuvieron copia.
- [x] **T015b** La reacción en vivo. Una reacción guardada que no abre turno publica `conversation.updated` en `inbox:{tenant}`, tras el commit y sin cuerpo, para que la Bandeja la pinte (o la quite) sobre su mensaje sin recargar.
  - _Requisitos: 1.5_
  - Entregado: sin commit, 2026-12-11. En `accept_inbound`, así que vale para los dos caminos del consumidor (con ventana y en línea). La entrega repetida sale antes y no vuelve a avisar. Prueba: `apps/api/tests/integration/channels/test_103_reaction_updates_inbox.py`.
- [x] **T016** Regenerar el esquema de la app: `uv run python scripts/export_openapi.py`, después `pnpm gen` en `apps/mobile`, y `export_openapi.py --check` en verde.
  - _Requisitos: 5.2_
  - Entregado: sin commit, 2026-12-11. `openapi.json` y `schema.gen.ts` al día; `--check` y `gen:check` en verde.
  - Queda para la fase de la app: el typecheck de `apps/mobile` da 8 errores en `src/api/demo/inbox.ts` y `__tests__/hilo.test.tsx`, que construyen elementos del hilo a mano sin los campos nuevos que la API siempre manda (`media.stored`, `deleted`, `edited`, `reactions`). `lite.gen.ts` se regeneró con los textos de la consola de la Fase 2 tal como estaban, sin commit: hay que regenerarlo otra vez cuando esos textos queden.

---

## Fase 2: Consola (P1)

### Pruebas (en rojo primero)

- [x] **T017** `console/components/inbox/__tests__/formats.test.tsx`.
  - Un caso por formato, con su forma (1.1) y sin corchetes (1.2).
  - Un audio con reproductor, y un vídeo con `<video controls>` desde la ruta de archivos.
  - La ubicación con «Abrir en el mapa»: `https`, `target=_blank` y `rel=noopener noreferrer`.
  - Un enlace que no es `http(s)` no se pinta como enlace.
  - Las reacciones sobre su mensaje, y las filas `reaction` sin burbuja propia.
  - La cita, «Mensaje anterior» y «Mensaje eliminado».
  - La marca de editado y «El cliente eliminó este mensaje».
  - Un archivo del agente sin pie no enseña texto debajo.
  - La línea discreta del motivo sin respuesta, en palabras, para cada motivo.
  - Casos límite:
    - un pedido con más de tres productos da los tres primeros y «y N más»;
    - un contacto sin teléfono da solo el nombre;
    - una ubicación sin coordenadas válidas no da «Abrir en el mapa»;
    - un texto RTL o con emojis compuestos no rompe la burbuja.
  - Ningún `src` de imagen, vídeo o audio sale de fuera de la ruta de archivos de la Bandeja, salvo la imagen del post comentado (decisión 6).
  - _Requisitos: 1.1–1.5, 2.3, 4.1, 6.3, 6.4_
  - Entregado: sin commit, 2026-12-11.
  - Decisión: las filas `reaction`, `edit` y `delete` no son burbujas. La reacción se ve sobre su mensaje (`reactions`) y su fila solo da la línea del motivo; sin motivo conocido se quita, también del separador de día. La edición y el borrado son una línea discreta en cursiva.
  - Decisión: con la forma real de `QuoteOut` (manda siempre `text`, `author`, `missing` y `deleted`), la cita se decide por `missing`/`deleted`, no por qué campos llegan; un producto con `quantity: null` sale con su referencia.
- [x] **T018** `…::states`. Los cinco estados de un archivo:
  - cargando, con un esqueleto de su tamaño;
  - vacío (`stored=false`), con «No se pudo descargar el archivo»;
  - error, con reintentar;
  - parcial, cuando el formato no se reproduce y se ofrece descargar;
  - ideal.
  - _Requisitos: 6.1_
  - Entregado: sin commit, 2026-12-11.
  - Decisión: «no se reproduce» se decide con una lista de tipos (`playable` en `formats/read.ts`), no con `canPlayType`, que cambia por navegador y en jsdom no existe; sin `mime`, se intenta. El error ofrece reintentar y además descargar o abrir (lo de la spec 030 sigue). El esqueleto termina también con `suspend`, porque iOS no precarga.
- [x] **T019** `…::a11y`.
  - `axeViolations` sin fallos en cada formato.
  - Cada formato tiene un nombre accesible en los dos idiomas.
  - Con `prefers-reduced-motion`, el sticker animado queda quieto.
  - Las áreas táctiles miden 24×24 o más.
  - _Requisitos: 7.1–7.3_
  - Entregado: sin commit, 2026-12-11.
  - Decisión: la API no dice si un sticker es animado, así que con «Reducir movimiento» todos se pintan quietos en un `<canvas role="img">` (el primer fotograma). Una imagen GIF normal no se congela. Las medidas de 24×24 de verdad se toman en Playwright (T021); en jsdom se comprueban las clases.
- [x] **T020** `console/lib/__tests__/download-proxy.test.ts`. Pasa `Range` hacia la API y devuelve `206` con `Content-Range`, `Accept-Ranges` y `Content-Length`.
  - _Requisitos: 1.1, 6.1_
  - Entregado: sin commit, 2026-12-11.
  - Decisión: `Range` (con `If-Range` y `Accept-Encoding: identity`) solo se pasa si lo mandó el navegador; un `416` conserva su `Content-Range`; con `Content-Encoding` no se copia `Content-Length`.
- [x] **T021** Playwright (`e2e/bandeja-formatos.e2e.ts`, sobre una API simulada como en `fabrica`).
  - La Bandeja con todos los formatos.
  - axe en wcag2a, aa, 21 y 22aa.
  - 360 px y 1920 px, zoom al 200 % y textos un 30 % más largos.
  - Claro y oscuro.
  - Ninguna petición del navegador a otro origen al abrir la conversación, salvo la imagen del post comentado.
  - _Requisitos: 6.3, 7.2, 7.3_
  - Entregado: sin commit, 2026-12-11.
  - Decisión: `e2e/bandeja-formatos.config.ts` (puertos 3123 y 8723) y `bandeja-formatos-mock.mjs`, que sirve archivos de verdad (PNG, WAV y un WebM de 1 KB) con `206`. Además de lo pedido mide el `206` a través del proxy, las áreas táctiles y el contraste pintados (≥ 4,5:1 en los dos temas), el zoom en 640×400 y el sticker quieto en el navegador.
  - Añadido 2026-12-11: la historia sin copia (D8). En español y en inglés (con la cookie de idioma) se ve «Archivo»/«File» con su aviso, sin `<img>`, `<video>`, `<audio>` ni enlace, y su archivo no se pide: la petición ni sale del navegador ni llega a la API simulada (que ahora también apunta los `404`). Entra en axe, 360/1920, +30 % y los dos temas.
  - Abierto, fuera de la 103: a 768 px la columna de la conversación mide ~116 px (menú 256 + lista 320) y la cabecera (`thread-header.tsx`) y la línea de la hora ya se salían antes. La prueba no mide 768 hasta que se arregle la maqueta de la Bandeja (pendiente desde la 082).
- [x] **T022** `console/i18n`.
  - `no-orphan-keys`: sin claves dinámicas sueltas.
  - `words.test.ts`.
  - `inbox.message.unsent` dice «El cliente…».
  - _Requisitos: 7.1_
  - Entregado: sin commit, 2026-12-11.
  - Decisión: los textos de cada motivo y de cada formato van con `switch` de claves literales, sin plantillas, para que `no-orphan-keys` las vea.

### Implementación

- [x] **T023** `console/components/inbox/formats/*` y `message-bubble.tsx`, con los tokens de `@nexus/ui` y los iconos de `lucide-react`.
  - _Requisitos: 1.1–1.5, 2.1–2.4, 4.1, 6.1, 6.3, 6.4, 7.1–7.3_
  - Entregado: sin commit, 2026-12-11.
  - Decisión: un solo camino de pintado. Sin `format` (lo de antes), el formato sale de `media.kind` o es `text`, y se ve igual que hoy. Cada enlace se vuelve a validar en el cliente: solo `http(s)`, y el mapa se rehace con números. Una reacción saliente del agente que falló no se enseña.
- [x] **T024** `console/lib/backend/inbox.ts` (tipos) y `lib/download-proxy.ts` (rangos).
  - _Requisitos: 1.1, 5.2_
  - Entregado: sin commit, 2026-12-11.
  - Decisión: los tipos siguen a `ThreadItemOut` real; los campos nuevos son opcionales para que lo de antes siga valiendo. `details` es `Record<string, unknown>` y se lee con lectores defensivos (`formats/read.ts`).
- [x] **T025** `console/i18n/lanes/inbox.ts`: las claves nuevas y el texto de borrado.
  - _Requisitos: 7.1_
  - Entregado: sin commit, 2026-12-11.
  - Decisión: las claves nuevas (`inbox.format.*`, `inbox.quote*`, `inbox.reaction*`, `inbox.file.*`, `inbox.noReply.*`, `inbox.message.edited`) cambian el `lite.gen.ts` de la app: se regenera en la Fase 3.
- [x] **T026** La línea discreta del motivo sin respuesta, junto al mensaje, en palabras.
  - _Requisitos: 4.1_
  - Entregado: sin commit, 2026-12-11.
  - Decisión: los siete motivos, `paused` incluido aunque el contrato liste seis. Un motivo desconocido no pinta nada, nunca el código.

---

## Fase 3: Móvil 1.4.0 (P1)

### Pruebas (en rojo primero)

- [x] **T027** `mobile/__tests__/version.test.ts`: la versión es 1.4.0 y la política `appVersion` se mantiene.
  - _Requisitos: 8.1_
  - Entregado: sin commit, 2026-12-11.
  - Decisión: la prueba también fija `expo-video` en `58.0.12` exacto y su plugin sin reproducción en segundo plano ni imagen en imagen (ver T029).
- [x] **T028** Pruebas de jest de los formatos (`bubble`, `hilo` y `bandeja`).
  - Un caso por formato.
  - El sticker tiene nombre y no dice «undefined».
  - El documento usa su mime.
  - El vídeo y el audio, con el reproductor simulado.
  - Los cinco estados.
  - Etiquetas accesibles en los dos idiomas.
  - _Requisitos: 1.1, 6.1, 7.1_
  - Entregado: sin commit, 2026-12-11. `__tests__/bandeja-formatos.test.tsx` (nueva, 47 casos), y casos nuevos en `hilo.test.tsx`, `bandeja.test.tsx` y `demo-router.test.ts`.
  - Decisión: el reproductor simulado es propio (`jest.mock("expo-video")`); jest-expo no lo simula.
  - Decisión: un `media` con `stored=false` y un `kind` que la app no conoce, o el de una historia sin copia (`format="story"`, `kind="document"`), es «Archivo · No se pudo descargar el archivo», sin reproductor ni «Abrir» (6.1, mensaje del coordinador del 2026-12-11).

### Implementación

- [x] **T029** Instalar `expo-video` con `npx expo install expo-video`.
  - Leer el `LICENSE` del paquete instalado, citar su párrafo en `plan.md` y añadirlo a `research.md` del móvil.
  - Comprobar que el lockfile raíz no cambia.
  - _Requisitos: 8.1_
  - Entregado: sin commit, 2026-12-11. MIT, citada en `plan.md` y en R5 de `research.md`. El lockfile raíz no cambia (mismo sha antes y después).
  - Decisión: **58.0.12 exacta, sin `~`.** La 58.0.14 que resolvía `~58.0.12` trae un framework de iOS precompilado contra un ExpoModulesCore más nuevo y la app moría al arrancar (dyld). Se mueve solo junto a `expo`.
  - Hecho en T037 (2026-12-11): la fila de la licencia en la tabla «Lo instalado» de `specs/031-auphere-customers-movil/research.md`.
- [ ] **T030** Comprobar en el simulador de iOS y en el emulador de Android que `expo-video`:
  - reproduce desde la API con `headers`, con rangos, y salta;
  - reproduce una nota de voz sin vista.

  Si no acepta `headers`, se usa el plan B de D5. Si no sirve para el audio, se pregunta a Luis por `expo-audio` (decisión 7).
  - _Requisitos: 1.1, 8.1_
  - iOS hecho, 2026-12-11, sin commit: build de desarrollo en el simulador (iPhone 13, iOS 26.0, Xcode 26.0.1), modo de ejemplo, contra un **stub** de la ruta de la Bandeja con su contrato (Bearer, un rango, 206/416, `nosniff`, CSP `sandbox`, `octet-stream` fuera de `INLINE_TYPES`). No contra la API real.
    - `headers`: todas las peticiones del reproductor llevan `Authorization: Bearer` (registro de la ruta). No hace falta el plan B.
    - Rangos y salto: el vídeo (151 MB, 45 s) se pide por trozos (`206`); al arrastrar la barra de 0:45 a 0:20 el reproductor pide rangos nuevos hacia atrás (hasta `bytes=66781184-…`, que es el segundo 20) y la imagen cambia.
    - Nota de voz sin vista: la de WhatsApp (Ogg/Opus), M4A, AAC (ADTS) y MP3 cargan su duración y pasan a reproducirse; la barra avanza en Ogg y AAC y la pausa la detiene. Nadie las oyó (simulador). En iOS 26.0 no hace falta `expo-audio`.
    - Pregunta para Luis (decisión 7): el Ogg/Opus solo se vio en un simulador de iOS 26.0; la app admite desde iOS 16.4. ¿Se mira en un teléfono real, sobre todo uno antiguo? Si allí falla, sale el error con «Reintentar» y «Abrir».
    - Un M4A servido como `application/octet-stream` (tipo fuera de `INLINE_TYPES`) no suena: la lista de lo reproducible solo lleva lo que la ruta sirve con su tipo y se vio sonar (`read.ts`).
  - Pendiente: **Android**, nunca se ejecutó. El build de desarrollo compila (solo `arm64-v8a`, con `expo-video` 58.0.12 enlazado), pero el emulador `Pixel_9` tiene 444 MB libres en `/data` y la instalación falla (`INSTALL_FAILED_INSUFFICIENT_STORAGE`). Hace falta borrar la app de desarrollo instalada en el emulador o limpiarlo: decisión de Luis. Mirarlo también en el build interno de Play.
  - No probado: «Abrir» de un audio o un vídeo (la salida de los estados parcial y de error), la API real, un teléfono real y un token que caduca a mitad de reproducción.
  - Decisión: `expo-video` 58.0.12 casa con el ExpoModulesCore 58.0.24 también en la parte que va a TestFlight (framework de release, `ios-arm64`, 0 símbolos que falten con `nm`); la 58.0.14 deja 2 sin resolver.
- [x] **T031** `mobile/src/components/inbox/formats/*` y `bubble.tsx`: la 1.4.0 en `package.json` y `app.config.ts`, con un comentario de la subida.
  - _Requisitos: 1.1–1.5, 6.1, 7.1–7.3, 8.1_
  - Entregado: sin commit, 2026-12-11.
  - Decisión: los formatos viven en `src/features/inbox/thread/formats/` (`read.ts`, `frame.tsx`, `files.tsx`, `cards.tsx`, `around.tsx`, `index.tsx`), junto a `bubble.tsx`, donde ya está el hilo de la app; no existe `src/components/inbox`.
  - Decisión: la burbuja sigue siendo un solo elemento para VoiceOver y TalkBack; lo que deja hacer cada formato (reproducir, abrir, el mapa, reintentar) son acciones de la burbuja (7.2).
  - Decisión: el reproductor se crea al tocar, nunca uno por fila; «Reintentar» vuelve a leer la credencial.
  - Decisión: las filas de reacción sin motivo no se pintan y no dejan separador de día; «leído hasta» sigue contando todas.
  - Decisión: icono del formato delante del resumen en la lista (3.1); un texto no lleva.
  - Decisión: el modo de ejemplo trae un vídeo (Pablo) y los tipos de sus archivos, para T030 y T032.
- [ ] **T032** Maestro: `e2e/bandeja-formatos.yaml`, que abre un vídeo, lo reproduce y salta.
  - _Requisitos: 8.1_
  - Escrito, sin ejecutar, 2026-12-11: Maestro 2.11.0 no arranca su driver en el simulador de iOS 26 (`iOS driver not ready in time`, dos veces, la segunda con 240 s). El mismo recorrido se hizo a mano en T030. Las coordenadas del salto son las del iPhone 13; el README de `e2e/` dice cómo correrlo.
- [ ] **T033** `verify.sh mobile` en verde.
  - Después, EAS staging a TestFlight y a Play interno para probarla.
  - La salida a producción en tiendas espera a que la API de producción tenga la 103.
  - _Requisitos: 8.1, 8.2_
  - `verify.sh mobile` en verde, 2026-12-11, sin commit: lockfile, typecheck, lint, jest (80 suites, 1105 pruebas), generados y contrato OpenAPI. `pnpm gen` no cambia nada.
  - Pendiente (Luis): EAS staging a TestFlight y a Play interno, y la salida a tiendas cuando la API de producción tenga la 103.

---

## Fase 4: Panel (P2)

- [x] **T034** `apps/admin/src/components/conversation/__tests__/message-bubble.test.tsx`.
  - Enseña el formato y el texto legible.
  - Sin `[${kind}]` propio.
  - El contenido en crudo sigue visible en un detalle plegado, para diagnóstico.
  - _Requisitos: 9.1_
  - Entregado: sin commit, 2026-12-11.
- [x] **T035** `apps/admin/src/components/conversation/message-bubble.tsx` y `lib/backend.ts`.
  - _Requisitos: 9.1_
  - Entregado: sin commit, 2026-12-11.

---

## Fase 5: Cierre

- [x] **T036** Documentación, en el mismo commit que su código:
  - `docs/consola-lite.md`: la Bandeja;
  - `docs/app-movil.md`: la 1.4.0, `expo-video` y los rangos;
  - `docs/admin.md`.
  - _Requisitos: —_
  - `docs/app-movil.md`: hecho en T037 (2026-12-11), la sección «Versión 1.4.0».
  - `docs/consola-lite.md` (con `docs/canales.md`) va en `e6428c8a` y `docs/admin.md` en `e44dedfa`.
  - Entregado: sin commit, 2026-12-11.
  - Los tres docs al día, cada uno en el commit de su código.
- [x] **T037** Puertas de UI en la consola, el móvil y el panel:
  - `ui-states-checklist`;
  - `a11y-audit`;
  - `responsive-audit`;
  - `design-tokens`;
  - el `design-reviewer`, si existe.

  Además, `/cso` sobre la ruta de archivos con rangos.
  - _Requisitos: 6.1, 7.1–7.3_
  - **Móvil, limpias, sin commit (2026-12-11).** Esta nota cubre solo el móvil. Las cuatro puertas, en orden, por lectura del código y jest: sin simulador ni emulador, y sin `design-reviewer` (no existe). Veredicto: `ui-states-checklist`, `a11y-audit` y `design-tokens` tenían 🔴, ya arreglados; `responsive-audit`, sin 🔴.
  - Arreglos 🔴, cada uno con su prueba en rojo primero (`__tests__/bandeja-formatos.test.tsx`, bloque «T037», 45 casos nuevos):
    1. **Imagen y sticker sin credencial** (teléfono cerrado, o sin red al renovarla: `refresh()` lanza): se quedaban en el esqueleto para siempre, sin «Reintentar». Ahora es el estado de error. Además, «Reintentar» pintaba al momento con la credencial que acababa de fallar; ahora cada intento espera la suya (`useHeaders`, `files.tsx`).
    2. **Vídeo:** la tapa opaca de «cargando» volvía en cada recarga y en cada salto (`expo-video` regresa a `loading` en iOS y en Android) y tapaba la imagen y los controles nativos. Ahora cubre solo la primera carga.
    3. **Lector de pantalla:** en el estado parcial (audio y vídeo) la burbuja no tenía ninguna acción y no decía «Este formato no se reproduce aquí», así que VoiceOver no podía abrir el archivo. En el de error faltaba «Abrir» en audio, vídeo y sticker. Ahora cada botón o enlace de un formato es también una acción de la burbuja, con las mismas palabras y sin repetir ninguna, en todos los estados, y el parcial se dice (`bodyWords`).
    4. **Tamaño táctil:** el botón de reproducir del audio medía 36 pt de ancho. Ahora el objetivo es de 44 pt (48 dp en Android) con el círculo de 36 dentro; en iOS se ve igual. «Reintentar», «Abrir» y los enlaces cortos llevan `minWidth` del mínimo.
    5. **Contraste**, medido sobre los tokens en claro y en oscuro, con la transparencia sobre su fondo:
       - la línea secundaria de una tarjeta en la burbuja del agente estaba a 3,96:1 en oscuro. Ahora lo de dentro de la burbuja va sobre un fondo que elige la burbuja (`LOOK[…].inset`): la tarjeta en la del agente (6,5:1) y el gris suave en las demás;
       - el borde de «Reintentar» y «Abrir» en la burbuja propia estaba a 1,7:1 en claro y 1,4:1 en oscuro (`controlBorder`). Ahora es la tinta de la burbuja;
       - la barra de la nota de voz en la burbuja propia, en oscuro, estaba a 1,56:1. Ahora es la tinta sobre la tinta al 30 % (`TRACK_INK`).
  - Queda 🟡, sin arreglar:
    - El error y la carga que pasan al reproducir no entran en la frase de la burbuja: solo la acción «Reintentar» lo sugiere. El vacío y el parcial sí se dicen.
    - Con el lector de pantalla no se puede saltar en un audio o un vídeo: solo reproducir y pausar. Los controles nativos del vídeo quedan dentro de la burbuja.
    - Entre tocar «Reproducir» y que exista el reproductor no hay señal de espera, y la de «cargando» del audio es la barra de 4 pt.
    - Dos notas de voz pueden sonar a la vez, y un reproductor se cierra cuando su fila sale de la ventana de la lista.
    - «Abrir» baja el archivo entero sin progreso, también un vídeo de 151 MB.
    - Con la letra del sistema al máximo, la duración de un audio de más de una hora puede salirse de su fila (`time`, sin encoger).
    - `transition={120}` de la imagen es un número suelto, como en `ui/bits.tsx` (120 es `duration.exit`).
    - **Los tres cambios visuales no se han visto en un dispositivo:** el fondo `card` dentro de la burbuja del agente, el borde de los botones con la tinta y la barra del audio. En la tarjeta de botones del agente, las opciones son ahora `card` sobre `card`, separadas solo por su filo `border`. Mirarlo en T030 y T039.
    - **Android, todo por lectura:** nunca se ejecutó (T030 pendiente). En particular, que el margen táctil de «Reintentar» y «Abrir» (36 + `slopFor`) llegue a 48 dp fuera de su fila.
  - `verify.sh mobile` en verde tras los arreglos: lockfile, typecheck, lint, jest (80 suites, 1150 pruebas), generados y contrato OpenAPI. El aviso de jest «A worker process has failed to exit gracefully» ya salía sin esta suite.
  - **Consola y panel (2026-12-11).**
    - La consola pasó las cuatro puertas (SHIP, AA, CLEAN y PASS). Sigue el 🔴 que ya había de la Bandeja a 768 px: viene de la 082 y queda fuera de la 103.
    - El panel tenía dos 🔴 y están arreglados: la tarjeta del silencio y el texto largo de la burbuja. Los 🟡 quedan apuntados.
  - **`/cso` (2026-12-11).** Cubrió la ruta de rangos y la entrada nueva: ni CRITICAL, ni HIGH, ni MEDIUM.
    - Los tres LOW nuevos están arreglados en `3ae0ecd6`.
    - El SSRF por redirección de las descargas de Meta (LOW, ya existía) espera a Luis.
    - `useHeaders` de la app cambió después: pide la credencial en cada intento y no la guarda ni la registra. Lo confirmó un `/cso` acotado (ver T051 de la 102).
- [x] **T038** `./scripts/verify.sh` completo: `lint`, `py`, `js` y `mobile`.
  - _Requisitos: —_
  - Entregado: sin commit, 2026-12-11.
  - Todo en verde sobre d0dc8d28: lint, py, js y mobile (las cifras, en la T051 de la 102).
- [ ] **T039** Staging, con mensajes reales de cada formato por WhatsApp e Instagram.
  - La consola en Safari y en Chrome, con vídeo y saltos.
  - La 1.4.0 de TestFlight y de Play interno.
  - La 1.3.1 sigue funcionando con la API nueva.
  - **Una historia sin copia en la 1.3.1, en un teléfono real**: el hilo la manda con `media.kind="document"` y `stored=false` (T015). Que la 1.3.1 la pinte como un documento sin decir «undefined» y que, al tocarla, avise de que no pudo abrirla. Se dedujo leyendo el código de la 1.3.1 (`c0afb692`); nunca se probó en un dispositivo. También en la 1.4.0: «Archivo» con «No se pudo descargar el archivo».
  - _Requisitos: CE de la spec, 5.2, 6.1_

## Dependencias

| Qué | Depende de |
|---|---|
| Fase 1 | La Fase 2 de la 102 |
| Fases 2, 3 y 4 | T011 y T016 |
| Fases 2 y 3 | Nada entre sí: pueden ir en paralelo |
| T033 | T030 |
| Salida a tiendas | La API de producción, después de pasar a `main` |
