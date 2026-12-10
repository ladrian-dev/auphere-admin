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

- [ ] **T001** `apps/api/tests/unit/test_103_message_view.py`.
  - Con `kind` y `details`, cada formato da su `format`, un `readable` sin corchetes, sus `details` y un `preview`. Hay un caso por cada formato de la lista.
  - Lo no soportado da su nombre en palabras.
  - Un OTP no enseña el código.
  - Un archivo del agente cuyo contenido es solo una marca (`[image]`) da `readable` vacío.
  - _Requisitos: 1.1, 1.2, 2.2, 2.3_
- [ ] **T002** `…::test_legacy_markers`. Cada marca de la lista R12 da el mismo resultado, sin columnas:
  - las entrantes y las salientes;
  - `[PEDIDO_WHATSAPP]`;
  - `[borrado]`;
  - `[mensaje]`.
  - _Requisitos: 5.1_
- [ ] **T003** `apps/api/tests/unit/test_lite_inbox_thread.py` (ampliar).
  - Campos nuevos: `format`, `details`, `quote`, `reactions`, `no_reply_reason`, `edited`, `deleted` y `media.{mime,size_bytes,stored}`.
  - `text` y los campos de hoy no cambian.
  - Las reacciones van sobre su mensaje: la última de cada autor, y sin las quitadas.
  - Las filas de reacción siguen en el hilo, con `format="reaction"` y un `text` legible: la 1.3.1 no pierde nada.
  - Una cita a un mensaje borrado da `quote.deleted`, sin su texto.
  - Un mensaje con texto y adjunto da los dos.
  - _Requisitos: 1.3, 1.5, 2.4, 4.1, 5.2_
- [ ] **T004** `apps/api/tests/unit/test_lite_inbox_clear_archive.py` (ajustar). El `preview` de la lista sale de la vista: sin marcas, con el nombre del formato y su dato breve.
  - _Requisitos: 3.1_
- [ ] **T005** `apps/api/tests/unit/test_push_texts.py` (ajustar, con contenidos reales).
  - El push de una imagen, una ubicación, un pedido o una reacción no lleva marcas, ids, coordenadas ni instrucciones.
  - Una reacción, una edición o un borrado no generan push.
  - _Requisitos: 3.2_
- [ ] **T006** `apps/api/tests/unit/test_lite_inbox_media_and_stream.py` (ampliar).
  - Con `Range` da `206` con `Content-Range` correcto, y `416` si el rango no es válido. Sin `Range` da `200`.
  - Las cabeceras de seguridad se mantienen.
  - _Requisitos: 1.1, 6.1_
- [ ] **T007** `apps/api/tests/unit/test_103_admin_message_out.py`. El `MessageOut` del panel lleva `format` y `readable`, y `content` sigue como está.
  - _Requisitos: 9.1_
- [ ] **T008** `tests/isolation/test_103_quote_scope.py`. Una cita con el id de un mensaje de otra conversación del mismo negocio, o de otro negocio, da `quote.missing`.
  - _Requisitos: 1.4_
- [ ] **T008a** `apps/api/tests/integration/channels/test_103_story_media_saved.py`. Una mención en una historia y una respuesta a una historia con imagen o vídeo guardan su copia por la descarga de siempre. Una URL fuera de la lista de hosts no se descarga.
  - _Requisitos: 6.2_
- [ ] **T009** `tests/isolation/test_console_scope.py`. El barrido pasa con los campos nuevos, que solo salen bajo `/console/lite/inbox/`.
  - _Requisitos: —_

### Implementación

- [ ] **T010** `api/services/message_view.py` y su uso en `inbox_view.py`: el hilo, la lista, la cita, las reacciones y los motivos.
  - _Requisitos: 1.1–1.5, 2.1–2.4, 3.1, 4.1, 5.1, 5.2_
- [ ] **T011** `api/api/console/lite/inbox.py`: los esquemas, según el contrato.
  - _Requisitos: 5.2_
- [ ] **T012** `api/services/push_fanout.py` y `push_texts.py`.
  - _Requisitos: 3.2_
- [ ] **T013** `api/services/media_storage/storage.py` (`get_object_range`) y `inbox_media.py` (`206`).
  - _Requisitos: 1.1, 6.1_
- [ ] **T014** `api/schemas/conversation.py`: `format` y `readable` en `MessageOut`.
  - _Requisitos: 9.1_
- [ ] **T015** Copia de las historias. `story_mention` y la respuesta a una historia con archivo se descargan por la vía de siempre, con id `url:`.
  - _Requisitos: 6.2_
- [ ] **T016** Regenerar el esquema de la app: `uv run python scripts/export_openapi.py`, después `pnpm gen` en `apps/mobile`, y `export_openapi.py --check` en verde.
  - _Requisitos: 5.2_

---

## Fase 2: Consola (P1)

### Pruebas (en rojo primero)

- [ ] **T017** `console/components/inbox/__tests__/formats.test.tsx`.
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
- [ ] **T018** `…::states`. Los cinco estados de un archivo:
  - cargando, con un esqueleto de su tamaño;
  - vacío (`stored=false`), con «No se pudo descargar el archivo»;
  - error, con reintentar;
  - parcial, cuando el formato no se reproduce y se ofrece descargar;
  - ideal.
  - _Requisitos: 6.1_
- [ ] **T019** `…::a11y`.
  - `axeViolations` sin fallos en cada formato.
  - Cada formato tiene un nombre accesible en los dos idiomas.
  - Con `prefers-reduced-motion`, el sticker animado queda quieto.
  - Las áreas táctiles miden 24×24 o más.
  - _Requisitos: 7.1–7.3_
- [ ] **T020** `console/lib/__tests__/download-proxy.test.ts`. Pasa `Range` hacia la API y devuelve `206` con `Content-Range`, `Accept-Ranges` y `Content-Length`.
  - _Requisitos: 1.1, 6.1_
- [ ] **T021** Playwright (`e2e/bandeja-formatos.e2e.ts`, sobre una API simulada como en `fabrica`).
  - La Bandeja con todos los formatos.
  - axe en wcag2a, aa, 21 y 22aa.
  - 360 px y 1920 px, zoom al 200 % y textos un 30 % más largos.
  - Claro y oscuro.
  - Ninguna petición del navegador a otro origen al abrir la conversación, salvo la imagen del post comentado.
  - _Requisitos: 6.3, 7.2, 7.3_
- [ ] **T022** `console/i18n`.
  - `no-orphan-keys`: sin claves dinámicas sueltas.
  - `words.test.ts`.
  - `inbox.message.unsent` dice «El cliente…».
  - _Requisitos: 7.1_

### Implementación

- [ ] **T023** `console/components/inbox/formats/*` y `message-bubble.tsx`, con los tokens de `@nexus/ui` y los iconos de `lucide-react`.
  - _Requisitos: 1.1–1.5, 2.1–2.4, 4.1, 6.1, 6.3, 6.4, 7.1–7.3_
- [ ] **T024** `console/lib/backend/inbox.ts` (tipos) y `lib/download-proxy.ts` (rangos).
  - _Requisitos: 1.1, 5.2_
- [ ] **T025** `console/i18n/lanes/inbox.ts`: las claves nuevas y el texto de borrado.
  - _Requisitos: 7.1_
- [ ] **T026** La línea discreta del motivo sin respuesta, junto al mensaje, en palabras.
  - _Requisitos: 4.1_

---

## Fase 3: Móvil 1.4.0 (P1)

### Pruebas (en rojo primero)

- [ ] **T027** `mobile/__tests__/version.test.ts`: la versión es 1.4.0 y la política `appVersion` se mantiene.
  - _Requisitos: 8.1_
- [ ] **T028** Pruebas de jest de los formatos (`bubble`, `hilo` y `bandeja`).
  - Un caso por formato.
  - El sticker tiene nombre y no dice «undefined».
  - El documento usa su mime.
  - El vídeo y el audio, con el reproductor simulado.
  - Los cinco estados.
  - Etiquetas accesibles en los dos idiomas.
  - _Requisitos: 1.1, 6.1, 7.1_

### Implementación

- [ ] **T029** Instalar `expo-video` con `npx expo install expo-video`.
  - Leer el `LICENSE` del paquete instalado, citar su párrafo en `plan.md` y añadirlo a `research.md` del móvil.
  - Comprobar que el lockfile raíz no cambia.
  - _Requisitos: 8.1_
- [ ] **T030** Comprobar en el simulador de iOS y en el emulador de Android que `expo-video`:
  - reproduce desde la API con `headers`, con rangos, y salta;
  - reproduce una nota de voz sin vista.

  Si no acepta `headers`, se usa el plan B de D5. Si no sirve para el audio, se pregunta a Luis por `expo-audio` (decisión 7).
  - _Requisitos: 1.1, 8.1_
- [ ] **T031** `mobile/src/components/inbox/formats/*` y `bubble.tsx`: la 1.4.0 en `package.json` y `app.config.ts`, con un comentario de la subida.
  - _Requisitos: 1.1–1.5, 6.1, 7.1–7.3, 8.1_
- [ ] **T032** Maestro: `e2e/bandeja-formatos.yaml`, que abre un vídeo, lo reproduce y salta.
  - _Requisitos: 8.1_
- [ ] **T033** `verify.sh mobile` en verde.
  - Después, EAS staging a TestFlight y a Play interno para probarla.
  - La salida a producción en tiendas espera a que la API de producción tenga la 103.
  - _Requisitos: 8.1, 8.2_

---

## Fase 4: Panel (P2)

- [ ] **T034** `apps/admin/src/components/conversation/__tests__/message-bubble.test.tsx`.
  - Enseña el formato y el texto legible.
  - Sin `[${kind}]` propio.
  - El contenido en crudo sigue visible en un detalle plegado, para diagnóstico.
  - _Requisitos: 9.1_
- [ ] **T035** `apps/admin/src/components/conversation/message-bubble.tsx` y `lib/backend.ts`.
  - _Requisitos: 9.1_

---

## Fase 5: Cierre

- [ ] **T036** Documentación, en el mismo commit que su código:
  - `docs/consola-lite.md`: la Bandeja;
  - `docs/app-movil.md`: la 1.4.0, `expo-video` y los rangos;
  - `docs/admin.md`.
  - _Requisitos: —_
- [ ] **T037** Puertas de UI en la consola, el móvil y el panel:
  - `ui-states-checklist`;
  - `a11y-audit`;
  - `responsive-audit`;
  - `design-tokens`;
  - el `design-reviewer`, si existe.

  Además, `/cso` sobre la ruta de archivos con rangos.
  - _Requisitos: 6.1, 7.1–7.3_
- [ ] **T038** `./scripts/verify.sh` completo: `lint`, `py`, `js` y `mobile`.
  - _Requisitos: —_
- [ ] **T039** Staging, con mensajes reales de cada formato por WhatsApp e Instagram.
  - La consola en Safari y en Chrome, con vídeo y saltos.
  - La 1.4.0 de TestFlight y de Play interno.
  - La 1.3.1 sigue funcionando con la API nueva.
  - _Requisitos: CE de la spec, 5.2_

## Dependencias

| Qué | Depende de |
|---|---|
| Fase 1 | La Fase 2 de la 102 |
| Fases 2, 3 y 4 | T011 y T016 |
| Fases 2 y 3 | Nada entre sí: pueden ir en paralelo |
| T033 | T030 |
| Salida a tiendas | La API de producción, después de pasar a `main` |
