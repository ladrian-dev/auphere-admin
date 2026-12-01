# Investigación: tickets de partners (spec 087)

Cada decisión con su razón y lo que se descartó. La investigación de producto (construir o
integrar, referencias, D1–D8) está en la nota de KB `[[research/2026-12-01-tickets-de-partners]]`
y en el artifact; aquí solo va lo técnico.

## R1 — Librerías: snapDOM y konva, sin react-konva

**Decisión:** `@zumer/snapdom@3.7.6` para capturar la vista y `konva@10.9.1` para el editor,
usado de forma imperativa dentro de un componente cliente. Versiones exactas, las dos con más de
dos semanas publicadas (3.7.6 el 2026-11-15; 10.9.1 el 2026-10-31). Ninguna de las dos tiene
dependencias; konva declara `canvas`, `skia-canvas` y `@napi-rs/canvas` como pares **opcionales**
(solo para Node) y no se instalan.

**Licencias (§VIII), leídas enteras.** Las dos son la MIT estándar:

- konva 10.9.1, `LICENSE`: «Modified work Copyright (C) 2014 - present by Anton Lavrenov (Konva)
  — Permission is hereby granted, free of charge, to any person obtaining a copy of this software
  […] to deal in the Software without restriction, including without limitation the rights to
  use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software».
- @zumer/snapdom 3.7.6, `LICENSE`: «Copyright (c) 2025 ZumerLab — Permission is hereby granted,
  free of charge, […] to deal in the Software without restriction».

La única condición es conservar el aviso de copyright, que viaja dentro del paquete.

**Por qué no react-konva** (cambia lo que decía la propuesta). react-konva 19.2.7 acepta React
^19.2.0, pero **trae su propio `react-reconciler` 0.33.0**, el de React 19.2. En producción la
consola no ejecuta la React 19.2.4 de `package.json`: Next 16.2.11 sirve el App Router con su copia
vendida, una 19.3 canary. Un reconciliador de una versión de React con el núcleo de otra es
exactamente el desajuste que React no garantiza (los renderizadores leen sus internos
compartidos). react-konva 19.3 exige React ^19.3.0, que no tenemos en `package.json`. El editor es
un lienzo autocontenido (cinco herramientas, una capa de marcas, exportar), así que konva
imperativo dentro de un `useEffect` es poco código y elimina el problema y una dependencia.

**Descartados:** html2canvas (no entiende `oklch()`, issue 3269, sin versión desde 2022),
`getDisplayMedia` (permiso en cada captura, no tapa datos), tldraw (clave comercial), marker.js 3
(linkware), Filerobot (beta con styled-components), TOAST UI (archivado).

**Carga diferida (3.9):** las dos se cargan con `import()` dinámico al abrir el diálogo del
ticket, nunca en el resto de la consola.

**En la API: Pillow 13.0.0** (2026-10-16), para volver a codificar las imágenes (2.3). No estaba en
ningún `pyproject` (lo comprobó la exploración en `apps/api/uv.lock`). Licencia MIT-CMU, leída
entera: «Permission to use, copy, modify and distribute this software and its documentation for
any purpose and without fee is hereby granted, provided that the above copyright notice appears in
all copies, and that both that copyright notice and this permission notice appear in supporting
documentation». Permisiva; la única condición es el aviso, que viaja en el paquete. Se importa
**solo** dentro del módulo de subidas, para que el worker, que importa `nexus_api`, no la necesite.
`Image.MAX_IMAGE_PIXELS` se fija en 40 millones (una captura 8K son 33 M) para cortar bombas de
descompresión, y se decodifica con `Image.open(...).load()` dentro de un `try` que trata cualquier
error como «no es una imagen».

## R2 — Las imágenes viajan de una en una (límite de Vercel)

**Hecho:** la consola y el panel se despliegan en Vercel (`infra/README-console.md`), y una
función de Vercel acepta como mucho 4,5 MB de cuerpo por petición. Cinco capturas de hasta 5 MB
en la misma petición no caben nunca.

**Decisión:**

1. **El navegador normaliza cada imagen antes de subirla:** la pasa por un lienzo, la limita a
   2560 px en su lado largo y la codifica en WebP (calidad 0,9), o en PNG si así ocupa menos. Una
   captura de pantalla queda típicamente por debajo de 1 MB. Es el mismo paso que aplana las
   marcas del editor (3.6), así que no es código aparte.
2. **Cada imagen se sube sola** a una ruta de subida y queda «en espera»; el ticket o la
   respuesta se crean después con la lista de imágenes en espera. Una imagen en espera es de la
   persona que la subió y de su partner, y caduca a las 24 h.
3. **La API valida igual** (2.2, 2.3): 5 MB, PNG/JPEG/WebP por bytes mágicos, y vuelve a
   codificar. El navegador no es de fiar; la normalización solo hace que quepa.

**Por dónde pasan.** En la consola, por un *route handler* propio (como
`app/api/lite/inbox/attachments/[id]/route.ts`), no por una server action: la acción también es
una función de Vercel con el mismo límite, y el route handler deja leer el estado y el error de
la API tal cual. En el panel, que hoy solo habla JSON con la API (`call()` en
`apps/admin/src/lib/backend.ts`), se añade un route handler de subida y otro de descarga con
`routeOperator("operate")` y `routeOperator("read")`.

**Al servir los bytes**, el `pipe()` de `lib/download-proxy.ts` solo reenvía `content-type` y
`content-disposition`, y se pierden el `nosniff` y la CSP `sandbox` que pone la API. El route
handler de adjuntos de tickets los pone él mismo.

**Descartado:** subir directo a S3 con una URL firmada desde el navegador. Abre una superficie
nueva (un cubo que acepta escrituras del navegador del partner) y salta la validación del servidor
antes de que la imagen exista. Subir todo en la petición del ticket: no cabe.

## R3 — Visibilidad por el ticket padre, en la base de datos

**Decisión:** la política del partner sobre `tickets` pasa a ser
`partner_id = GUC AND partner_visible`. Las tablas que cuelgan de un ticket (mensajes, adjuntos,
eventos, lecturas) no repiten la condición con su propia columna: su política es
`EXISTS (SELECT 1 FROM tickets t WHERE t.id = <hija>.ticket_id)`. Dentro de la política, la
subconsulta sobre `tickets` se evalúa **con las políticas de `tickets`** para el mismo rol, así
que la hija hereda la visibilidad del padre sin copiarla. Las tablas hijas mantienen además la
política de administración (`app.is_admin`) que ya usa F4 (0101).

**Por qué:** hoy `ticket_events` tiene su propia política por `partner_id`. Con eso, ocultar un
ticket no ocultaría sus eventos: es el defecto «el arreglo donde se vio deja el defecto donde no
se miró» (§I). Una sola condición, en un solo sitio.

**Referencias entre tablas:** el adjunto apunta a su mensaje con una FK compuesta
`(message_id, ticket_id) → ticket_messages(id, ticket_id)`, para que un adjunto no pueda colgar
de un mensaje de otro ticket (memoria de la casa: una FK no pasa por la RLS).

## R4 — Notas internas en su propia tabla

**Decisión:** `ticket_internal_notes` tiene RLS forzada **solo con la política de
administración**. Con el GUC de un partner, cualquier consulta devuelve cero filas, también una
con un fallo de filtro. Sin adjuntos (spec, Clarificaciones).

**Descartado:** una columna `internal` en los mensajes con un filtro en la API. Un `WHERE`
olvidado bastaría para filtrar una nota.

## R5 — Estados

| Tipo | Estados (equipo) | Lo que ve el partner | Finales |
|---|---|---|---|
| Fallo, pregunta, tarea | `new`, `in_progress`, `blocked`, `waiting_on_partner`, `resolved`, `closed` | Recibido, En curso (también `blocked`), Esperando tu respuesta, Resuelto, Cerrado | `closed` |
| Idea | `new`, `under_review`, `planned`, `shipped`, `declined` | Recibida, En valoración, Planificada, Disponible, Descartada | `shipped`, `declined` |

Una sola columna `status` con un `CHECK` sobre la unión, y la regla de qué estados admite cada
tipo en el servicio, con su prueba. Transiciones:

- El partner: responder en `waiting_on_partner` o `resolved` → `in_progress`; «Marcar como
  resuelto» desde un estado abierto → `resolved`; en `resolved`, «Sí, cerrar» → `closed` y «No,
  sigue pasando» → `in_progress`. En un final no responde: abre otro enlazado.
- El equipo: cualquier estado válido para el tipo, salvo volver de un final.
- El sistema: `waiting_on_partner` 7 días → `resolved`; `resolved` 7 días → `closed`.

**Filas de F4:** `help` → `question` y `capability` → `idea`. Estados: `open` → `new`; `pending`
→ `in_progress` (o `under_review` en una idea); `closed` → `closed`, también en una idea, donde
queda como final heredado: F4 no sabía si salió o se descartó (spec, Clarificaciones). El CHECK
de la tabla ata cada estado a su tipo, y `closed` es válido en una idea solo para esas filas: el
servicio no deja que el equipo lo ponga.

## R6 — El reloj de SLA

**Decisión:** un módulo puro, sin base de datos, con dos funciones y sus pruebas:

- `add_business_hours(start, hours)`: suma horas dentro de lunes a viernes 9:00–18:00 en
  `Europe/Madrid` (cambios de hora incluidos, porque se calcula en hora local).
- `end_of_next_business_day(start)`: las 18:00 del primer día laborable **después** del día de
  `start` (abierto un viernes a las 10:00 → lunes 18:00; abierto un sábado → lunes 18:00).

El plazo nace de `(tipo, impacto)`: fallo que bloquea → 4 h laborables; otro fallo o pregunta →
siguiente día laborable; idea o tarea → sin reloj. El Companion conserva su `sla_for()`:
`business_hours` → 4 h, `next_business_day` → siguiente día, `best_effort` → sin reloj.

El ticket guarda `response_due_at`. Se fija cuando el partner escribe y no había ya un plazo
pendiente; se borra con la siguiente respuesta pública de Auphere, al pasar a
`waiting_on_partner` y al llegar a un estado resuelto o final. `first_response_at` guarda la
primera respuesta pública, para el «1.ª respuesta en 39 min» del detalle.

## R7 — Avisos

**Decisión:** tipos nuevos de `console_notifications`, con texto en `notif.kind.support.*` (es y
en) y enlace al ticket: `support.reply`, `support.waiting`, `support.resolved`, `support.closed`,
`support.idea_status`, `support.reminder`, `support.opened_by_auphere`. Los dos tipos de F4
(`support.ticket_opened`, `support.capability_requested`) reciben texto, porque sus filas siguen
en las campanas de hoy. Ninguno se emite con correo.

Abrir un ticket **deja de emitir** el aviso `support.ticket_opened` al propio partner (10.5): lo
abrió él. Por eso el Companion deja de comprobar su ticket en la campana y lo lee en Soporte (R9).

Las lecturas (el punto del icono de Soporte y la fila resaltada) son **por persona**, en
`ticket_reads`, porque la campana es del partner entero y el punto es de quien no ha leído.

## R8 — Sin correos

Se quitan las dos salidas de `api/console/support.py`: el `email=True` del aviso de apertura (que
mandaba el acuse a los dueños) y `_alert_auphere`, que mandaba `INTERNAL_ALERT` a
`support_alert_email`. Se conserva la línea de log `console.support.ticket_opened` (10.4).

`EmailKind.INTERNAL_ALERT` **se queda**: lo usa también `services/account_deletion.py`. El ajuste
`support_alert_email` solo lo usaba `support.py` y su prueba, y no está en la infraestructura: se
retira. En el mismo commit se actualizan:

- `specs/051-correos-con-oficio/contracts/catalogo.md` (filas de soporte y §20);
- `docs/correos.md`;
- `docs/companion/PLAN-CO-08.md` y `CONTRACT-V2.md` (donde dicen que el ticket avisa por correo);
- `services/email_notices.py` (la redacción de los avisos de soporte);
- `tests/unit/test_email_notices.py` (`SUPPORT_KINDS`);
- `tests/unit/test_support_internal_alert.py`, que pasa a probar que **no** sale correo.

`console_notifications.emit` necesita el rol dueño: las escrituras se ordenan como hoy en
`support.py` (avisos y auditoría primero, como dueño; después `apply_partner_to_session`), o se
usa `emit_detached`.

## R9 — El Companion, por el mismo camino

El Companion sigue llamando a `POST /console/support/tickets` con su cuerpo de siempre
(`category`, `topic`, `need`, `checked`, `alternative`, `bridge`), que se acepta como variante
**aditiva**: si el cuerpo trae `kind` y `title` es un ticket de la consola; si trae `category` es
uno del Companion. De `need` sale el título (primera línea, 120 caracteres) y de los cuatro campos
la descripción. Su comprobación (`verify_action`) pasa de leer `/console/notifications` a leer el
ticket por su `AU-n`.

## R10 — El contexto adjunto

El navegador manda: ruta, shell (v1 o v2), build, navegador y sistema (de `navigator.userAgent`
en el servidor no, en el cliente), tamaño de ventana, idioma, zona horaria, cliente que estaba
mirando y hasta 5 `x-request-id` de peticiones fallidas de los últimos 15 minutos. El servidor
añade, desde la sesión, rol, persona y partner, y descarta cualquier campo con esos nombres que
venga del navegador. Todo se guarda como datos (`jsonb` con claves cerradas y longitudes
acotadas) y el panel lo pinta como texto (8.9).

## R11 — Tapar lo privado al capturar

Los componentes de la consola que pintan teléfonos, nombres o mensajes de clientes finales llevan
`data-private`. snapDOM permite filtrar y transformar nodos al clonar; la captura sustituye el
contenido de cada nodo `data-private` por un bloque sólido del mismo tamaño. Es el patrón de
Sentry (`data-sentry-mask`), LogRocket y PostHog.

## R12 — Retención

**El almacenamiento no sabe borrar hoy:** `MediaStorage` (`services/media_storage/storage.py`)
tiene `put_inbound`, `put_outbound`, `presign_get` y `get_object`, y la retención de la bandeja
solo pone la clave a NULL. Se añaden `put_object(key, content, content_type)` (para el prefijo
`support/`, que no es de un tenant) y `delete_object(key)` a la clase abstracta, a S3 y a la de
memoria. El rol de las tareas ya tiene `s3:DeleteObject` sobre el cubo de medios
(`infra/terraform/20-services/cluster_iam.tf`): no hay cambio de infraestructura.

Un trabajo periódico del worker borra los adjuntos de los tickets que llevan 90 días en un estado
final: primero el objeto del almacenamiento, después la fila, y deja una línea de auditoría por
ticket. Si el almacenamiento falla, la fila se queda y la siguiente pasada lo reintenta (13.3).
El mismo trabajo borra las imágenes en espera de más de 24 h, envía los recordatorios y hace los
cierres automáticos, cada paso idempotente por condición en el `UPDATE` (5.7).

**En el worker**, el trabajo es `support-ticket-lifecycle` en la familia del planificador
(`SCHEDULER_TASK_NAMES` de `apps/worker/src/nexus_worker/bootstrap.py`), que ya corre bajo el
candado de líder `nexus:scheduler`. Va en **tres** sitios a la vez: `SCHEDULER_TASK_NAMES`, el
`_spawn` de `scheduler_tasks` y `ALL_EXPECTED` de `apps/worker/tests/unit/test_bootstrap_split.py`.
Es el contrato que rompió la tubería dos veces. Abre su sesión como dueño con
`apply_admin_to_session` (lee todos los tickets por la política de administración) y emite los
avisos con `console_notifications.emit`, que exige el rol dueño.

## R13 — Identidad y permisos en el panel

Las escrituras de tickets en `/admin/*` exigen `X-Operator-Id` de un operador habilitado (como
`require_enabled_operator`) **y** el permiso `operate` de la spec 079 (`has_permission`). Las
lecturas exigen el operador para «Míos» y el permiso `read`. La firma ante el partner es el nombre
de pila (primera palabra de `display_name`) + «de Auphere», o «Equipo de Auphere».

## R14 — Lo que ya vigila el aislamiento, y cómo entra lo nuevo

- **`tests/isolation/test_console_scope.py`** enumera todas las `APIRoute` de `/console*` y
  cubre las rutas nuevas sin tocarlo, con dos consecuencias de diseño:
  - Prohíbe en las respuestas propiedades como `body`, `message(s)`, `notes`, `text` o
    `content` salvo que se permitan por `(esquema, propiedad)` en `ALLOWED_FIELDS_BY_SCHEMA`.
    Las respuestas de Soporte llevan `body`: se añaden a esa lista **con su razón** (es el texto
    que escribió el propio partner o Auphere para él, no palabras de un cliente final), y nunca
    se permite `notes`.
  - Una ruta con parámetro `{ref}` debe responder el 404 de cliente («Unknown client
    reference»). El parámetro de los tickets se llama `{ticket_ref}`, con su propio 404
    «Unknown ticket».
- **El barrido de canarios** (`test_no_partner_read_carries_an_end_customers_words_or_phone`,
  sobre `_partner_world.py`) también pasa por las rutas nuevas.
- **`PARTNER_FORCE_TABLES`** (`test_21_rls_covers_every_tenant_table.py:89`) solo mira lo que le
  dicen: las cinco tablas nuevas se añaden, y `test_24_partner_wallet_rls.py` comprueba ENABLE,
  FORCE y política.
- **Lo que falta, y se añade:** un barrido propio de la spec. Siembra con una cadena única una
  nota interna, un ticket interno, uno oculto y un evento de asignación, y pide **todas** las
  rutas GET de `/console*` (enumeradas como en `test_console_scope.py`) con la sesión del partner
  dueño: la cadena no puede aparecer en ninguna respuesta. Así la Auditoría, la campana, el
  Companion y lo que venga después quedan cubiertos sin listarlos.
- **La Auditoría del partner** solo enseña filas de sus tenants o con `tenant_id` NULL y
  `target = 'partner:<id>'` (`api/console/audit.py:_scope_filter`). Regla: **ninguna fila de
  auditoría de un ticket lleva `target = 'partner:…'`**; todas dicen `ticket:AU-n`. La única
  excepción es la que ya existe, `console.support.ticket_opened`, que la escribe el propio
  partner al abrir.
- **Dev y CI se conectan como superusuario**, que salta incluso FORCE. Las pruebas de RLS hacen
  `SET ROLE nexus_app`, como `test_24`; las de administración, igual que hoy.

## R15 — El contexto que la consola todavía no sabe

- **`x-request-id`:** la API lo pone en cada respuesta (`core/logging_context.py`), pero la
  consola lo pierde: `attemptOnce` no lee cabeceras y `BackendError` solo guarda estado, URL y
  cuerpo. Se añade `requestId` a `BackendError`, `run()` (`lib/actions.ts`) lo devuelve en el
  `ActionResult` de error, y un registro en el navegador (`sessionStorage`, como mucho 5, 15
  minutos) lo apunta desde el mismo sitio donde se consumen los resultados de acción y desde los
  `fetch` a route handlers. Lo que no pase por ahí no se apunta: el contexto dice «las últimas
  peticiones fallidas que vio la consola», no todas.
- **Build:** la consola no expone ninguna versión. El layout del servidor lee
  `VERCEL_GIT_COMMIT_SHA` (la pone Vercel; vacío en local) y la pasa, recortada a 7, como
  propiedad al botón de Soporte. Sin `NEXT_PUBLIC_`, que la consola evita a propósito.
- **Shell:** se decide en el servidor (`resolveConsoleVersion`); se pasa igual que el build.

## R16 — Dónde entra Soporte en la consola

- `ConsoleFrame` elige shell; **las personas de un cliente también usan el v1**. El botón y la
  entrada de menú solo se pintan para una sesión de partner (D3); para una persona de cliente no
  existen (§V: la ausencia se diseña).
- v2: el botón va en la cabecera de `console-shell-v2.tsx`, entre `ThemeSwitch` y
  `NotificationsBellMenu`. v1: en la cabecera de `console-shell-v1.tsx`, junto a
  `NotificationsBell`.
- La entrada «Soporte» va en el grupo `nav.group.account` de `NAV` (`components/shell/nav.ts`),
  que pinta el menú del perfil del v2 y la barra lateral del v1; su `module` tiene que ser uno de
  `PARTNER_MODULES`. `crumbsFor` necesita `soporte` en `SECTION`.
- El aviso de la beta (`shell.beta.hint`) ya dice que se escriba desde «Ayuda», que no existe: pasa
  a decir «Soporte».
- Hasta 900 px se usan las variantes `max-shell:` / `shell:` de Tailwind.
- Diálogos: `Dialog` de `@nexus/ui` (Base UI: foco atrapado, Esc, foco devuelto). No tiene
  tamaños; 560 px es `sm:max-w-140` y 760 px, `sm:max-w-190`.
- El texto de un aviso sale de `notificationText()` (`components/notifications/render.ts`) con
  `notif.kind.<kind>`; si falta, «Aviso: {kind}». El enlace sale de `LINKS` en
  `api/console/notifications.py`, que hoy solo rellena `{ref, agent, channel, connection,
  schedule}`: se añade `{ticket}`.
- La consola no tiene tipos generados: cada lane escribe los suyos en `lib/backend/*.ts`.
  `export_openapi.py` solo exporta `/console/lite` y `/app/`, así que **la app móvil no cambia**.

## R17 — El panel hoy

- Las páginas `tickets/page.tsx` y `tickets/[id]/page.tsx` llaman a `backend.listTickets()` y
  `backend.getTicket()` **sin `X-Operator-Id`**; la API firma `admin:<8 caracteres del token>`.
  Las nuevas llamadas lo mandan siempre (`requireOperator(...).id`), como el resto del panel.
- El número del menú no sale de `overview.py`: lo calcula `app/(dashboard)/layout.tsx` con
  `listTickets({status:"open"}).length`. Pasa a `GET /admin/tickets/counts` (`nav`).
- Permisos: páginas con `requirePageOperator("read")`, acciones con `requireOperator("operate")`,
  route handlers con `routeOperator(...)`; `server-actions-require-operator.test.ts` lo vigila.
- «Ver como» reutiliza `startImpersonationAction` (`requireOperator("impersonate")`).
