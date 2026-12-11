# Bug Assessment: pantallas antiguas dentro de la consola y «volver» que no vuelve

- **Slug**: navegacion-pantallas-antiguas-y-volver
- **Created**: 2026-12-07
- **Source**: ticket AU-8 del panel (2026-12-04 13:21 UTC, desde `/schedules`, build 075687a). Abierto por Auphere Internal Partner: «aún siguen apareciendo páginas antiguas dentro de los flujos de la app, y al volver en ciertas partes te retorna al principio de otra vista, la cual no era la anterior». Luis pidió resolverlo de raíz, con buenas prácticas de software y seguridad.
- **Verdict**: valid
- **Severity**: medium. Nadie pierde datos, pero la consola lleva a pantallas que el partner ya no reconoce y «volver» lo saca de donde estaba.

## Lo que pasa

**Pantallas antiguas**
- Si `/console/me` fallaba o tardaba, el marco y las páginas del cliente caían en silencio a la consola de antes: `console-frame.tsx` y `clients/[ref]/data.ts`. Desde la migración 0204 todos los partners están en la nueva.
- Pantallas de la nueva enlazaban a las de antes:
  - «Necesita tu atención» (`services/attention.py`): «Arreglar» y «Conectar canal» llevaban a `/clients/{ref}/channels`.
  - El copiloto: las citas de herramientas y de conocimiento.
  - La revisión: «Ir a Conectores».
  - «Verlas en Negocio» del conocimiento del agente.
  - La vuelta de la página de una conexión.
  - La redirección de un canal sin agente.
  - El correo de «falta conectar WhatsApp».
- Dos correos de modelos llevaban a `/agentes`, que no existe.

**«Volver»**
- `ShellBackButton` iba siempre a la miga anterior, por decisión del 2026-10-28 («un enlace, no `history.back()`»). Desde Rutinas a un agente, volver acababa en la pestaña Agentes del cliente: «el principio de otra vista».
- La pestaña del agente no iba en la dirección. Al volver a él desde otra pantalla o al recargar, se perdía.
- Rutinas no tenía migas ni flecha (`crumbsFor` devolvía `[]`), y nada lo comprobaba.

## Lo que no es

- **No es un problema de aislamiento.** Los registros del 4-dic muestran 404 de `/console/clients/barberia-demo-app-review` desde una pestaña abierta con la sesión de otro partner. Es la pestaña antigua de AU-5, que ya arregla `TabGuard`.
- La consulta de avisos filtra por el `partner_id` del principal y, para una persona de cliente, también por su cliente (`api/console/notifications.py`, `_visible`). Los enlaces se calculan al leer, no se guardan.

## Inventario de las pantallas de antes

En `docs/console.md`, «Las pantallas de la consola de antes». Solo el Playground tiene en la nueva un sitio completo. El resto hace cosas que la nueva todavía no tiene, y se queda:
- revisores de pagos, horario y mensaje fuera de horario;
- habilidades y catálogo del sector;
- prueba de envío;
- lista de conversaciones del cliente;
- lista de integraciones del cliente;
- medidor del prompt;
- Teammate del cliente.
