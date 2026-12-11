# Plan de implementación: la Bandeja muestra cada formato

**Rama**: `102-cuando-responder` (con la 102 y el bug de la ubicación) | **Fecha**: 2026-12-10 | **Spec**: [spec.md](spec.md)

**Entrada**: `specs/103-bandeja-multiformato/spec.md` (enmendada el 2026-12-10). Datos del código: [research.md](research.md). Depende de las columnas de la 102: `kind`, `details`, `edited_at`, `deleted_at` y `no_reply_reason`.

## Resumen

Una sola función de la API decide cómo se lee cada mensaje: su formato, un texto legible y los datos que se pueden enseñar. La usan todos los sitios donde una persona lee un mensaje:

- el hilo y la lista de la Bandeja;
- el aviso push;
- el panel.

Para los mensajes antiguos, saca lo mismo traduciendo la marca al leerla, sin migrar datos.

Sobre esa vista:

- **Consola**: pinta cada formato con sus cinco estados.
- **Archivos**: la ruta de archivos aprende a servir rangos, que el vídeo necesita en Safari y en iOS.
- **Móvil**: sale la versión 1.4.0 por tiendas, con `expo-video` para el vídeo y el audio.
- **Panel**: enseña el formato y el texto legible.

## Contexto técnico

- **Lenguajes:** Python 3.11 (API) y TypeScript (consola y panel con Next.js 16 y React 19; móvil con Expo SDK 58 y React Native 0.88).
- **Dependencia nueva:** `expo-video` **58.0.12, fijada sin `~`**, solo en `apps/mobile` (T029, 2026-12-11; el lockfile de la raíz no cambia). `npx expo install` escribió `~58.0.12` y resolvió 58.0.14, cuyo framework precompilado de iOS importa `AnyModule._classTypes` de un ExpoModulesCore más nuevo que el 58.0.24 de expo 58.0.17: la app moría al arrancar (dyld, antes de cualquier JavaScript). La 58.0.12 es la que lista expo 58.0.17 y sus 197 símbolos de ExpoModulesCore existen (comprobado con `nm`). Se mueve solo junto a `expo`. Licencia MIT, del repositorio expo/expo. El `LICENSE` del paquete instalado (`apps/mobile/node_modules/expo-video/LICENSE`) dice: «The MIT License (MIT) Copyright (c) 2015-present 650 Industries, Inc. (aka Expo) Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the "Software"), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software…». No es AGPL. La fila está en la tabla de licencias de la app (`specs/031-auphere-customers-movil/research.md`, 2026-12-11).
- **Almacenamiento:** sin migración. Lee las columnas de la 102.
- **Pruebas:**
  - pytest para la API y el aislamiento;
  - Vitest con Testing Library y `axeViolations` en la consola y el panel;
  - Playwright con axe y la API simulada (patrón `fabrica.config.ts`) en la consola;
  - jest-expo con RNTL 14 en el móvil (`fireEvent` con `await`), más un flujo de Maestro para el vídeo.
- **Plataforma:**
  - la API, en AWS ECS;
  - la consola y el panel, en Vercel;
  - el móvil, por EAS a TestFlight, Play interno y después a producción.
- **Restricciones:**
  - nada de recursos de fuera que elija el cliente (6.3);
  - los enlaces solo `http(s)`, con `rel="noopener noreferrer"` (6.4);
  - el código de un OTP no se enseña nunca;
  - `text` de `ThreadItemOut` no cambia de nombre, porque lo fija el barrido de aislamiento.

## Decisiones de diseño

- **D1. `format`, no `kind`.**
  - `ThreadItemOut.kind` ya es el tipo de evento, y lo leen el móvil y la consola.
  - El tipo del mensaje se llama `format` en la API y en los dos clientes.
- **D2. Una función de lectura**, `api/services/message_view.py`, que devuelve `MessageView(format, readable, details, preview)`.
  - Con `kind`, usa `kind` y `details`.
  - Sin `kind`, traduce la marca: es la lista R12 de `research.md`, y usa `nexus_channels.markers` para reconocerla.
  - `_readable`, `_preview`, `push_texts` y el `MessageOut` del panel pasan por ella.
  - `text` sigue dando un texto legible, para las apps que ya están instaladas (5.2).
- **D3. Las reacciones van sobre su mensaje.**
  - El hilo pone en `reactions` de cada mensaje la última reacción de cada autor. Las quitadas no salen.
  - Las filas de reacción **siguen saliendo** como hoy, con `format="reaction"` y un `text` legible («Reaccionó ❤ a un mensaje»). Así la 1.3.1 no pierde nada (5.2, CE-004).
  - La consola y la 1.4.0 no las pintan como burbuja: las enseñan sobre su mensaje.
- **D4. La cita se resuelve dentro de la conversación**, por `context_message_id` contra `provider_message_id` en la misma `conversation_id`.
  - Sin resultado, sale «Mensaje anterior».
  - Si el citado está borrado, sale «Mensaje eliminado», sin su texto.
- **D5. Rangos en la ruta de archivos.**
  - El almacenamiento gana `get_object_range`.
  - `read_media` responde `206` con `Content-Range`, `Accept-Ranges: bytes` y `Content-Length`. Sin `Range`, responde `200` como hoy.
  - El proxy de la consola pasa `Range` hacia la API, y `Content-Range`, `Accept-Ranges` y `Content-Length` de vuelta, conservando el `status`.
  - El vídeo del móvil va a la API con cabeceras (si `expo-video` no admite `headers` en el SDK 58, el plan B es un enlace firmado de corta vida; se decide en T030).
- **D6. Mapa** con `https://www.google.com/maps/search/?api=1&query=<lat>,<lon>`, construido con las coordenadas validadas de `details`, nunca con texto del cliente.
- **D7. Push**: `push_fanout.compose` usa `MessageView.preview`. `_last_inbound` se salta las reacciones, las ediciones y los borrados.
- **D8. Copia de las historias** (6.2): `story_mention` y la respuesta a una historia con archivo pasan a `media_kind` con id `url:`, por la descarga de siempre (lista de hosts de `graph.py`).

## Comprobación de la constitución

*Puerta antes de la Fase 0, vuelta a comprobar después del diseño: verde.*

| # | Principio | ¿Cumple? | Prueba o justificación |
|---|---|---|---|
| I | Aislamiento entre tenants | ☑ | La cita y las reacciones se resuelven dentro de la conversación, que ya está bajo RLS. Las rutas no cambian de alcance. Pruebas: el barrido de `test_console_scope.py` (`format`, `details` y `quote` solo bajo `/console/lite/inbox/`) y un caso nuevo, `test_103_quote_scope.py`: una cita a un mensaje de otra conversación no se resuelve. |
| II | Corte por superficie de confianza | ☑ | Superficie `0`. Ni rutas ni páginas nuevas. La de archivos gana rangos dentro de su alcance. |
| III | Lo leído es dato, nunca instrucción | ☑ | Lo que manda el cliente se pinta como texto. Los enlaces solo `http(s)`, sin vista previa. El mapa se construye con números. |
| IV | Acción consecuente con persona y auditoría | ☑ | Solo lectura. |
| V | Estados honestos; la ausencia se diseña | ☑ | Cinco estados por archivo (6.1). Motivos sin respuesta visibles (4.1). Un no soportado dice qué es. |
| VI | Por API, nunca navegando la consola | ☑ | Todo sale de la API de la Bandeja. |
| VII | Test primero, sin `skip` | ☑ | Cada criterio tiene su prueba en `tasks.md`. |
| VIII | Licencias | ☑ | `expo-video` 58.0.12: MIT (expo/expo), `LICENSE` del paquete instalado citado arriba (T029). |
| IX | La KB es dueña del porqué | ☑ | `[[research/2026-12-10-responder-cuando-toca]]`. |

### Las tres puertas que comprueba `/speckit-tasks`

| Puerta | Respuesta | Tarea que la cubre |
|---|---|---|
| **Aislamiento** | Garantía 1: la cita no cruza conversaciones, y los campos nuevos con cuerpo solo salen bajo la Bandeja. | T008 y el barrido de `test_console_scope.py` (T009). |
| **Licencias** | `expo-video`, MIT. | T029. |
| **Medidor** | Nada. Leer no se cobra. | No aplica. |

## Estructura

```text
apps/api/src/nexus_api/
├── services/message_view.py              # NUEVO: formato, texto legible, datos, resumen; marcas antiguas
├── services/inbox_view.py                # thread/list con la vista, reacciones agrupadas, cita, motivos
├── api/console/lite/inbox.py             # ThreadItemOut: format, details, quote, reactions, no_reply_reason, edited, deleted; media ampliado
├── api/console/lite/inbox_media.py       # 206 / Range
├── services/media_storage/storage.py     # get_object_range
├── services/push_fanout.py · push_texts.py
└── schemas/conversation.py               # MessageOut.format y readable (panel)
apps/console/src/
├── components/inbox/message-bubble.tsx   # se parte por formato:
├── components/inbox/formats/*.tsx        # NUEVO: image, sticker, audio, video, document, location, contacts, reply, order, shared, story, unsupported
├── lib/backend/inbox.ts · lib/download-proxy.ts
└── i18n/lanes/inbox.ts
apps/mobile/
├── package.json · app.config.ts (1.4.0) · __tests__/version.test.ts
├── src/components/inbox/bubble.tsx y formats/*
├── src/api/openapi.json · schema.gen.ts · src/i18n/lite.gen.ts (pnpm gen)
└── e2e/bandeja-formatos.yaml             # NUEVO (Maestro)
apps/admin/src/components/conversation/message-bubble.tsx · lib/backend.ts
docs/consola-lite.md · docs/app-movil.md · docs/admin.md
```

## Orden de entrega

1. **API:**
   - la vista y las marcas antiguas;
   - el hilo con reacciones, cita y motivos;
   - la lista y el push;
   - los rangos;
   - el panel.
2. **Consola:** los formatos, los estados, los textos, las pruebas con axe y Playwright.
3. **Móvil:**
   - instalar `expo-video` con su licencia;
   - la 1.4.0 con los formatos;
   - el esquema y los textos regenerados;
   - jest y Maestro en el simulador;
   - después, EAS a TestFlight y a Play interno.
4. **Cierre:**
   - las puertas de UI (estados, a11y, responsive y tokens) en la consola, el móvil y el panel;
   - `/cso`, por la ruta de archivos;
   - `verify.sh` completo, también `mobile`.
5. **Staging:** CE de la spec con mensajes reales de cada tipo.
6. **Producción:** la API sale con el paso de `develop` a `main`. Las tiendas, **después** (8.2).

## Seguimiento de la complejidad

| Complejidad | Por qué hace falta | Alternativa más simple descartada |
|---|---|---|
| Rangos en almacenamiento, API y proxy | Sin `206`, Safari y AVPlayer no reproducen el vídeo, y Chrome no deja saltar. | Descargar el vídeo y abrirlo fuera, como hoy. Es lo que Luis pidió cambiar. |
| Módulo nativo (versión por tiendas) | Una OTA no puede añadir `expo-video`. | Abrir el vídeo con el menú de compartir, como hoy. Mismo motivo. |
