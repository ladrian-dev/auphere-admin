# Contrato 043: procesos del worker, avisos y plantillas

**Estado: congelado el 2026-10-22.**

## Crons (familia `scheduler`, contrato de nombres)

Se declaran en `SCHEDULER_TASK_NAMES` y en `scheduler_tasks()` de
`apps/worker/src/nexus_worker/bootstrap.py`, y en `ALL_EXPECTED` de
`apps/worker/tests/unit/test_bootstrap_split.py`. Todos recorren clientes con
`reservation_settings`, cada uno en su `tenant_scoped_session`, con
`FOR UPDATE SKIP LOCKED`.

| Nombre | Tick | Qué hace |
|---|---|---|
| `reservations-cron` | 60 s | (1) encola confirmación/recordatorio a su hora (spec 091: dos avisos en Servicios, con franja sin avisos; ver más abajo); (2) Aforo: libera las no confirmadas 1 h antes; (3) pasa a `done` lo terminado; (4) caduca entradas de la lista; (5) abre ofertas de Aforo cuando hay sitio y gente que cabe |
| `reservation-outbox-cron` | 10 s | Envía `reservation_outbox`: texto dentro de la ventana de 24 h, plantilla aprobada fuera; sin plantilla o sin teléfono, `skipped` y evento `notify_failed`; un aviso automático fuera de sus 15 minutos o de la franja, `skipped` / `late` y `notice_skipped` (spec 091) |
| `reservation-offers-cron` | 15 s | Avanza candidatos al vencer su plazo; cierra ofertas vacías |
| `reservation-calendar-cron` (P3) | 120 s | Hasta 300 s por cliente. Por cada profesional y con su conexión: termina la autorización, lee el ocupado, escribe los «Ocupado» y los corrige si alguien los tocó en Google, y termina de desconectar a quien lo pidió Lee también el Google del negocio para quien aún no sincroniza (R12.13). |

Idempotencia: cada envío tiene `dedupe_key` único (`notice1:{id}:{epoch}` y `notice2:{id}:{epoch}`
en Servicios, uno por aviso y por hora de la reserva, spec 091; `ask:{id}:auto` en Aforo;
`ask:{reservation_id}:{n}`, `moved:{reservation_id}:{version}`…); cada
transición automática comprueba el estado dentro del candado.

## Cuándo sale cada mensaje al cliente final

| `kind` | Cuándo | Plantilla fuera de 24 h |
|---|---|---|
| `confirmation` | El negocio crea una reserva con teléfono y «avisar» | `reserva_confirmada` |
| `ask_confirmation` | Servicios: en el primer y el segundo aviso (spec 091) si `confirm_enabled` y está `pending` · Aforo: según `confirm_when`. También «Pedir confirmación» a mano | `reserva_pide_confirmacion` |
| `reminder` | Servicios: en el primer y el segundo aviso (spec 091) si `reminder_enabled` y no se pidió confirmación (si se pidió, ese mensaje ya recuerda) | `reserva_recordatorio` |
| `moved` | El negocio la mueve con «avisar» | `reserva_cambiada` |
| `cancelled` | El negocio o el sistema la cancela con «avisar» (incluido el cambio de modo y «liberar») | `reserva_cancelada` |
| `offer` | Oferta de la lista de espera | `reserva_hueco_libre` |
| `offer_won` / `offer_lost` | Respuesta a quien aceptó (le tocó / respondió tarde) | `reserva_confirmada` / sin plantilla (va en la ventana: la persona acaba de escribir) |

Lo que el agente reserva en la conversación lo confirma el propio agente en su
respuesta: no se encola `confirmation`.

> **Enmendado por la spec 091** (2026-12-03). Servicios: dos avisos (primero 12 a 72 h antes, 24 por
> defecto; segundo 2 a 12 h antes, 6 por defecto) en horas reales, cada uno con su interruptor, y
> una franja sin avisos por cliente (por defecto 21 a 8 h). Un aviso que cae en la franja sale a su
> final si aún falta 1 h para la cita; si no, no sale. No sale si la reserva se hizo o se movió
> después de su hora (`booked_after`), si el equipo pidió confirmación a mano desde 2 h antes de su
> hora (`asked_by_hand`), si su hora ya pasó más de 15 minutos o es ya la franja (`late`), o si el
> primero movido al final de la franja queda a menos de 2 h del segundo (`next_to_second`). Cada
> uno queda como fila `skipped` con su `skip_reason`, evento `notice_skipped` y log
> `reservas.notice.skipped`. Aforo: un aviso, `ask:{id}:auto`, sin franja y sin `booked_after`;
> solo la petición a mano y `late` lo frenan. Detalle en [`docs/reservas.md`](../../../docs/reservas.md).

## Plantillas

Las aprueba Meta en el número de cada cliente. **Se dan de alta solas** (requisito 15,
enmienda del 2026-11-08): `reservation-templates-cron` crea, en la WABA de cada cliente con
Reservas encendido y WhatsApp conectado, las que le falten, y las manda a revisión. Idioma
`es`, categoría `UTILITY`, variables con nombre. No recrea una que exista en cualquier estado
ni una rechazada: el partner recibe el aviso de Meta y Ajustes de Reservas la enseña con su
motivo. Variables con nombre:

| Nombre | Variables (BODY) | Texto de partida |
|---|---|---|
| `reserva_confirmada` | `nombre`, `negocio`, `cuando`, `detalle` | «Hola, {{nombre}}. Tu reserva en {{negocio}} quedó para {{cuando}} ({{detalle}}). Si necesitas cambiarla, escríbenos por aquí.» |
| `reserva_pide_confirmacion` | `nombre`, `cuando`, `negocio`, `detalle` | «Hola, {{nombre}}. Te esperamos {{cuando}} en {{negocio}} ({{detalle}}). ¿Nos confirmas que vienes? Responde SÍ o NO.» |
| `reserva_recordatorio` | `nombre`, `cuando`, `negocio`, `detalle` | «Hola, {{nombre}}. Te escribimos para recordarte tu reserva {{cuando}} en {{negocio}} ({{detalle}}). Si no puedes venir, avísanos por aquí y la cambiamos.» |
| `reserva_cambiada` | `nombre`, `negocio`, `cuando`, `detalle` | «Hola, {{nombre}}. Te avisamos de que tu reserva en {{negocio}} cambió: ahora es {{cuando}} ({{detalle}}). Si esa hora no te viene bien, escríbenos por aquí.» |
| `reserva_cancelada` | `nombre`, `negocio`, `cuando` | «Hola, {{nombre}}. Tu reserva en {{negocio}} para {{cuando}} quedó cancelada. Si quieres otra hora, escríbenos por aquí.» |
| `reserva_hueco_libre` | `nombre`, `negocio`, `cuando`, `detalle`, `minutos` | «Hola, {{nombre}}. Mensaje automático de {{negocio}}: se liberó un hueco {{cuando}} ({{detalle}}). ¿Lo quieres? Responde SÍ en los próximos {{minutos}} minutos y te lo reservamos.» |

Ningún texto lleva dos variables seguidas (`{{negocio}} {{cuando}}`): Meta suele rechazarlo por
formato, y una rechazada no se rehace sola (revisión del 2026-11-08). Cada variable lleva al menos 16 caracteres
de texto fijo: con menos, Meta rechazó en staging el recordatorio y el cambio por tener demasiadas
variables para su largo (code 100, subcode 2388293). El catálogo que se manda
a Meta es `services/reservations/templates.py`, y una prueba comprueba que sus variables son
las del outbox.

`detalle`: Servicios «Corte con Lucía»; Aforo «4 personas» (con la palabra del
tipo). `cuando`: «el jueves 23 a las 20:30».

## Push al negocio (spec 031 + 045)

Tipos nuevos en `NOTICE_KINDS` y en los CHECK de `client_phones.notice_kinds`
y `client_push_events.kind`: `reservas.agent_change`, `reservas.cancelled_today`,
`reservas.waitlist_accepted`. `push_fanout._targets` exige el módulo `reservas`
para ellos. `dedupe_key`: `reservas.agent_change:{reservation_id}:{version}`,
`reservas.cancelled_today:{reservation_id}`, `reservas.waitlist_accepted:{offer_id}`.

Entrega (`services/push_payloads.KIND_CONFIG`): los tres salen por el canal de
Android `reservations_v1` y la categoría de iOS `reservations`, los que crea la
app; interrupción `active`. Prioridad de FCM `high` para `agent_change` y
`cancelled_today`, `normal` para `waitlist_accepted`. Ruta del aviso:
`auphere-customers://reservas/{booking_id}`.

Textos (`services/push_texts.py`), sin nombre del cliente final:

| Tipo | Título | Cuerpo |
|---|---|---|
| `reservas.agent_change` | «Reserva nueva» / «Reserva cambiada» | «El agente reservó para el jueves 23 a las 20:30 · 4 personas» |
| `reservas.cancelled_today` | «Cancelación de hoy» | «Se liberó la reserva de las 20:30 · 4 personas» |
| `reservas.waitlist_accepted` | «Lista de espera» | «Alguien aceptó el hueco de las 10:00» |

## Avisos del paso a Reservas (revisión del 2026-11-05)

`reservas.pass_not_ready` (partner, `warning`, campana y correo, una vez por cada conjunto de razones),
con `{external_client_ref, reasons}`. `reasons`: `reservas_off`, `hours_missing`, `no_staff`,
`no_services`, `no_bookable_service`, `no_capacity`, o `pass_failed` si el paso se deshizo. Se emite en
el paso automático de cada despliegue: el agente sigue como estaba (R11.4).
