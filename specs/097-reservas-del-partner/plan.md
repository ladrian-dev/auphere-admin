# Plan de implementación: el partner deja las reservas del cliente listas

**Rama**: `097-reservas-del-partner` (sale de `fix/tickets-au-consola`, 8c9be4f6) | **Fecha**: 2026-12-08 | **Spec**: [spec.md](spec.md)

**Entrada**: `specs/097-reservas-del-partner/spec.md`, aclarada el 2026-12-08. Diseño en [research.md](research.md), [data-model.md](data-model.md), [contracts/partner-reservas.md](contracts/partner-reservas.md), [contracts/calendar-link.md](contracts/calendar-link.md) y [quickstart.md](quickstart.md).

## Resumen

El partner configura Reservas del cliente desde Negocio con las pantallas del cliente. Para eso hacen falta cuatro cosas:

1. **Servicios compartidos.** Lo que hoy hacen las rutas lite de ajustes, equipo, calendario, bloqueos y plantillas pasa a funciones que reciben el cliente y el actor. Las rutas lite las siguen llamando, y las nuevas del partner (`/console/clients/{ref}/reservas/*`) también.
2. **El enlace del calendario** es un destino más de los enlaces de la 085 (`channel = 'calendar'`, con `staff_id`). Tiene su página pública `/connect/calendar` y tres llamadas públicas: empezar, comprobar y elegir. La autorización del proveedor, que dura una hora, se crea al pulsar «Conectar con Google». El enlace queda usado cuando la fila queda conectada con calendario.
3. **Las piezas de `components/reservas/settings`** reciben sus acciones inyectadas. La consola del cliente les pasa las de la lite, y Negocio del partner las suyas. Lo que el partner no puede hacer (ir a Google, elegir calendario) no se le inyecta, y la pieza no lo ofrece.
4. **La tarjeta «Agenda (Reservas)» del agente** enlaza a Negocio › Equipo o Reservas.

## Contexto técnico

- **Lenguaje:** Python 3.11 (API y worker, `uv`, `mypy --strict`) y TypeScript estricto (consola, Next.js 16 y React 19).
- **Dependencias:** las que ya existen: FastAPI, SQLAlchemy async, Alembic, Redis y la pasarela de Composio para Google Calendar. **Ninguna nueva.**
- **Almacenamiento:** Postgres, con la migración `0251_calendar_signup_links` (data-model.md). Redis: las claves de reintento y del freno de «refrescar» pierden el prefijo `lite:` (D2).
- **Pruebas:**
  - pytest (unit, integration e isolation) sobre una base propia: `nexus_test_au` o una nueva, nunca la compartida;
  - vitest en la consola;
  - la validación con Google real es manual en staging (quickstart.md).
- **Plataforma:** la API en AWS (ECS) y la consola en Vercel. La app móvil regenera su esquema y solo cambia la fila del profesional, que enseña la cuenta conectada; sale por OTA.
- **Rendimiento:** no aplica. Una conexión son unas cuatro llamadas por token, dentro del límite de 10 por minuto.
- **Restricciones:**
  - la página pública nunca pone el token en su dirección (040);
  - la consola no guarda credenciales del backend;
  - toda acción del navegador va por `settleAction`, y las inyectadas se envuelven donde se llaman (AU-5).

## Comprobación contra la constitución

| # | Principio | ¿Cumple? | Prueba / justificación |
|---|---|---|---|
| I | Aislamiento; `tenant_id` del contexto | ☑ | Las rutas del partner usan `client_scope`, y las públicas corren bajo `tenant_scoped_session(link.tenant_id)`. FK compuesta `(tenant_id, staff_id)`. Prueba nueva `tests/isolation/test_097_reservas_partner_scope.py`. `test_console_scope.py` y `test_lite_route_scope.py` cubren solas las rutas nuevas. |
| II | Superficie de confianza | ☑ | `1`, la página pública de las specs 040 y 085: tres llamadas más con el mismo token. Las rutas del partner son `0`. |
| III | Lo leído es dato | ☑ | Los nombres de calendario y la cuenta que da Google se muestran como texto. No se interpretan. |
| IV | Acción consecuente con humano | ☑ | Desconectar y archivar piden confirmación con el nombre y la cuenta. Conectar lo decide el profesional en Google. La auditoría nombra a la persona (`console:<correo>`, `client:<correo>`) o al enlace (`link:{id}`), y guarda la cuenta que entró. |
| V | La pantalla no miente; la ausencia se diseña | ☑ | Los estados están en la spec (casos límite), en contracts/calendar-link.md y en las secciones de Negocio: apagado, vacío, modo mesas, solo lectura, 412, enlace enviado, no disponible. Lo que el partner no puede hacer no se le enseña. |
| VI | Por API | ☑ | No aplica: no hay agente operando la consola. |
| VII | Test primero | ☑ | Cada requisito nace como prueba en tasks.md, y se ve en rojo antes de implementar. |
| VIII | Licencias | ☑ | Ninguna dependencia nueva. |
| IX | La KB es dueña del porqué | ☑ | `research/2026-12-08-reservas-del-partner.md`, enlazada desde la spec, y la nota enlaza a la spec. |

### Las tres puertas que `/speckit-tasks` comprueba

| Puerta | Respuesta | Tarea que la cubre |
|---|---|---|
| **Aislamiento** | Garantía 1 (RLS y separación entre clientes). Cuatro pruebas: (a) un profesional, bloqueo o enlace de otro cliente da 404 en toda ruta nueva; (b) el token de un cliente no lee ni toca otro; (c) un enlace usado, anulado o caducado no llama al proveedor; (d) la FK compuesta impide un enlace a un profesional de otro cliente. Las rutas lite siguen dando 403 al partner. | Las pruebas de aislamiento de tasks.md, en `tests/isolation/test_097_reservas_partner_scope.py` |
| **Licencias** | Ninguna dependencia nueva | — |
| **Medidor** | Nada: configurar no gasta modelo, reloj ni herramientas de pago. Las llamadas a Composio son las de hoy, ahora desde la página pública. | — |

## Estructura

### Documentación

```text
specs/097-reservas-del-partner/
├── spec.md, plan.md, research.md, data-model.md, quickstart.md
├── contracts/partner-reservas.md, contracts/calendar-link.md
├── checklists/requirements.md
└── tasks.md            (/speckit-tasks)
```

### Código que cambia

```text
API (apps/api)
alembic/versions/0251_calendar_signup_links.py                       nueva (data-model.md)
src/nexus_api/db/models/channel_signup_link.py                       staff_id, canal y modo nuevos
src/nexus_api/services/reservations/configure.py                     nueva: ajustes, equipo, bloqueos y
                                                                    calendario con cliente y actor; audita
src/nexus_api/services/reservations/calendar_sync.py                 al conectar con calendario, deja usado
                                                                    el enlace vivo del profesional
src/nexus_api/services/channel_signup_links.py                       mint de calendario (por profesional),
                                                                    recent_links por canal, consumir y anular
                                                                    los de un profesional
src/nexus_api/api/console/lite/reservas.py                           llama a configure.*; ruta calendar/link;
                                                                    connect con share → 422 use_calendar_link
src/nexus_api/api/console/lite/reservas_schemas.py                   CalendarStatus gana el enlace vivo
src/nexus_api/api/console/reservas.py                                nueva: rutas del partner (contracts)
src/nexus_api/api/console/channel_signup.py                          info de calendario sin caer a WhatsApp;
                                                                    calendar/start, calendar/refresh, PUT calendar
src/nexus_api/api/console/whatsapp.py                                la lista de enlaces filtra los de canales
src/nexus_api/services/client_ownership.py                           comprobar que mover anula los de calendario
src/nexus_api/api/console/__init__.py (o donde se montan)             montar el router nuevo
tests/isolation/test_console_scope.py                                cuerpos mínimos de las escrituras nuevas
tests/isolation/test_097_reservas_partner_scope.py                   nueva
tests/integration/reservas/test_097_*.py                             nuevas (tasks.md)
scripts/export_openapi.py --check                                    regenerar el esquema de la app

Consola (apps/console/src)
components/reservas/settings/actions-context.tsx                     nueva: el contrato de acciones inyectadas
components/reservas/settings/*.tsx                                   leen las acciones del contexto, no de la lite
components/reservas/settings/staff-calendars.tsx                     enlace de 7 días, anular, copiar de nuevo;
                                                                    ir a Google y elegir, solo si se inyectan
app/(console)/reservas/*                                             la consola del cliente inyecta las suyas
app/(console)/clients/[ref]/business/reservas-actions.ts             nueva: acciones del partner
app/(console)/clients/[ref]/business/page.tsx                        carga ajustes, equipo y plantillas si
                                                                    Reservas está encendido
components/business/sections/business-sections.tsx                  secciones Equipo y Reservas
components/business/sections/services-section.tsx                   «Quién lo hace» y avisos
app/(console)/clients/[ref]/business/actions.ts                      serviceBody con staff
lib/backend/reservas-partner.ts (o en backend.ts)                     llamadas a /console/clients/{ref}/reservas
lib/backend.ts                                                       las tres llamadas públicas del calendario
app/connect/calendar/[token]/route.ts                                nueva: cookie y 303
app/connect/calendar/page.tsx, actions.ts                            nuevas: la página del profesional
components/builder/agenda-model.ts                                   reasonLink a Negocio › Equipo o Reservas
i18n/lanes/*.ts                                                      textos nuevos, es y en

App móvil (apps/mobile)
src/api/openapi.json, src/api/schema.gen.ts                          regenerados
src/api/reservas.ts, src/features/reservas/format.ts                 la fila del profesional enseña la cuenta
                                                                    conectada (10.3); la API ya la manda. Por OTA

Documentos
docs/reservas.md, docs/canales.md, docs/console.md                   el enlace nuevo y las secciones de Negocio
specs/043-reservas/spec.md                                           enmienda de 9.2, 12.2, 12.8 y 12.9
specs/048-retirar-agendapro/plan.md                                  enmienda de la decisión 24
```

**Estructura elegida:** la del monorepo. API en `apps/api`, consola en `apps/console`. La app móvil regenera su esquema y enseña la cuenta conectada en la fila del profesional, que hoy no enseña.

## Orden

1. **Base:** la migración, el modelo y `configure.py` con las rutas lite pasando por él. Sus pruebas actuales deben seguir en verde: es una extracción, no un cambio.
2. **H1 y H2** (P1): las rutas del partner, las acciones inyectadas, las secciones de Negocio y «Quién lo hace». Entregan valor sin el calendario.
3. **H3** (P2): el enlace, la página pública, consumir al conectar, desconectar desde el partner, el «Copiar enlace» del cliente y la cuenta conectada en la app. Va después de H1, porque usa su router y sus acciones.
4. **H4** (P3): la tarjeta del agente.
5. **Cierre:**
   - enmiendas y documentos;
   - el esquema de la app regenerado;
   - `verify.sh` entero, con `mobile`;
   - las puertas de UI 1 a 4;
   - `/cso`;
   - la prueba manual con Google real en staging.

## Complejidad que hay que justificar

| Qué | Por qué | Lo más sencillo, descartado |
|---|---|---|
| Sacar a `configure.py` lo que hacen las rutas lite | La spec pide las mismas reglas, los mismos mensajes y la misma auditoría (1.4, 9.1 y 10). Dos copias divergen | Copiar los cuerpos de las rutas lite en las del partner |
| Inyectar las acciones en las piezas de Reservas | Las piezas importan hoy las acciones de la lite, que exigen una persona del cliente | Duplicar las piezas para el partner |
| Consumir el enlace desde `calendar_sync` | El profesional puede autorizar y no volver a la página: la conexión la completa el worker (spec 8.6, casos límite) | Consumir al pulsar, que dejaría sin enlace a quien cancela en Google |
| Filtrar `recent_links` por canal | Si no, la lista de enlaces de WhatsApp del partner enseñaría los del calendario | — |

## Riesgos

- **El riesgo aceptado de la decisión 4:** el partner puede desconectar y conectar su propia cuenta. Lo frenan la cuenta visible, la auditoría y el uso único (nota de KB). No hay tarea que lo cierre: es una decisión de Luis.
- **El riesgo aceptado del enlace a medias (2026-12-09):** si el profesional autoriza y se va sin elegir calendario, quien tenga la URL ve y elige entre los calendarios de esa cuenta hasta que el enlace caduque o se anule. Viene de la decisión 3; Luis lo aceptó tras el `/cso` (spec, clarificaciones del 2026-12-09). No hay tarea que lo cierre.
- **Las claves de Redis cambian de nombre:** al desplegar se pierde la memoria de reintentos de las últimas 24 h. Un reintento justo en ese momento podría crear un profesional dos veces. Es aceptable, y se dice en el PR.
- **Composio no probado de punta a punta en local:** la pasarela es un doble en las pruebas. La conexión real se prueba a mano en staging (quickstart.md).
