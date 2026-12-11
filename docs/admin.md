# El panel de operador (`apps/admin`)

Spec viva del panel interno de Auphere. Se actualiza en el mismo commit que cambia lo
que describe. Origen: [spec 031](../specs/031-el-panel-se-ordena/spec.md).

## Qué es

El panel con el que el equipo de Auphere opera la plataforma: partners, clientes,
altas, tickets, conectores, canales propios, Playground QA y estado de la instancia.
Solo lo usan operadores; la identidad vive en la API (`/admin/auth/*`, ADR-034) y el
panel no tiene base de datos.

## Quién puede operar (specs 078 y 079)

El panel llama a la API con el token de servicio, así que la API no sabe qué operador
pide cada cosa: quien decide si se obedece es el panel, con su guarda
(`src/lib/session.ts`). Desde la spec 079 la guarda mira también el **rol**.

### Qué puede hacer cada rol

Los tres roles son del equipo de Auphere; los de la consola de partners son otros. La
matriz vive en la API (`core/operator_permissions.py`) y el panel guarda una copia
(`src/lib/permissions.ts`); `lib/__tests__/permissions.test.ts` lee el archivo de la API
y falla si difieren. Qué cubre cada permiso, acción por acción, está en
[`specs/079-panel-respeta-el-rol/inventario.md`](../specs/079-panel-respeta-el-rol/inventario.md).

| Permiso | `admin` | `qa_operator` | `viewer` |
|---|---|---|---|
| `read` · leer, también las conversaciones | sí | sí | sí |
| `qa` · Playground, evaluaciones, calibración, certificaciones | sí | sí | no |
| `operate` · configurar partners, clientes, agentes, canales y conectores | sí | sí | no |
| `money` · saldo, pagos, crédito, cobro, facturas, membresías, topes | sí | no | no |
| `credentials` · claves de API y PIN de WhatsApp | sí | no | no |
| `impersonate` · suplantar a un partner | sí | no | no |
| `people` · invitaciones, crear partners y vincularles clientes, acceso a la consola del cliente, teléfonos de dueño, bajas | sí | no | no |
| `delete` · borrar, archivar o reactivar un cliente archivado, suprimir a una persona, desconectar | sí | no | no |
| `platform` · modelos y precios, router, conectores por defecto, números de Auphere | sí | no | no |

Un rol que la matriz no conoce, o una cuenta deshabilitada, no tiene ningún permiso. El
rol se cambia con `apps/api/scripts/seed_operator.py --role`.

### Cómo se declara

- **Server Action**: `await requireOperator("<permiso>")` como primera sentencia, o una
  función del mismo archivo que la reciba como primer argumento literal y empiece por
  `requireOperator(<ese parámetro>)`. Nunca dentro de un `try`, que se traga la
  redirección. Solo `loginAction` y `logoutAction` no la llaman.
- **Página, layout y `generateMetadata` que lee la API** de `app/(dashboard)`:
  `await requirePageOperator("<permiso>")`. Next no vuelve a ejecutar un layout al
  navegar, así que la guarda del layout raíz no protege las lecturas de cada página.
- **Ruta** (cualquier `route.ts` de `app`, no solo `app/api`):
  `const op = await routeOperator("<permiso>"); if (op instanceof Response) return op;`.
- `src/__tests__/server-actions-require-operator.test.ts` barre el código y falla con el
  nombre de lo que no declare su permiso; `role-guard-checker.test.ts` prueba que el
  comprobador muerde.

### Qué pasa sin el permiso

- **Una acción** no llama a la API: deja la línea `operator.permission_denied` (sin los
  argumentos de la acción) y vuelve a la misma página con `?sin-permiso=1`, donde un
  aviso dice que no se hizo nada. La vuelta pasa por `lib/safe-redirect.ts`.
- **Una página** pinta «no encontrada»: no se explica qué permiso falta.
- **Una ruta** contesta 401 sin sesión y 403 en los demás casos. Nunca redirige.
- **Hasta la fase 1b de la spec 079** la interfaz aún no oculta los controles que el rol
  no puede usar: se ven, y al pulsarlos sale el aviso. Y **hasta su fase 2** la API no
  comprueba el rol por su cuenta.

### Sesión y cuenta

- **Una cuenta deshabilitada** (`access: "disabled"`) entra con su contraseña, pero la
  guarda la lleva a `/sin-acceso`, que solo deja cerrar sesión. `/sin-acceso` devuelve
  al panel solo a quien tiene algún permiso, así que un rol desconocido no rebota.
- El middleware solo mira que exista la cookie: no protege nada por sí mismo.
- **Después del login** solo se vuelve a una ruta del panel (`lib/safe-redirect.ts`): un
  `?from=//otro-sitio` acaba en `/tenants`.
- **El token de servicio** sale solo de `lib/admin-token.ts`. En producción, sin
  `NEXUS_ADMIN_TOKEN` o con un valor `change-me`, el panel falla al llamar a la API con
  un mensaje que nombra la variable.

## Sistema de diseño

Desde la spec 031 el panel usa **`@nexus/ui`** como la consola de partners:

- Instala desde el workspace raíz (un solo `pnpm-lock.yaml`).
- `src/app/globals.css` solo importa `@nexus/ui/tokens.css`. No hay tokens propios.
- Tipografía Inter (`--font-inter`), tema claro/oscuro/sistema desde el menú del usuario.
- Lint `@nexus/ui/eslint` con `--max-warnings 0`: sin colores crudos, sin la paleta de
  Tailwind, espaciado en múltiplos de 4 px y radios `none | sm | md | full`.
- **Vercel**: el proyecto del panel necesita Root Directory `apps/admin` con «Include
  source files outside of the Root Directory» activado, como la consola.

## Server Actions desde el navegador (bug `panel-sin-settle-action`, 2026-12-09)

Lo que falla antes de que la acción conteste rechaza la promesa en el navegador: sin red,
una página de error del borde o una pestaña de un despliegue anterior cuya acción ya no
existe. Un `setBusy(true) … setBusy(false)` sin `finally` se quedaba ocupado para siempre
y sin decir nada.

- **`settleAction()`** (`lib/settle-action.ts`) convierte ese rechazo en el fallo del panel,
  `{ ok: false, error, code }`:
  - `error` es una frase para el operador, «No se pudo hablar con el servidor. Inténtalo de
    nuevo.»;
  - `code` es `unreachable`, o `stale_build` en una pestaña vieja, que además muestra un
    único aviso con «Recargar»;
  - lo que lanzó el navegador queda en `info.cause`;
  - `redirect()` y `notFound()` siguen su camino.
- Es una copia de la de la consola con la forma del panel. No se comparte por `@nexus/ui`
  porque necesita `next`, que ese paquete no tiene, y porque cada aplicación decide cómo es
  su fallo.
- **Otro vocabulario**: una acción cuya respuesta no lleva `ok` pasa un segundo argumento
  que dice qué es para ella quedarse sin respuesta. Son el login (`{ error }`), el slug del
  alta (`{ available }`), el alta (`{ kind }`), lo que sigue a un cliente de solo envío
  (`{ notSaved }`) y el índice de la paleta.
- `logoutAction` devuelve `{ ok: true }`: al cerrar sesión sin respuesta, la cookie sigue
  ahí, el panel lo dice y no lleva a `/login`.
- **Toda llamada desde el navegador va envuelta.** La regla `nexus-ui/settle-server-actions`
  (de `@nexus/ui/eslint`, la misma que en la consola) está en `eslint.config.mjs` como
  `error` para `src/**`, salvo las pruebas. Una acción es lo que se importa de un módulo
  `"use server"`. Con `eslint --fix` envolvió las 145 llamadas que había.
- Lo que la regla no ve se envuelve a mano: una acción que llega por props (el editor y las
  capacidades del agente, los dueños del canal interno) o la del login, que usa
  `useActionState`.

## Navegación

Ordenada como el super admin de Chatwoot (`src/components/shell/nav.ts`):

| Grupo | Vistas |
|---|---|
| — | Panel (`/`) |
| Gestionar | Partners · Clientes (`/tenants`) · Consumo (`/usage`) · Altas · Tickets (con contador de abiertos) |
| Plataforma | Canales (`/channels`) · Conectores (`/connectors`) · Números de Auphere (`/auphere/channels`) · Playground QA (`/qa`) · Modelos (`/models`) · Constructor (`/builder`). Router (`/router`) y Certificaciones (`/certifications`) están **aparcados** (spec 059): ver abajo |
| Instancia | Estado (`/status`) |

⌘K abre una paleta que busca vistas, partners, clientes y tickets abiertos.

Las migas viven en la barra superior (`components/shell/crumbs.ts`) y dicen el recorrido
completo: «Clientes › Volumen 03 › Canales › WhatsApp». Las páginas no las repiten ni
ponen una etiqueta encima del título. El nombre de cada registro lo anuncia su página con
`<CrumbName>`.

## Panel (`/`)

Lee `GET /admin/overview`: partners y clientes activos, saldo disponible total de los
partners (cada uno leído con su GUC), tickets abiertos, altas pendientes y clientes sin
tope. «Necesita tu atención» enlaza cada caso. Una sección ilegible se nombra en
`unreadable` y la pantalla se pinta parcial.

## Alta de partner (`/partners/new`)

Nombre, identificador y «Correo del propietario», obligatorio: esa dirección queda
también como correo de contacto. Crear enciende la consola e invita a esa persona como
propietaria. El resultado se queda en la misma URL, y es lo único que enseña el enlace
de la invitación: ver [`registro-de-partners.md`](registro-de-partners.md) §0.

## Ficha de partner (`/partners/{id}`)

Cabecera con estado, consola, clientes, personas, saldo y alta. Si el partner no
tiene propietario activo, lo dice en todas las pestañas, con el estado de la invitación
si la hay y el enlace a Equipo (spec 052). Pestañas:

| Pestaña | Contenido |
|---|---|
| Resumen | Nombre, correo de contacto y de facturación (editables y auditados); qué tiene encendido |
| Clientes | Uso de 30 días por cliente y mapeos `external_client_ref` → cliente, enlazados |
| Equipo | Personas (`GET /admin/partners/{id}/members`), invitar, reenviar y revocar al propietario, e invitaciones vivas del partner sin acciones: una pasada de plazo no sale, aunque nadie haya abierto su enlace (spec 052, [`registro-de-partners.md`](registro-de-partners.md) §0) |
| Módulos | Consola encendida y qué secciones y servicios tiene (spec 032): rejilla Operar · Cuenta · Asistente; el Companion se enciende aquí |
| Facturas | Saldo recargado, pool semanal y asignado en US$; recarga en dólares con confirmación e idempotencia; «¿cuadra el libro?»; movimientos con tipo (spec 033); tarjeta, modo de cobro, cobros y la línea de crédito del pospago (spec 041); recibos |
| Configuración | Límites (broadcast, rate limits, blueprint), modelos, claves API e impersonación. Los modelos (spec 065) son los seis que se pueden ofrecer; los que aún no responden en este entorno lo dicen, y quitar uno pasa al modelo por defecto los agentes que el partner tenía con él |
| Consola nueva | Ensayo, activación y vuelta atrás de la consola de la fábrica, con el historial de informes (spec 047, [abajo](#palancas-del-partner-y-del-cliente-spec-047)) |
| Tope y moneda | El tope mensual de «Construcción y pruebas», los «Pedir ampliación» y la moneda de la cuenta (spec 047, [abajo](#palancas-del-partner-y-del-cliente-spec-047)) |
| Auditoría | Las acciones de plataforma sobre el partner, en una frase y nombrando al operador (`GET /admin/partners/{id}/audit-log`, spec 052), y la actividad del embed |
| Conocimiento | Sin cambios |

Grupos: Observar (Resumen, Clientes, Auditoría), Configurar (Módulos, Configuración,
Conocimiento, Consola nueva) y Cuenta (Equipo, Facturas, Tope y moneda).

Las rutas antiguas (`keys`, `tenants`, `usage`, `wallet`, `receipts`, `models`)
redirigen a la pestaña que las contiene. `limits` redirigía a Configuración hasta la
spec 047; ahora es Tope y moneda, y enlaza a Configuración para lo de antes.

## Consumo (`/usage`, spec 038)

Lo que gastan todos los partners y sus clientes, por periodo (este mes, 7, 30 o 90 días).
Lee `GET /admin/usage`.

- **Cifras.** Hay cuatro:
  - gasto de los clientes, a precio de venta y del libro de cada partner;
  - coste interno, lo que el modelo le costó a Auphere, incluido el Playground;
  - margen;
  - mensajes, con las conversaciones y los clientes activos.
- **Gráfico.** Gasto por día.
- **Tablas.** Por partner (gasto, fuera de clientes, coste interno, mensajes, saldo disponible) y por cliente (gasto, coste interno, mensajes, conversaciones). Cada fila abre su ficha.
- **Clientes directos.** Los de Auphere no tienen saldo de partner: salen «Sin saldo» y solo cuentan su coste interno.

Consumo también enseña la **ganancia** (spec 039): venta, coste del modelo de esos mismos turnos (`usage_records`), ganancia, margen y «se cobra sobre el coste» frente a la tarifa fijada (2,2×). Las pruebas del Playground van aparte y solo restan de la ganancia neta.

## Conectar WhatsApp desde el dispositivo del dueño (spec 040)

En el paso «Conectar WhatsApp» del asistente, la primera opción es **enviar un enlace al dueño** del negocio.
- Lo abre en su teléfono o su computadora, donde ya tiene su cuenta de Meta, y conecta él mismo el número (coexistencia o Cloud API).
- El enlace sirve una vez, caduca a los 7 días y se puede anular desde Canales, en el Admin y en la consola del partner.
- Hay uno vivo por cliente y canal: crear otro de WhatsApp anula el anterior de WhatsApp.
- La página del dueño vive en la consola. El enlace (`/connect/whatsapp/{token}`) pasa el token a una cookie httpOnly y redirige a `/connect/whatsapp`, así que el token no queda en la dirección, el historial ni el `Referer`.
- Spec 085: la consola del partner crea también enlaces de Instagram y Messenger ([`canales.md`](canales.md) §4). El panel sigue solo con WhatsApp: su lista de enlaces no enseña los de otros canales.

## Lista de clientes (`/tenants`, spec 036)

- **Vistas en pestañas con contador.** Son Todos, Necesitan atención, Activos, En pausa y Archivados. «Todos» no incluye los archivados.
- **Necesita atención** el cliente con un canal con problemas, un conector por reconectar, sin canal, con el agente sin publicar o a medio montar. El motivo sale en palabras en la columna Estado.
- **Columnas.** Son Cliente (con su partner), Canal (logo y número), Agente, Actividad y Estado. La Mensualidad solo aparece si algún cliente tiene plan mensual.
- **Orden.** Por defecto va primero lo urgente; también se ordena por actividad o por nombre. Búsqueda, vista, orden y filtros viven en la dirección.
- **Datos.** Salen de `GET /admin/tenants-health`, que lee cada cliente con su GUC.

## Ficha de cliente (`/tenants/{id}`)

- **Cabecera.** Lleva nombre con su estado, una línea de contexto (partner, plan, mercado, zona), «Probar agente», Acciones y cuatro hechos enlazados: canal, agente, última conversación y esta semana.
- **Pestañas.** Son el mismo `NavTabs` que la ficha del cliente en la consola de Partners, con el rótulo de cada grupo (spec 037):
  - Observar: Resumen, Conversaciones, Playground, Auditoría, Aislamiento.
  - Configurar: Agente, Habilidades, Acceso, Facturación. En Acceso, el módulo
    Reservas se activa con su modo (Servicios o Aforo con su tipo de negocio);
    cambiar de modo con reservas futuras pide «Cancelarlas y cambiar», y las
    versiones del agente que la activación prepara se promueven en Agente
    ([reservas.md](reservas.md#activarlo-panel-de-operador)). Spec 056
    (requisitos 2.3 y 3.9): los módulos son Panel, Bandeja de entrada, Reservas y
    Consumo. Agentes y Negocio ya no son del cliente, así que el formulario no los
    ofrece ni los conserva al guardar (adiós a la lógica `kept`) y la API los
    rechaza con `422 unknown_module`. Las reglas son las del servicio compartido
    (`services/client_access.py`), las mismas que usa la pestaña Acceso de la
    consola de partners, que owner y admin del partner tienen desde la 056 con
    los mismos poderes, Bandeja incluida: el riesgo que eso abre (D3) está en
    [consola-lite.md](consola-lite.md#acceso-desde-el-panel-o-desde-la-consola-de-partners).
    En la Auditoría, lo que hace el operador sale como «Auphere» y lo que hace el
    partner con el correo de su persona.
  - Conectar: Canales, Conectores, Canal del dueño.

  Canales lleva un punto si ningún canal atiende o alguno tiene problemas. La ficha del partner usa el mismo componente con Observar, Configurar y Cuenta.
- **Agente.** Como en la consola: «Nuevo borrador» a partir de la versión activa (solo el prompt) y una tarjeta por versión con «⋯» para publicar, revertir o ver el prompt. Debajo van las capacidades del runtime y las evaluaciones. Spec 047: cada agente tiene un solo borrador, y guardar desde aquí escribe **en** él. Lo que el operador deja como está en la versión activa conserva lo que el borrador ya tenía, así que editar desde aquí no deshace lo que el partner dejó pendiente.
  - **Modelo de cada agente** (spec 065, T075; requisitos 7.1 y 7.2; `agent-models.tsx`), bajo el selector de agente. Una fila por agente activo (`GET /admin/tenants/{id}/agents/models`): con qué modelo responde y de dónde sale («Elegido por el partner», «Fijado por Auphere», «Lo fija la versión» o «Por defecto de Auphere»), desde cuándo, y lo elegido si no es con lo que responde. «Cambiar» abre un diálogo con los modelos habilitados para responder en el entorno, estén o no en la lista del partner, más «Por defecto de Auphere (hoy: …)», y el motivo obligatorio (`PUT …/agents/{agent_id}/model`, `admin.agent.model.update`). Vale desde el próximo mensaje del agente. La lista de habilitados sale de `GET /admin/platform/agent-respond-default` (`options`); si no se lee, la tabla se ve sin «Cambiar». Se lee aparte del resto de la pestaña: si falla, lo dice el bloque, con «Reintentar».
  - **El modelo por cliente se retiró** (spec 065, requisito 12.4): `PUT` y `DELETE
    /admin/tenants/{id}/model-bindings/respond` responden `422 respond_is_per_agent`; los
    demás roles (`classify`) siguen igual. La migración 0240 pasó la asignación de cada
    cliente a sus agentes (`set_by = 'operator'`, o `'partner'` si la había elegido el
    partner desde la consola) y dejó una línea `model.respond_binding.migrated` por cliente.
- **Habilidades.** El catálogo de la consola, con un interruptor por habilidad que guarda en el borrador. Se sirve en `GET/PUT /admin/tenants/{id}/capabilities`, con el mismo código que la consola y la auditoría firmada por el operador.
- **Playground.** El de `/qa/{cliente}/chat`, dentro de la ficha. «Probar agente» lleva aquí.
- **Resumen.** A dos columnas. A la izquierda va lo que falta para operar, solo lo pendiente y con lo hecho plegado; con todo hecho es una línea. Debajo, las conversaciones recientes. A la derecha, los datos del cliente, la **restricción soberana** (spec 047, [abajo](#palancas-del-partner-y-del-cliente-spec-047)) y las pruebas del agente.
- **Conversaciones.** Nombra al contacto por su nombre o número y dice quién responde. El control es un botón «Tomar control» / «Devolver», que no aparece en las conversaciones resueltas.
  - **La burbuja de cada mensaje** (`components/conversation/message-bubble.tsx`; spec 103, T035, requisito 9.1) enseña en la cabecera el formato en palabras («Foto», «Ubicación», «Plantilla», «Edición», «No soportado»…; uno que el panel aún no conoce sale con el nombre que le da la API) y, como cuerpo, el texto legible (`readable` del `MessageOut`), sin marcas como `[image]` o `[unsupported:edit]`. Un `readable` vacío es un valor: un archivo sin pie no lleva texto debajo. El contenido guardado, tal como lo lee el modelo, sigue en «Contenido en crudo», plegado, solo cuando no coincide con el texto legible. Un archivo sin nombre se nombra por su formato, nunca con una marca propia. Con una API anterior a la 103, sin `format` ni `readable`, la burbuja enseña `content` como antes.

### Cliente de solo envío (spec 077)

Un cliente sin agente cuyo sistema envía plantillas por la API, como Tecfin o New
Air. Se crea con «Solo envío por API» en Nuevo cliente, o se marca después desde
Acciones; marcar y desmarcar piden confirmación y nombran al operador. Con la marca
(`tenants.send_only`):

- **Pestañas y cabecera.** Sin Agente, Habilidades, Playground, Canal del dueño ni
  «Probar agente». La pestaña nueva es «Envío por API», en Conectar.
- **Resumen.** «Puesta en marcha» con cuatro pasos y su estado real
  (`GET /admin/tenants/{id}/send-readiness`): número conectado, plantilla de
  autenticación aprobada, membresía activa (solo si tiene) y clave activa.
- **Canales.** Conectar un número termina sin pasos de agente. El número queda sin
  agente y como línea de avisos.
- **Envío por API.** Las claves del cliente: crear (se ve completa una vez), rotar
  con gracia y revocar. También cómo llama su sistema y los 50 últimos envíos.
- **Plantillas.** En el diálogo de siempre y con el mismo editor que la consola
  (spec 075, requisito 10), la categoría Autenticación pide el botón, la
  caducidad y el aviso de seguridad en lugar del texto.
- **Facturación.** Lo de siempre y, además, la tarjeta **Membresía**:
  - quién la paga, el importe y el estado;
  - el enlace de pago de Stripe con su caducidad;
  - «Actualizar» y «Cobrar ahora»;
  - cancelar o quitar la membresía;
  - los cobros.

Sin la marca, la ficha es la de siempre. Todo esto se explica en
[envio-directo.md](envio-directo.md).

Los logos de canales y conectores son las marcas de cada app (Simple Icons, CC0) sobre su
color, en `components/brand/brand-marks.ts`. Lo que no tiene marca usa la imagen del
catálogo o sus iniciales.

## Canales y Conectores (spec 035)

Separados como las Bandejas y las Integraciones de Chatwoot.

- **Canales del cliente** (`/tenants/{id}/channels`): una fila por canal con
  «Configurar». «Añadir canal» abre un asistente de cuatro pasos: Elegir canal ·
  Conectar · Asignar agente · ¡Listo!. La ficha del canal tiene Ajustes (papel del número
  y si el agente responde), Agente, Plantillas (solo WhatsApp) y Salud (estado, envío de
  prueba, pausar o desconectar la conexión).
- **Catálogo de canales** (`GET /admin/channel-catalog`): WhatsApp, TikTok, Instagram,
  Telegram, X y Threads con su disponibilidad. Lo que no es `available` ni `beta` se
  enseña y no se puede iniciar (constitución §V 1.1.0; desde la 1.2.0, también en el
  catálogo de canales de la consola de partners). En `/channels` cada canal que funciona
  dice cuántos números lo usan, y cada «Pendiente» o «Próximamente» lleva su insignia y
  el porqué (`note`) (`channels/catalog-grid.tsx`, spec 047 T172). El catálogo de
  integraciones (`/connectors`) todavía no tiene esos estados: un conector es
  `available`, `beta` o `deprecated`. La ficha de cada conector (`/connectors/{slug}`)
  enseña los **ajustes que pide** al activarlo, leídos de su `settings_schema` (JSON
  Schema): cada ajuste con su tipo, si es obligatorio y sus reglas (URL, empieza por
  `https://`, de 0 a 23…), con los grupos aplanados (`reminders.hour_local`).
- **Conectores del cliente** (`/tenants/{id}/connectors`): rejilla con buscador, categoría
  y estado; sin WhatsApp ni TikTok, que son canales. La ficha de cada conector tiene sus
  acciones y el editor de permisos por herramienta: por defecto, siempre, pide
  aprobación o bloqueada.
- **Vistas globales**: `/channels` lista los canales de todos los clientes
  (`GET /admin/channels`) y `/connectors` el catálogo con cuántos clientes usan cada uno
  (`GET /admin/connectors-installs`). Las dos leen cliente a cliente con su GUC.

### Qué partners pueden usar cada conector (spec 060)

Cada conector tiene un **valor por defecto para los partners** (habilitado, salvo que
Auphere lo cambie) y cada partner puede tener una **decisión propia** que manda sobre él.
Un cliente sin partner sigue el valor por defecto. Los canales y Google Calendar no
entran: son de Canales y de Reservas.

- **Ficha del partner → Conectores** (`/partners/{id}/connectors`): cada conector con si
  sus clientes lo pueden usar, de dónde sale (valor por defecto o decisión propia) y
  cuántos clientes lo tienen conectado.
- **Ficha del conector → Disponible para** (`/connectors/{slug}`): el valor por defecto y
  los partners con decisión propia. Las dos fichas escriben lo mismo.
- Para dejar un conector **solo para un partner**: valor por defecto «Deshabilitado» y ese
  partner «Habilitado». Un partner que se dé de alta después no lo ve.
- Cada cambio pide un **motivo** y queda en la auditoría
  (`connector_access.default_changed` y `connector_access.partner_changed`).
- **Antes de quitar el acceso**, si algún cliente afectado lo tiene conectado, el panel
  enseña quiénes y cuántos agentes usan sus herramientas, y pide confirmar
  (`409 confirm_required`). No se puede quitar el conector por defecto de un partner para
  dar de alta clientes (`409 partner_default_connector`).
- **Quitar el acceso no borra nada**: la conexión, sus credenciales, activaciones y
  excepciones se quedan. Sus herramientas dejan de llegar al turno y a los procesos
  programados; al rehabilitarlo vuelve todo. En la ficha del cliente la conexión se marca
  «No disponible para su partner».
- API: `GET /admin/partners/{id}/connectors`, `GET /admin/connectors/{slug}/access`,
  `PUT /admin/connectors/{slug}/partners/{partner_id}` y
  `PUT /admin/connectors/{slug}/access/default`
  (`specs/060-acceso-conectores-por-partner/contracts/admin-api.md`).

### Quédate (spec 061, enmienda del 2026-11-16)

El conector de la plataforma de alquileres de Amacrux, sobre la **API del agente** de
Quédate (`/api/v1/agent/*`).

- **Nace deshabilitado por defecto** (migración 0233). En cada entorno, Auphere lo
  habilita para cada partner desde la ficha del conector, con un motivo.
- **Conectar no activa nada** (`auto_enable_on_connect: false`): el partner activa cada
  herramienta por agente con su permiso. Qué agente tiene las de equipo lo decide el
  partner, no el conector.
- **Conexión**: el cliente pega una clave que genera en su propio panel de Quédate
  (Gestión de Tokens, alcance `agent:onboarding`) y, si quiere, el **entorno**: `dev`
  apunta al de pruebas de Quédate (`dev-api.quedate.net`); vacío o cualquier otra cosa,
  a producción (`api-v2.quedate.net`). Las dos direcciones están fijas en el código:
  nadie escribe una URL. La clave se comprueba con `GET /agent/hosts?per_page=1` al
  conectar, desde la consola y desde
  `POST /admin/tenants/{id}/connectors/quedate/connect-api-key`.
- **La clave aísla**: solo alcanza los anfitriones y anuncios que ella misma creó. Una
  clave nueva deja fuera a los anteriores: las personas vinculadas a ellos quedan **en
  revisión** al primer 403.
- **27 herramientas** (`specs/061-conector-quedate/contracts/tools.md`):
  - catálogo y públicas: ubicaciones, opciones de anuncio, buscar, ver, cotizar y modo
    de reserva;
  - las fotos que la persona mandó en las últimas 24 horas, para que elija cuáles subir;
  - de la persona que escribe: darse de alta como anfitriona, su cuenta, su enlace de
    verificación, subir su documento, y crear, ilustrar, mandar a revisión, ocultar y
    listar sus anuncios;
  - de equipo, sobre cualquier anfitrión de la clave: las mismas operaciones con
    `host_id`.
- **Nunca publica**: solo manda a revisión de Quédate (`pending_approval`) u oculta
  (`hidden`). Quédate no borra, así que crear anfitriones, anuncios o subir fotos no se
  reintenta solo.
- **Anfitriones vinculados**: al dar de alta a una persona, Auphere guarda **qué
  anfitrión es suyo**, sin ninguna credencial (`customer_connector_accounts`, con RLS;
  se borra con el cliente final y con el negocio). Un anfitrión es de una sola persona
  del negocio. Si Quédate dice que el correo ya está tomado, solo se vincula el
  anfitrión de la clave con ese correo cuando su teléfono es el del chat: el correo lo
  puede decir cualquiera.
  - La ficha del conector del cliente (`/tenants/{id}/connectors/quedate`) enseña cuántas
    personas tienen su cuenta vinculada, cuántas están en revisión y la fecha del último
    vínculo, sin nombrar a nadie
    (`GET /admin/tenants/{id}/connectors/quedate/customer-accounts`).
- Auditoría: `connector.customer_account_linked`; `connector.customer_account_link_failed`
  si Quédate pudo crear la cuenta pero no quedó vinculada; y
  `connector.external_write_unconfirmed` si una escritura en Quédate se quedó sin
  respuesta.
- Detalle en `specs/061-conector-quedate/`.

## Beta «WhatsApp login» por país (spec 047)

`/channels/whatsapp-login`, la segunda pestaña de Canales (T117; requisitos 31.5, 31.6
y 54.7; `api/admin/whatsapp_login_beta.py`). Lista los países donde el enlace del dueño
ofrece «Conectar con WhatsApp, sin cuenta de Meta» (desde cuándo y quién la activó) y
permite activarla en otro o quitarla. Se activa solo cuando Meta la da a la app de
Auphere en ese país. Los países de la UE y del EEE aparecen en el selector pero no se
pueden elegir, con el porqué al lado: la lista es la misma que `EU_EEA` de la API y el
CHECK de la migración 0191, y la API los rechaza igual (`eu_country_not_allowed`).
Activar y quitar piden un **motivo** de 3 a 300 caracteres y llevan `X-Operator-Id`;
los dos van a la auditoría (`whatsapp.login_beta.enabled|disabled`).

Spec 059 (5.3): la pestaña **solo existe si el despliegue tiene la configuración de
Meta** del alta sin cuenta (`NEXUS_META_CONFIG_ID_WA_LOGIN`). `GET
/admin/whatsapp/login-beta/countries` devuelve `{configured, countries}`; sin ella no
hay pestaña y `/channels/whatsapp-login` da «no existe». Hoy no está en ningún entorno.

## Números de Auphere (`/auphere/channels`)

Los números de WhatsApp propios de Auphere, desde los que se escribe a los dueños y
salen los avisos de operador (`api/admin/auphere_channels.py`; registro
`auphere_owner_channels`, ADR-018). Sin ninguno no salen esas consultas ni esos
avisos por WhatsApp; en producción está vacío a propósito (Luis, 2026-11-11).

Rehecha en la spec 059 con el estilo del panel: tabla con el número, el
identificador en Meta, si es el de por defecto (★) y si está activo, y diálogos de
alta y de edición (token e identificador del número en Meta, con motivo). Las
confirmaciones son de la página. `POST`, `PATCH` y `DELETE` exigen `X-Operator-Id`;
`PATCH` y `DELETE`, un motivo. La auditoría nombra a la persona (`operator:{email}`).
«Rotar secret» se retiró: escribía una columna heredada de YCloud que nadie lee.

## Estado (`/status`)

`GET /admin/instance`: entorno, revisión de Alembic, commit de la imagen de la API
(`NEXUS_GIT_SHA`, lo pasan los workflows de despliegue) y si Postgres y Redis responden.

Debajo, las **anomalías** (spec 047 T172; requisitos 54.9, 43.9 y 2.6), por periodo
(último día, 7, 30 o 90 días; `?days=`, 7 por defecto). Arriba, cinco cifras: decisiones
con modelo de reserva, sin modelo, conversaciones que esperan por «Sin modelo
disponible», diferencias del libro y días con diferencias con Meta. Una fuente que no
se pudo leer sale «Sin leer», nunca 0. Luego:

- **Router**: la misma vista que `/router/anomalies` (`GET /admin/router/anomalies?since=`).
  Con el router aparcado (spec 059) no se pinta, ni sus tres cifras.
- **Libro de las bolsas** (`GET /admin/reconciliations?days=`, `ledger`): el cuadre
  calculado al momento, el mismo del proceso diario, de los partners con la consola
  nueva y las bolsas activas. Cada diferencia en palabras: la bolsa de un cliente (por
  su nombre) cuyo saldo no es la suma de sus asientos, o una cuenta cuyo libro no
  coincide con sus traspasos. Los importes van exactos al micro y en su moneda (la de la
  bolsa o la de la cuenta, `currency`).
- **Mensajes de Meta** (`meta`): los días en que lo que Meta entregó a un número no es
  lo guardado (`diff = meta_count − stored_count`: «Faltan N mensajes por guardar» o
  «Hay N guardados de más»), con el número del negocio (`identifier`) enlazado al canal.

## Módulos por partner (spec 032)

`GET/PUT /admin/partners/{id}/access` con `X-Operator-Id`. Catálogo: `panel, clients,
usage, audit, knowledge, workstation, team, billing, keys, companion`. Con la consola
encendida hace falta al menos una sección del menú. El módulo `companion` escribe
`companion_enabled` en la misma transacción. La consola filtra menú, buscador, rutas y
burbuja; una sección sin módulo redirige al primer módulo del partner.

## Facturas (antes «Dinero», spec 033)

Todo en US$. La recarga (`POST /admin/partners/{id}/wallet/purchased`) lleva
`amount_cents`, la clave de idempotencia que genera el formulario y el operador; saldo,
asiento y auditoría van en una transacción. `GET …/wallet/reconcile` compara el saldo
recargado con el libro.

## Modelos, Router y Certificaciones (spec 047)

> **Spec 059 (2026-11-11): el router está aparcado en el panel** mientras se
> estudia. `apps/admin/src/lib/router-panel.ts` (`ROUTER_PANEL_VISIBLE = false`) es
> el único interruptor: con él apagado, el menú y la paleta no tienen Router ni
> Certificaciones, sus direcciones dan «no existe», Estado no pinta el bloque Router
> y Modelos no pinta «Nuevo despliegue», «Activar», «Certificado en» ni «Le falta».
> La API y el worker no cambian. Lo que sigue describe las pantallas tal como
> vuelven al encenderlo; Modelos, tal como queda hoy, está justo debajo.

- **Modelos hoy** (spec 059). La cabecera enseña el multiplicador objetivo, con
  «Cambiar». Una fila por modelo con cinco columnas:
  - el modelo, con chips de estado, «En uso» (los usos en palabras) y «Retirada
    detenida»;
  - el proveedor y la residencia;
  - el coste por millón;
  - la venta por millón con el multiplicador de cada carril, y «Desfasado» o «Bajo
    el suelo».

  Un modelo que factura la escritura en caché (Anthropic y GPT-5.6) enseña además ese
  carril, «Escritura en caché», en el coste, en la venta y en «Pesos de venta»; uno sin
  tarifa de escritura no lo enseña, porque no cobra nada por él (spec 065,
  [billing.md](billing.md)).

  Las acciones son «Precio» y un menú con «Pesos de venta», «Cancelar retirada» o
  «Volver a disponible», y al final, separadas, «Retirar» y «No disponible». Estas
  dos solo aparecen si el modelo no está en uso; la API las rechaza igual
  ([modelos-y-router.md](modelos-y-router.md)). El diálogo de coste viene
  precargado con el vigente y la fecha de hoy, rechaza fechas pasadas y no avisa a
  nadie.

  Spec 065 (T075 y T078):
  - **Modelo por defecto de los agentes** (`agent-default.tsx`), encima de la tabla:
    con qué modelo responden los agentes sin modelo elegido
    (`GET /admin/platform/agent-respond-default`), quién lo cambió y cuándo, y un
    selector con solo los habilitados para responder. «Revisar el cambio» pide a la
    API los agentes que cambiarían (`PUT` sin `confirm`, que responde `409
    confirm_required` y no guarda nada; la API pide un motivo también ahí, y el
    panel manda uno fijo que no llega a la auditoría). El diálogo los lista por
    cliente (la referencia del partner, o «Cliente directo») con el modelo de
    ahora, pide el motivo y confirma (`confirm: true`,
    `admin.platform.agent_respond_default`). Dice que a los partners no les llega
    ningún aviso (13.6). Sin agentes afectados, dice que solo nacerán con él los
    nuevos. Se lee aparte del catálogo: si falla, lo dice su tarjeta.
  - Cada fila dice si el modelo **responde a los agentes en este entorno**:
    «Habilitado para responder» con la fecha y la nota de la pasada de la batería,
    o «Sin habilitar para responder · Pasa primero la batería en este entorno.».
    Sin perfil de llamada no dice nada. En «⋯», «Habilitar para responder» (un
    modelo activo con perfil, con la nota obligatoria;
    `POST /admin/models/deployments/{uuid}/respond-enable`) y, al final con las
    destructivas, «Deshabilitar para responder» (con el motivo;
    `…/respond-disable`). Este no se ofrece sobre el modelo por defecto de los
    agentes ni sobre la reserva de una familia (`agent_default`,
    `respond_fallback_openai`, `respond_fallback_anthropic`); la API lo rechaza
    igual con `409 model_in_use`, que el diálogo dice en palabras, como
    `no_respond_profile`.

  Spec 102 (T043; requisitos 4.6 y 4.7; plan D4):
  - **Callar ante un cierre** (`agent-silence.tsx`), justo debajo del modelo por
    defecto: el modo de la decisión de callar, para todos los negocios a la vez. Es
    de la plataforma: lo cambia solo Auphere y el partner no lo ve en ninguna parte.
    Tres modos, con su explicación junto a cada uno:
    - **Apagado** (el de por defecto): el agente responde como hoy, y el
      clasificador ni siquiera pide la decisión.
    - **Observación**: decide y lo registra (`turn.silence_decision`), pero
      responde igual. Sirve para medir la decisión con conversaciones reales.
    - **Encendido**: calla ante un cierre («gracias», «ok», 👍 o un sticker) cuando
      el último mensaje del agente no preguntó, no propuso nada ni dejó un paso
      pendiente.

    Lee `GET /admin/platform/agent-silence` (modo, quién lo cambió y cuándo) y
    guarda con `PUT` y `{mode}`, con el operador en `X-Operator-Id`
    (`admin.platform.agent_silence_mode` en la auditoría). Pasar a Apagado o a
    Observación guarda al momento: apagarlo es lo que arregla un silencio donde
    tocaba responder. Pasar a Encendido pide confirmación. La tarjeta y la
    confirmación avisan de que en producción solo se enciende si la evaluación
    (CE-001) supera su umbral con los modelos que clasifican allí; si no, se queda
    en Observación (4.7). Solo el proceso de la API que atiende el `PUT` lo ve al
    momento; **los workers, y cualquier otro proceso, lo ven en 300 s como mucho**,
    lo que dura su caché, y la tarjeta lo dice en minutos. Un
    modo que la API no conoce es `422` y se dice en palabras. Se lee aparte del
    catálogo y del modelo por defecto: si falla, lo dice su tarjeta, con
    «Reintentar». Lo marcado sigue al modo que llega: tras «Reintentar», o si otro operador lo cambió, enseña el de ahora.
  - **Quién cambia los dos ajustes:** la API lo comprueba también, no solo el panel. Los dos `PUT` (este y confirmar el modelo por defecto) piden un operador habilitado con el permiso `platform`; sin él, `403 forbidden`, y deshabilitado, `400`. Ver los agentes afectados (el `PUT` sin `confirm`) pide `read`, como la vista previa del panel.

El catálogo de modelos, la política del router y las certificaciones, sin tocar la
base a mano (historia 30; `contracts/admin-api.md` §1 a §3). Cada escritura lleva
`X-Operator-Id` y un **motivo**, que van a la auditoría de plataforma, y se aplica
desde el siguiente turno: la API olvida su catálogo y publica `catalog` en el canal
de promoción para los workers. Son las únicas pantallas que enseñan costes (54.11).
Cómo funciona lo que hay detrás: [modelos-y-router.md](modelos-y-router.md).

- **Modelos** (`/models`, `api/admin/models_catalog.py`). Una fila por despliegue:
  proveedor y ruta, residencia, estado (con la fecha de retirada), precio vigente,
  tareas certificadas y **lo que le falta para activarse**, en palabras. Filtros por
  estado. Acciones de la fila: «Activar» (por la puerta de
  `router_catalog.activate_deployment`, que dice antes y después todo lo que falta),
  «Precio» (con vigencia y fuente; desde la spec 059 no avisa a nadie), «Retirar» (con
  fecha: enseña el sustituto propuesto a cada agente fijado) y «No disponible». «Nuevo despliegue» da
  de alta en borrador, sin retención ni contrato: una licencia excluida (Llama 4,
  Qwen3.8-Flash-Next, AGPL) se rechaza y la razón queda en la auditoría
  (`deployment.rejected`). Editar las capacidades, la región, la ruta o el modelo
  caduca sus certificaciones por clase (`PATCH`, sin pantalla todavía).
- **Router** (`/router`, `api/admin/router_policies.py`; no se llama `router.py`
  porque taparía el `router` del paquete). El editor de cada perfil, tarea por tarea:
  calidad mínima, techo por llamada, hasta qué gama escala, razonamiento, muestreo
  del juez y modelo de reserva, y los techos del turno, que se pueden bajar y nunca
  subir. Guardar publica una **versión nueva** con su motivo (`router.policy_changed`).
  Debajo, la **vista previa**: cliente, agente opcional, tarea y perfil → qué
  elegiría el router, las alternativas y cada descartado con su motivo, sin llamar a
  ningún modelo (`POST /admin/router/preview`, el mismo `chain_for` del turno).
  `/router/anomalies`: los modelos de reserva y los `no_model` de los últimos 7 días,
  cliente a cliente con su GUC, y quién espera en la Bandeja por «Sin modelo
  disponible».
- **Certificaciones** (`/certifications`, `api/admin/certifications.py`). Por
  despliegue (batería, nota, métricas, fecha y si sigue vigente) y por agente (la
  suite, quién la pagó, estado), con filtros por despliegue y tarea, y el aviso si la
  batería está incompleta (sin el paquete `es` de τ-bench). «Lanzar una
  certificación» todavía responde que no se puede, y por qué: la batería por clase
  corre fuera de línea y la suite por agente es el trabajo `quality_check` de T147.

## Constructor (spec 047)

La calidad del constructor de agentes, en cuatro pestañas bajo `/builder` (historias 8 y
18; `api/admin/sector_tests.py`). Las tres primeras son tablas de plataforma: ningún dato
de un cliente. La cuarta, «Sectores sin guía», lee guías que son de cada cliente hasta
que Auphere las convierte.

### Pruebas del sector (`/builder/sector-tests`)

T090, requisitos 21.1, 21.2 y 54.10. Un selector con los seis sectores
(`builder/sectors.py`) y, de cada uno, la versión vigente, quién la publicó y cuándo, y
sus 12 pruebas: nombre, clave, persona simulada, primer mensaje, plan, estado esperado,
criterios del juez y si es crítica (`GET /admin/builder/sector-tests`). «Editar y
publicar versión nueva» abre el editor con la vigente: cada prueba se despliega, se
quita o se añade, y el panel comprueba lo mismo que `sector_catalog.SectorTest` antes
de enviar (exactamente 12, claves únicas en minúsculas, de 1 a 6 criterios, el estado
esperado como objeto JSON). Publicar es `POST /admin/builder/sector-tests/{sector}` con
`X-Operator-Id`; los rechazos (`twelve_tests_required`, `duplicate_key`,
`invalid_test`, `unknown_sector`) se dicen en palabras. Las suites de los agentes que
ya existen no cambian; los agentes nuevos del sector nacen con la versión nueva.

### Calibración del juez (`/builder/judge-calibration`)

T087, requisito 21.8. Dice arriba **qué modelo es el juez** (el de
`default_models()["judge"]`) y si **ya bloquea** publicaciones: solo cuando ese modelo
tiene la calibración aprobada y vigente (`judge.judge_calibrated(session, model=…)`,
spec 059, 5.4; la de otro modelo no cuenta). Si no, una prueba se decide solo por el
estado final. `GET /admin/builder/judge-calibration` devuelve `{judge_model,
judge_calibrated, reports}`. Debajo, el informe de un despliegue: el acuerdo con las etiquetas humanas
frente al umbral del 85 %, y cada criterio del conjunto etiquetado
(`judge_calibration_es.json`) con la etiqueta, lo que dijo el juez y si coinciden, con
el filtro «Solo los desacuerdos». Si hay varias, la tabla «Todas las calibraciones»
abre cada una (`?deployment=`). «Calibrar un despliegue» elige uno del catálogo y corre
`POST /admin/builder/judge-calibration`: una llamada al modelo por ejemplo, la paga
Auphere, y la pantalla espera el resultado.

### Evaluación del constructor (`/builder/eval`)

T100, requisito 54.4, CE-002 y CE-003. La última evaluación contra el banco
(`eval_bank_v2.json`; la pantalla dice cuántas descripciones tiene, `bank_size`, hoy
120) en dos cifras, cada una con su objetivo y la diferencia con la anterior: el
porcentaje de borradores que pasan el validador a la primera (objetivo 95 %) y el p90
del borrador (menos de 30 s; bajar es mejorar). La de la batería del sector sin edición
no se enseña mientras la evaluación no la mida (spec 059, 5.6). Debajo, el historial
(`GET /admin/builder/eval` devuelve `{bank_size, runs}`, las últimas 20). «Correr la
evaluación» acepta un número de descripciones (vacío: todas) y llama a `POST
/admin/builder/eval`, que no escribe nada en ningún cliente y responde cuando termina.

### Sectores sin guía (`/builder/sector-guides`)

T201, requisito 58.5, decisiones D47, D65 y D66; contrato
`contracts/admin-sector-guides.md`. Cuando el sector guardado de un cliente es «Otro»
(con una etiqueta libre, como «Gimnasio»), el constructor genera una guía **solo para
ese cliente**, con sus 12 pruebas, marcadas «Generada» en la consola (58.4). Es del
cliente (RLS) y nunca se comparte. Esta pestaña deja a Auphere ver qué etiquetas se
repiten y convertir una de esas guías en guía de Auphere.

- **El listado** tiene dos partes, y cada una se lee por su cuenta: si una falla, la
  otra sigue en pie.
  - **Las etiquetas sin guía que más se repiten** (`GET …/sector-guides/missing?limit=`,
    20 por defecto; «Ver hasta 100 etiquetas» pide `?limit=100`). La API las calcula al
    momento, cliente a cliente con su contexto puesto, así que puede tardar unos segundos:
    la sección enseña su esqueleto mientras tanto. Cada etiqueta dice cuántos clientes la
    tienen hoy y cuántas guías generadas vivas hay (sin revisar y revisadas), y lista hasta
    5 con «Revisar». Una etiqueta con clientes y sin ninguna guía generada dice que no hay
    nada que convertir. Una sin clientes (cambiaron de sector) sale al final, con sus guías.
  - **Guías de Auphere** (`GET …/sector-guides`): las de las plantillas, en el orden de los
    sectores, y las convertidas, cada una con su versión y sus pruebas; se despliega para
    leer lo que dice.
- **Una guía generada** (`/builder/sector-guides/{cliente}/{guía}`,
  `GET /admin/builder/generated-guides/{tenant_id}/{guide_id}`). Enseña la guía (qué
  preguntar, procedimientos, lo que pasa a una persona, herramientas) y sus pruebas. Los
  datos del cliente que la API encuentra al leerla (`client_data`: nombre, web, URL,
  correo, teléfono, dirección, sede o persona del equipo) salen **marcados en su sitio**,
  y arriba un resumen con un enlace a cada uno. La etiqueta del sector no cuenta como
  dato del cliente, salvo que sea su nombre o el de una de sus sedes (T217): entonces
  es como se llama, y sale marcada. Una guía sin sus 12 pruebas lo dice.
- **Revisar** (`POST …/review`, con `X-Operator-Id`). «Corregir la guía y las pruebas»
  abre los editores: la guía con sus límites y las pruebas con el mismo editor que el
  catálogo del sector. Los datos del cliente salen como error del campo donde están. La
  nota es opcional (hasta 300). Solo se envían `guide` y `tests` si cambiaron, para que
  la auditoría diga si se editó. La API vuelve a buscar datos del cliente en lo que queda
  guardado: si encuentra alguno responde `client_data_found`, no guarda nada, y la
  pantalla marca los nuevos hallazgos. Se puede revisar otra vez una ya revisada.
- **Convertir en guía de Auphere** (`POST …/promote`, con `X-Operator-Id`). Solo aparece
  si la API la da por `promotable`: revisada, sin datos del cliente y con 12 pruebas. Si
  no, la pantalla dice qué le falta. Mientras hay correcciones sin guardar tampoco
  aparece: lo que se convierte es lo guardado. Pide clave (`^[a-z_]{2,40}$`, propuesta a
  partir de la etiqueta; no puede ser la de un sector, `otro` ni la de otra guía),
  etiqueta (hasta 40) y motivo (de 3 a 300). Al convertirla, la guía pasa a la plataforma
  y sus 12 pruebas son la versión 1 de esa clave en el catálogo. Desde entonces, cada
  cliente de «Otro» con la misma etiqueta normalizada la recibe en lugar de generar la
  suya, aunque su ficha siga diciendo «Otro» (D66).
- **Rechazos en palabras** (`sector-guides/sector-guides.ts`): `unknown_guide`,
  `guide_not_reviewable`, `guide_not_reviewed`, `guide_already_promoted`,
  `guide_key_taken`, `guide_label_taken`, `client_data_found` (con sus hallazgos),
  `twelve_tests_required`, `invalid_test`, `duplicate_key` e `invalid_guide`. Un `400`
  es la sesión del operador y un `401`, el token del panel.
- Los botones esperan mientras la acción está en curso: nadie la envía dos veces.

Las llamadas viven en `lib/backend-sector-guides.ts`, y sus pruebas
(`lib/__tests__/backend-sector-guides.test.ts`) comprueban rutas, cabeceras y cuerpos
contra el contrato con la API simulada.

## Palancas del partner y del cliente (spec 047)

T172, historia 30 (requisitos 54.5, 54.6, 54.8, 54.9 y 54.11; `contracts/admin-api.md`
§5). Cada escritura lleva `X-Operator-Id`; la API firma la auditoría como
`operator:{correo}`. Los rechazos de la API se dicen en palabras (`lib/action-result.ts`).
Las llamadas viven en `lib/backend-levers.ts`; lo que comparten (el motivo de 3 a 300
caracteres, quién lo hizo, el dinero en `amount_micros`) en `lib/levers.ts`.

### Consola nueva: ya no hay interruptor

Desde el 2026-10-29 la consola nueva es la de todos los partners (migración
`0204_console_v2_for_all`; un partner nuevo nace con ella). La pestaña «Consola nueva»,
su ensayo y sus rutas (`/admin/partners/{id}/console-v2…`) se quitaron: lo que el panel
enciende o apaga por partner son los módulos (spec 032). Los informes de ensayo que ya
estaban siguen en `migration_reports`.

### Tope y moneda (`/partners/{id}/limits`)

`api/admin/partner_money.py`, requisitos 43.1, 46.5 y 54.5.

- **Construcción y pruebas**: la partida de este mes (`GET …/build-budget`): su estado
  («Con margen», «Cerca del tope» desde el 80 %, «Agotada») y lo gastado frente al tope.
  El formulario parte del tope vigente, en dinero y nunca en tokens, y en la moneda de la
  cuenta, que dice la API y el operador no elige. Importe (0 detiene la construcción) y
  motivo (`PUT …/build-budget`). Cambia el de este mes (subirlo desbloquea al momento) y
  el de los meses que vienen. Si la moneda cambió mientras tanto, la API responde
  `currency_mismatch` y la pantalla pide recargar.
- **«Pedir ampliación»**: quién la pidió y cuándo (`GET …/build-budget/requests`).
- **Moneda de la cuenta**: la de hoy (la de `GET …/build-budget`) y el cambio a la otra,
  EUR o USD, con motivo (`PUT …/account-currency`); si no se pudo leer, el operador
  elige. El diálogo
  avisa antes de que convierte el saldo que queda (comprado, incluido, límite de
  crédito) y el tope de este mes al cambio del BCE del día, y que deja un asiento.
  Después dice el cambio aplicado y el saldo comprado que queda; si ya estaba en esa
  moneda, que no se convirtió nada.

### Restricción soberana (Resumen del cliente)

`GET/PUT /admin/clients/{tenant_id}/sovereign` (`api/admin/client_controls.py`, 54.6):
solo proveedores europeos y modelos de pesos abiertos. Se activa o se quita con motivo;
el partner la ve como insignia y no la cambia. Un cliente sin ficha del negocio no la
admite (`no_business_profile`) y la tarjeta lo dice.

### Solo el admin enseña costes (54.11)

`lib/__tests__/costs-only-in-admin.test.ts` comprueba que los campos de coste de la API
(`internal_cost_usd`, `estimated_cost_micros`, `max_cost_per_call_micros`,
`turn_cost_ceiling_micros`, `current_price`, `meter_weights`) y `formatCostUsd` los usa el
admin y no aparecen en el código de la consola, la app, el escritorio ni los paquetes de
UI.
