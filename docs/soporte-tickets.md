# Tickets de partners

Lo que existe hoy (spec 087, 2026-12-01). El porqué y las decisiones están en la KB,
`research/2026-12-01-tickets-de-partners.md`; el contrato, en
`specs/087-tickets-de-partners/contracts/support-api.md`.

## Qué es

Un partner cuenta un fallo, una idea o una pregunta desde cualquier vista de la consola: los
auriculares de la barra superior abren «Nuevo ticket». Lo sigue en **Soporte**
(`/soporte` y `/soporte/AU-n`). El equipo de Auphere lo recibe, lo responde y lo lleva en la
bandeja **Tickets** del panel, donde también abre tickets internos o en nombre de un partner.
Es el mismo ticket a los dos lados.

El Companion abre tickets por el mismo camino (`source = companion`).

## Quién ve qué

| | Partner | Equipo (panel) |
|---|---|---|
| Sus tickets visibles | Todo su equipo (los cinco roles, `partner:read`) | Todos |
| Tickets internos y ocultos | Nunca, por ninguna vía | Todos |
| Notas internas | Nunca | Todas |
| Prioridad, asignación, etiquetas, fecha límite | No | Sí |
| Estado «Bloqueado» | Lo lee como «En curso» | Sí |

Las personas de un cliente (consola de customers y app) no tienen Soporte.

En el panel, leer es el permiso `read` de la spec 079 y escribir (responder, anotar, cambiar,
crear) es `operate`: admin y qa_operator. Toda llamada lleva `X-Operator-Id`. Un ticket solo
se asigna a quien puede trabajarlo: un operador habilitado con `operate`; un viewer no aparece
en la lista de «Asignado» y la API rechaza asignárselo.

## Aislamiento, en la base

- `tickets`: la política del partner es `partner_id = GUC AND partner_visible`. Un ticket sin
  partner (interno) nunca la cumple.
- `ticket_messages`, `ticket_attachments`, `ticket_events` y `ticket_reads` heredan esa
  visibilidad por `EXISTS` sobre `tickets`: lo que cuelga de un ticket oculto no llega.
- `ticket_internal_notes` solo tiene la política de administración.
- `ticket_uploads` (imágenes en espera, 24 h) es de su partner.
- Ninguna fila de auditoría de un ticket lleva `target = partner:…` (la Auditoría del partner
  no las enseña); la única es `console.support.ticket_opened`, que escribe el propio partner.

Pruebas: `tests/isolation/test_087_*.py`, incluido el barrido que pide todas las rutas GET
de la consola buscando una cadena que solo conoce el equipo.

## Estados

| Tipo | Equipo | Partner |
|---|---|---|
| Fallo, pregunta, tarea | Nuevo, En curso, Bloqueado, Esperando al partner, Resuelto, Cerrado | Recibido, En curso, Esperando tu respuesta, Resuelto, Cerrado |
| Idea | Nueva, En valoración, Planificada, Disponible (con enlace), Descartada | Recibida y las mismas |

- El partner reabre al responder en «Esperando tu respuesta» o «Resuelto», puede marcar como
  resuelto, y en un resuelto cerrarlo o decir que sigue pasando. En uno cerrado no se responde:
  se abre otro enlazado.
- Una idea de F4 ya cerrada queda «Cerrada» (F4 no sabía si salió o se descartó); el equipo no
  puede poner ese estado.
- Un ticket visible no se vuelve a ocultar; uno oculto se puede mostrar al partner.

## El reloj de SLA

Lunes a viernes, 9:00–18:00 hora de Madrid, sin festivos (`services/support_tickets/sla.py`).
Fallo que bloquea: 4 horas laborables. Otro fallo o una pregunta: el final del siguiente día
laborable. Ideas y tareas: sin reloj. Corre desde que el partner escribe hasta la siguiente
respuesta pública de Auphere; se para al esperar al partner y al resolver. La bandeja se ordena
por él: lo vencido primero.

## Avisos: sin correo

Ningún ticket manda correo, en ninguna dirección (D6). Al partner le avisan la campana
(`support.reply`, `.waiting`, `.resolved`, `.closed`, `.idea_status`, `.reminder`,
`.opened_by_auphere`, que llevan a `/soporte/AU-n`) y un punto en los auriculares mientras tenga
respuestas sin leer. Lo que hace el propio partner no le avisa. El equipo se entera por el
número de «Tickets» del menú del panel: los nuevos sin asignar. Se mantiene la línea de log
`console.support.ticket_opened`.

## Capturas

- Pegar (⌘V), arrastrar, elegir archivo o «Capturar esta pantalla» (snapDOM, cargado al
  capturar). La captura deja fuera el diálogo y tapa con un bloque sólido todo lo marcado
  `data-private` en la consola: teléfonos, nombres y mensajes de clientes finales.
- El editor (konva, cargado al abrirlo): flecha, recuadro, texto, tapar (opaco, nunca
  desenfoque) y recortar; todo con el teclado. Se aplana en el navegador antes de subir.
- Cada imagen se sube sola (Vercel corta a 4,5 MB): el navegador la limita a 2560 px y 4 MB; la
  API comprueba los bytes, acepta solo PNG, JPEG o WebP de hasta 5 MB, y la vuelve a codificar
  sin metadatos (Pillow). Se sirven por la API, con la sesión, nunca con una URL del cubo.
- Las notas internas no llevan imágenes.

## El ciclo de vida (worker)

`support-ticket-lifecycle`, cada 15 minutos, en la familia del planificador:

1. Recordatorio a los 3 días esperando al partner, una vez por espera.
2. A los 7 días esperando, pasa a Resuelto; a los 7 días resuelto, a Cerrado. Con su aviso.
3. **Retención (D7):** 90 días después de un estado final, se borran las capturas del
   almacenamiento y de la base; el texto se queda y el ticket lo dice. Un borrado que falla se
   reintenta en la siguiente pasada.
4. Las imágenes en espera de más de 24 h se borran.

Ideas, tickets ocultos e internos no reciben recordatorios ni cierres automáticos. Cada paso es
un `UPDATE … WHERE … RETURNING`: dos pasadas a la vez no repiten nada.

## Dónde está el código

- API: `services/support_tickets/` (estados, SLA, imágenes, apertura, partner, equipo, avisos,
  ciclo), `api/console/support.py`, `api/admin/tickets.py`, migración `0246`.
- Worker: `streams/support_ticket_cron.py`.
- Consola: `components/support/`, `app/(console)/soporte/`, `app/api/support/`.
- Panel: `app/(dashboard)/tickets/`, `components/tickets/`, `app/api/tickets/`.
- Compartido: `packages/ui/src/lib/normalize-image.ts`, la pasada por lienzo (2560 px, 4 MB)
  que hacen la consola y el panel antes de subir una imagen: los dos van detrás del límite de
  4,5 MB por petición de Vercel.
