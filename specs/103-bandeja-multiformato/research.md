# Investigación: spec 103, la Bandeja muestra cada formato

Leído en `develop` 4a3b8ef0 (worktree `102-cuando-responder`) el 2026-12-10. Las rutas abrevian `apps/<x>/src/nexus_<x>/` como `<x>/`. Los números de línea sirven para encontrar el sitio; no son contrato. La 103 se apoya en las columnas que añade la 102 (`kind`, `details`, `edited_at`, `deleted_at`, `no_reply_reason`); ver `specs/102-cuando-responder/research.md`.

## R1. API de la Bandeja

- **`ThreadItemOut`** (`api/api/console/lite/inbox.py:228-242`) lleva `type`, `id`, `at`, `direction`, `author`, `text`, `media`, `delivery`, `failure_reason`, `kind`, `detail`, `unsent`, `comment` y `opted_out`.
  - **`kind` ya está ocupado**: es el tipo de **evento** (`inbox.py:614`). Lo leen el móvil (`bubble.tsx:264`) y la consola (`thread.tsx:110`). El tipo del mensaje necesita **otro nombre**; se propone `format`.
  - `media` es `{kind, filename, transcript}` (603-611). No dice mime, tamaño ni si el archivo se guardó, así que un archivo que no se descargó solo se descubre con un 404.
  - `unsent` sale de `interactive_payload.unsent` (`inbox_view.py:900`).
- **Elemento de la lista**: `ConversationItemOut.last_message` es `{at, author, preview, has_media}` (88-121). Sale de `inbox_view.py:412-423`, con `_preview(msg.content)` y `PREVIEW_CHARS = 140`.
- **Reacciones**: hoy cada reacción es su propia fila, `[reaction:<emoji>:on=<id>]`. `_readable` (`inbox_view.py:279-290`) la deja en el emoji suelto.
- **Prueba que fija el diccionario `media` exacto**: `unit/test_lite_inbox_thread.py:164`.

## R2. Dónde se escapan marcas a personas (fuera de la Bandeja)

- **Avisos push**: `push_fanout.compose` (`push_fanout.py:303-309`) manda `last.content` en crudo a `push_texts.message` (92-102).
  - `[media:image]` no está vacío, así que nunca entra el texto de reserva `_MEDIA`.
  - Una reacción sale como `[reaction:❤:on=wamid…]` (filtra el id).
  - Una ubicación sale con sus coordenadas.
  - Un pedido sale como `[PEDIDO_WHATSAPP] …`, que es el texto de instrucciones para el modelo.
  - `_last_inbound` (254-265) no se salta las reacciones.
  - Las pruebas (`test_push_texts.py:66-84`) usan `content=""`.
- **Búsqueda de la Bandeja**: `Message.content.ilike` (`inbox_view.py:351`). Hoy encuentra las marcas.
- **Panel de admin**: `MessageOut` (`schemas/conversation.py:76`) y la burbuja enseñan `content` en crudo.
- **Imagen de la publicación comentada**: `CommentPostOut.image_url` se carga directamente desde el CDN de Meta, en la consola (`comment-post.tsx:36`) y en el móvil (`comment-post.tsx:29`). El CSP de la consola deja entrar fbcdn y cdninstagram. **Choca con el requisito 6.3 de la spec (nada de recursos externos)** y necesita una decisión en la spec.
- **No se escapan**:
  - el resumen de la conversación, que lo escribe el agente;
  - los correos;
  - las alertas por WhatsApp del operador;
  - `console_notifications`.

## R3. Tiempo real

- **Bandeja lite**: canal `inbox:{tenant_id}`, con los eventos `conversation.updated`, `message.new` y `message.status`, sin cuerpos.
- **Admin**: canal `conv:{id}:events`, también sin cuerpos.
- **Lo que no hace falta y lo que sí**: ninguno serializa mensajes, así que no cambian de forma. Las ediciones, los borrados y las reacciones de la 102 deben publicar un evento para que la Bandeja vuelva a pedir el hilo.

## R4. Consola

**Sistema de diseño `@nexus/ui`**

- Componentes: Badge, Button, Card, Skeleton (con sus variantes), StatusBadge, Tooltip, EmptyState y ErrorState.
- Tokens OKLCH e iconos de `lucide-react`.
- Reglas de ESLint: `no-raw-colors`, `spacing-scale` (rejilla de 4 px), `radius-enum` y `no-palette-colors`.
- Ayudante de accesibilidad para Vitest: `@nexus/ui/test/axe`.

**Burbuja (`message-bubble.tsx`, 207 líneas)**

- `MediaPreview` (138-198) cubre tres casos:
  - imagen y sticker: `<img>` de 220×148, con un enlace si falla;
  - audio: `<audio controls>` con la transcripción;
  - el resto: un enlace.
- No tiene pruebas propias. Las cubre `components/inbox/__tests__/thread.test.tsx:37-56`, sin axe.

**Tipos y textos**

- Los tipos están escritos a mano en `lib/backend/inbox.ts` (17-135).
- Los textos están en `i18n/lanes/inbox.ts`:
  - no hay clave para el sticker;
  - `inbox.message.unsent` dice «El contacto eliminó este mensaje» y la decisión de Luis es «El cliente…».
- `no-orphan-keys.test.ts` exige que cada clave se pida de forma literal. Una clave dinámica como `inbox.media.${kind}` necesita cuidado.

**Proxy de archivos**

- `proxyClientDownload` (`lib/download-proxy.ts:28-58`):
  - solo pasa `content-type` y `content-disposition`;
  - fuerza el 200;
  - no pasa `Range` ni `Content-Range`;
  - quita el `CSP: sandbox` de la API.
- La ruta de la API, `read_media` (`inbox_media.py:96-130`):
  - carga el objeto entero (el almacenamiento no admite rangos, `storage.py:245`);
  - `INLINE_TYPES` (61-76) incluye `video/mp4` y `video/3gpp`.

**CSP** (`src/proxy.ts:70-91`)

- No hay `media-src`, así que se aplica `default-src 'self'`.
- Un `<video src="/api/lite/inbox/media/{id}">` del mismo origen está permitido. `blob:` no.

**Riesgo principal del vídeo**

- Safari necesita respuestas 206 con `Range` para `<video>`, y Chrome no puede saltar sin ellas.
- Ni la API ni el proxy las dan, así que hace falta pasar `Range` en el almacenamiento, la API y el proxy.
- Probarlo en staging.

## R5. Móvil

**Versiones**

- Expo SDK 58 (`expo ~58.0.17`), RN 0.88.0 y React 19.3.0. La app va por la 1.3.1.
- Tiene su propio workspace de pnpm.

**Imágenes y archivos**

- `expo-image` solo se usa con `kind === "image"`. Un sticker no se dibuja nunca.
- `mediaUrl` apunta a la API con Bearer.
- `openMedia` descarga el archivo y abre el menú de compartir.
- Hoy ni el audio ni el vídeo se reproducen dentro de la app.

**Burbuja**

- `MediaChip` (`bubble.tsx:194-250`):
  - no tiene clave para el sticker, así que dice «undefined»;
  - pasa `application/pdf` para cualquier documento.
- `MEDIA_ICON` no tiene sticker.

**Textos y esquema generados**

- `src/i18n/lite.gen.ts` se genera desde los textos de la consola (`scripts/gen-i18n.mts`).
- El esquema sale de `export_openapi.py` → `openapi.json` → `schema.gen.ts`, y lo comprueban `pnpm gen:check` y `verify.sh`.

**Versión de runtime**

- `runtimeVersion: { policy: "appVersion" }` (`app.config.ts:156`): el runtime es la versión, 1.3.1.
- **Un módulo nativo nuevo obliga a subir la versión (1.4.0) y a publicar por tiendas.** Una OTA a 1.3.1 llamaría a un módulo que no está.
- `__tests__/version.test.ts:22-29` fija la 1.3.1.

**Reproductores**

- `expo-video ~58.0.12` está en `bundledNativeModules.json` del SDK 58, y `expo-audio ~58.0.10` también. Ninguno está instalado.
- **Licencia**: MIT, del repositorio expo/expo (`node_modules/expo/LICENSE`: «The MIT License (MIT) Copyright (c) 2015-present 650 Industries, Inc.»). Hay que leer la del paquete al instalarlo (constitución §VIII) y citarla en `plan.md`.
  - **Leída al instalar (T029, 2026-12-11):** `expo-video` 58.0.12 (fijada; la 58.0.14 rompe el arranque en iOS, ver `plan.md`), `"license": "MIT"` en su `package.json`, y su `LICENSE`: «The MIT License (MIT) Copyright (c) 2015-present 650 Industries, Inc. (aka Expo) Permission is hereby granted, free of charge, to any person obtaining a copy of this software…». Cita completa en `plan.md`.
- **Riesgos que comprobar**:
  - AVPlayer de iOS también necesita rangos;
  - que `expo-video` acepte `headers` en el SDK 58;
  - `expo-audio` puede pedir el permiso de micrófono, que Android ya bloquea.

## R6. Admin

- `MessageOut` (`schemas/conversation.py:76-143`) da `content` en crudo y los campos `media_*`, `reaction_*`, `interactive_payload`…
- Los tipos están en `apps/admin/src/lib/backend.ts:898-943`.
- La burbuja (`components/conversation/message-bubble.tsx`) pone su propio `[${kind}]` cuando falta el nombre del archivo (332). Sus pruebas están en `__tests__/message-bubble.test.tsx`.

## R7. Mensajes salientes del agente

- **`interactive_payload`** (`pipeline.py:2565-2576`) guarda los argumentos del modelo sin validar, así que quien lo dibuje debe ser defensivo.
  - Claves posibles: `body`, `header`, `footer`, `buttons` (hasta 3), `list` (hasta 10), `cta_url`, `products`, `catalog`.
  - `payment_reviews.py:305-336` escribe sus propios botones.
- **`template_payload`**: `{name, language, params: {body: {…} | […]}}`, más `category`, `broadcast`, `otp` y `queued_at` según quién lo escriba.
  - **El código de un OTP no se puede enseñar nunca**: sigue en la fila hasta que se envía (`_redact_code`).
  - `reservation_outbox_cron` escribe `[template:t] texto legible`.
- **Marcas de archivo salientes** (`notification/tools.py`): `[image]`, `[audio]`, `[video]` y `[document]`. Las arregló el bug `ubicacion-sale-como-texto`: ya no salen como pie.

## R8. Instagram y Messenger

- **Adjuntos que reconoce** (`_ATTACHMENT_KINDS`, `meta_social/webhook_adapter.py:49-56`): image, video, audio, `file` (pasa a documento), sticker y `animated_image` (pasa a imagen).
  - Tipos desconocidos (`share`, `ig_reel`, `story_mention`, `ig_post`…):
    - sin texto, se guardan como no soportados;
    - **con texto, el adjunto se pierde sin avisar** (243-254).
  - `reply_to` solo lee `mid`. Una respuesta a una historia se ignora.
- **Ejemplos para pruebas**: no hay ficheros de ejemplo de IG/MS más allá de diccionarios dentro de `tests/test_meta_social_webhook_adapter.py`. Las formas de `story_mention` y `share` se construyen desde la documentación de Meta y se comprueban en staging.
- **Descargas**:
  - solo https, y el host del primer URL debe ser `.fbcdn.net`, `.cdninstagram.com` o `.fbsbx.com`;
  - tope de 25 MB en social y 64 MB en general.
  - Si la descarga falla, la fila queda con `media_kind` y sin `s3_key`, **sin motivo guardado**.

## R9. Borrado y retención

Ver R13 de la 102. `erase_customer_in_channel` escribe `[borrado]`, que también es una marca a traducir.

## R10. Pruebas de aislamiento y de contrato

**Campos prohibidos en las respuestas**

- `tests/isolation/test_console_scope.py` mantiene la lista `FORBIDDEN_RESPONSE_FIELDS` (45-64): `content`, `text`, `body`, `message`, `transcript`, `interactive_payload`, `reason`, `payload`.
- Solo se permiten bajo `/console/lite/inbox/`.
- `("ThreadItemOut", "text")` está fijado, así que `text` no se renombra.

**Otras pruebas de aislamiento de la Bandeja**

- `test_lite_bodies_only_in_inbox.py`
- `test_lite_client_vs_client.py`
- `test_lite_inbox_attended_only.py`
- `test_phone_revocation.py`
- `test_088_move_console_sweep.py`

**Pruebas que cambian**

- `test_lite_inbox_thread.py:164`
- `test_lite_inbox_clear_archive.py:185-189`
- `test_push_texts.py:66-84`
- `test_lite_inbox_media_and_stream.py`
- `thread.test.tsx`
- `version.test.ts` del móvil

**Ficheros generados que se vuelven a generar**: `openapi.json`, `schema.gen.ts` y `lite.gen.ts`.

## R11. Herramientas para las puertas de UI

- **Consola**:
  - Playwright con `@axe-core/playwright`. `e2e/audit.ts` (`auditView`) pasa axe, comprueba el desbordamiento a 360 y 1920 px y prueba con textos un 30 % más largos.
  - Para una configuración con API simulada se copia `e2e/fabrica.config.ts` + `fabrica-mock.mjs`.
- **Móvil**: jest-expo con RNTL 14 y flujos de Maestro en `apps/mobile/e2e/`. Hay que comprobar si jest-expo ya simula `expo-video`.

## R12. Marcas que hay que traducir al leer (requisito 5.1)

- **Entrantes**:
  - `[media:<kind>]pie`
  - `[location:lat=…,lon=…]nombre`
  - `[interactive:<kind>:<id>]título`
  - `[reaction:<e>:on=<id>]`
  - `[contacts]texto`
  - `[unsupported:<tipo>]`
  - `[PEDIDO_WHATSAPP] …`
  - `[<tipo>]` y `[mensaje]`, del historial importado (`meta_history_consumer.py:64-68`)
  - `[borrado]`
- **Salientes**:
  - `[template:…]`, en todas sus variantes
  - `[image]`, `[video]`, `[audio]`, `[document]`
  - `[interactive]` y `[comprobante]`
  - `[reaction:…]` y `[location:…]`
