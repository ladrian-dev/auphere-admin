# Bug Fix: el enlace de Instagram y Messenger no se encuentra en el agente

- **Slug**: enlace-de-instagram-y-messenger-escondido
- **Date**: 2026-12-07

## Changes

- `apps/console/src/components/builder/connect-method-dialog.tsx` (nuevo): los pasos «método» y «enlace», con «Compartir un enlace», «Atrás», «Cancelar» y «Conectar». Es un solo componente para todos los canales de Meta.
- `apps/console/src/components/builder/connect-whatsapp-dialog.tsx`: usa `ConnectMethodDialog`. Lo que se ve no cambia, y conserva sus modos y su velo.
- `apps/console/src/components/builder/connect-social-dialog.tsx` (nuevo): «Conectar Instagram» y «Conectar Messenger». Instagram con `page_config_id` pregunta cómo se entra (Página primero) y llama a `connect(kind, via)`.
- `apps/console/src/components/channels/meta-social-connect.tsx`: el hook expone `connect(kind, via)` además de `start`, que sigue usando la página antigua de Canales.
- `apps/console/src/components/builder/agent-channels.tsx`:
  - `pick()` abre `ConnectSocial`;
  - con un enlace pendiente de ese canal, avisa `channels.proto.linkPending`;
  - se quitan la línea de abajo y su diálogo.
- `apps/console/src/i18n/lanes/channels-proto.ts`: cuerpos nuevos de Instagram y Messenger (es/en); se quita `channels.proto.link.social.ask`.
- `docs/canales.md` y `specs/085-enlace-instagram-messenger/tasks.md`: dónde se crea el enlace en el agente.
- `apps/console/src/components/builder/__tests__/channel-connect.test.tsx`:
  - las dos pruebas de Instagram pasan por el diálogo;
  - tres nuevas: el enlace desde el diálogo, ya sin línea abajo; un pendiente avisa; Instagram con la Página elige la vía en el mismo diálogo.

## Verification

- `channel-connect.test.tsx`: 31 de 31.
- `agent-channels.test.tsx` y `channel-meta-social-copy.test.tsx`: en verde.
- `tsc --noEmit` de la consola sin errores.

## Puertas de UI en navegador (2026-12-08)

Consola local con la base `nexus_au`, agente Soporte de ADSL System, en Playwright con axe (WCAG 2.0, 2.1 y 2.2 A/AA y buenas prácticas). Se comprobó a 360 px, a 200 % (640×400), a 1920 px y con el texto un 30 % más largo.

**Estados recorridos**
- Método de Instagram, con las dos vías, y de Messenger, sin elegir.
- El paso del enlace.
- Sin respuesta del servidor: error.
- Cargando: `aria-busy`.
- Enlace creado.
- La tarjeta del pendiente, con «Crear otro enlace», «Cancelar» y «Revocar».
- Con un pendiente, «Conectar Instagram» avisa con un toast.

**Resultado:** 0 fallos serios o críticos de axe, nada se desborda y ningún objetivo mide menos de 24 px.
- La X mide 32×32.
- Los radios llevan su propio anillo de 2 px y cambian con las flechas.
- Escape devuelve el foco a «Conectar Messenger».

**Arreglado en las puertas**
- El foco se perdía en la página al cambiar de vista. Ahora va:
  - a «Copiar enlace», al crear el enlace;
  - al primer control del formulario, con «Crear otro enlace» o al revocar dentro del diálogo;
  - a «Crear otro enlace», con «Cancelar»;
  - a «Añadir otro canal» (o al asistente, si no hay números), al revocar la tarjeta.
  - Archivos: `owner-link-panel.tsx` y `agent-channels.tsx`, con su prueba en `agent-channels.test.tsx`.
- Sin respuesta del servidor, «Crear enlace» se quedaba ocupado: `settleAction` (registro `consola-congelada-tras-cambios`).
