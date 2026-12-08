# Bug Assessment: el enlace de Instagram y Messenger no se encuentra en el agente

- **Slug**: enlace-de-instagram-y-messenger-escondido
- **Created**: 2026-12-07
- **Source**: ticket AU-1 del panel (Auphere Internal Partner, 2026-12-04 13:01 UTC, «le impide trabajar»), con captura de Canales del agente.
- **Verdict**: valid (se aparta de la spec 085 R1)
- **Severity**: high (bloquea al partner)

## Report

> Necesitamos poder compartir el link de conexión de los canales de Messenger e Instagram por una url a los clientes, ya que actualmente solo pueden conectar su Instagram y su Messenger directamente desde la consola.

## Symptom

En Canales del agente, «Conectar» en Instagram o Messenger abre la ventana de Meta sin preguntar. El enlace para el dueño existe (spec 085, en prod desde el 2026-11-29), pero está en una línea aparte («¿Prefieres que lo conecte el cliente?») debajo de las siete tarjetas, que a 1920×999 queda fuera de la vista.

Lo esperado, según la 085 R1 y la petición de Luis («replicar el mismo flujo que tiene WhatsApp»): «Conectar» abre el diálogo del canal, como «Conectar WhatsApp», con «Compartir un enlace» dentro.

## Suspected Code Paths

- `apps/console/src/components/builder/agent-channels.tsx`:
  - `pick()` llama a `social.start(kind)` directamente;
  - la fila `data-slot="social-owner-links"` va bajo la rejilla.
- `specs/085-enlace-instagram-messenger/tasks.md`, «Dónde ofrece el enlace el agente»: la decisión se tomó sin Luis.

## Root Cause Hypothesis

Confianza alta. Para no añadir un paso a la conexión, la 085 puso el enlace fuera del diálogo. El resultado son dos flujos para lo mismo: el de WhatsApp, con diálogo, y el de Instagram y Messenger, sin él.

## Proposed Remediation

- Sacar del diálogo de WhatsApp los pasos «método» y «enlace» a un componente común (`ConnectMethodDialog`).
- Usarlo para Instagram y Messenger (`ConnectSocial`). Instagram con la configuración de la Página pregunta ahí cómo se entra; antes lo hacía con otro diálogo.
- Bloquear con un enlace pendiente igual que WhatsApp.
- Quitar la línea de abajo.
