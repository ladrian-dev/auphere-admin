# Plan de implementación: el calendario del centro, y los calendarios dentro de Reservas

**Rama**: `100-calendario-del-centro` | **Fecha**: 2026-12-09 | **Spec**: [spec.md](spec.md)

**Entrada**: `specs/100-calendario-del-centro/spec.md`

## Resumen

Son dos entregas en una rama.

1. **Mover el bloque de calendarios (historia 1, solo consola).** «Calendarios de Google» sale de Equipo y pasa al final de Reservas, en Negocio de la consola del partner. Mismas piezas y mismas acciones. Se puede fusionar sola, antes que lo demás.
2. **El calendario del centro (historias 2 y 3).** Es un espejo en Google de todas las reservas vivas del negocio, con profesional, servicio y cliente.
   - **Tablas:** una conexión por cliente (`reservation_center_calendar`) y una referencia por evento (`reservation_center_events`), las dos con RLS forzada.
   - **Exclusividad:** un disparador impide que un calendario sea a la vez de un profesional y del centro.
   - **El enlace:** el de la 097, con un canal nuevo, `calendar_center`.
   - **La pasada:** la misma de `calendar_sync`, con una parte del centro que no puede romper a los profesionales.
   - **Lo antiguo:** la lectura del «Google del negocio» (023) ignora la marca del centro.

Las decisiones y lo descartado están en [research.md](research.md).

## Contexto técnico

- **Lenguajes:** Python 3.11 (API y worker, con `uv`) y TypeScript con Next.js 16 y React 19 (consola, `pnpm`).
- **Dependencias principales:** FastAPI, SQLAlchemy async, Alembic, Dramatiq/worker propio, Composio (toolkit `googlecalendar`) y `@nexus/ui`. **No entra ninguna dependencia nueva.**
- **Almacenamiento:** PostgreSQL. Dos tablas nuevas y cambios en `channel_signup_links` y `console_audit_vocabulary` (migración `0252_center_calendar`).
- **Pruebas:**
  - pytest para API, aislamiento y worker. El worker va aparte y con `--with lupa`.
  - Vitest con Testing Library en la consola.
  - Las pruebas usan el doble de la puerta de Google (`tests/integration/reservas/_calendars.py`).
- **Plataforma:**
  - la API y el worker, en AWS ECS;
  - la consola, en Vercel;
  - la app móvil, que solo regenera su esquema.
- **Tipo de proyecto:** monorepo web, con API, worker y consola.
- **Rendimiento:**
  - una reserva cambiada se ve en Google en menos de 5 minutos (el cron va cada 120 s);
  - 200 reservas por venir quedan escritas en menos de 5 minutos (100 escrituras por pasada como mucho);
  - la parte del centro tiene un tope de 90 s por pasada (D10): si salta el límite de 300 s, la pasada entera del cliente se deshace, con lo de los profesionales incluido;
  - «Comprobar» del centro escribe como mucho 10 eventos en 10 s; el resto queda para el cron.
- **Restricciones:**
  - la pasada nunca escribe en `reservations` ni en `reservation_center_events` dentro de su transacción (`_own_tx`);
  - las llamadas al proveedor, fuera del bucle de eventos y sin reintentos solos (043, 12.12);
  - textos sin punto y coma (`words.test.ts`).
- **Escala:** decenas de clientes con Reservas, cada uno con 1 a 20 profesionales y hasta unos cientos de reservas en 60 días.

## Comprobación de la constitución

*Puerta antes de la Fase 0, vuelta a comprobar después del diseño: verde.*

| # | Principio | ¿Cumple? | Prueba o justificación |
|---|---|---|---|
| I | Aislamiento entre tenants. `tenant_id` del contexto, nunca del llamante | ☑ | Las dos tablas nuevas tienen RLS `FORCE` y clave ajena compuesta a `reservations`. El enlace queda atado a un cliente. Las rutas nuevas del partner van por `client_scope` y las de la lite toman el cliente de la sesión. Pruebas: `tests/isolation/test_center_calendar_isolation.py` (nueva) y el barrido de `test_console_scope.py`. |
| II | Corte por superficie de confianza | ☑ | Superficie `1`, la página `/connect/calendar` ya abierta (040, 085, 097). No se abre otra: el enlace gana un destino. |
| III | Lo leído es dato, nunca instrucción | ☑ | De Google solo entran ids y horas de eventos con nuestra marca. No se leen títulos (3.5 y 3.7) y no pasa nada al agente. |
| IV | Acción consecuente con persona y auditoría | ☑ | Conectar, elegir, desconectar y el enlace dejan `AuditLog` con el actor (9.4). La desconexión pide confirmación (7.2). |
| V | Estados honestos; la ausencia se diseña | ☑ | Siete estados en la fila (9.1). El analista ve sin botones. Con Reservas apagado, el bloque no sale y el aviso de la 097 dice dónde se enciende. Un fallo del centro se ve en su fila, sin tocar a los profesionales. |
| VI | Por API, nunca navegando la consola | ☑ | Todo por rutas `console.*` y la pasada del worker. |
| VII | Test primero, sin `skip` | ☑ | Cada criterio EARS tiene su prueba en `tasks.md`, escrita y vista en rojo antes de implementar. |
| VIII | Licencias | ☑ | Ninguna dependencia nueva. |
| IX | La KB es dueña del porqué | ☑ | `[[research/2026-12-09-calendario-del-centro]]`. |

### Las tres puertas que comprueba `/speckit-tasks`

| Puerta | Respuesta | Tarea que la cubre |
|---|---|---|
| **Aislamiento** | Garantía **1 (RLS)**:<br>1. la conexión y las referencias del centro son del cliente;<br>2. el enlace del centro de un cliente no toca otro;<br>3. una referencia no apunta a una reserva de otro cliente;<br>4. un enlace muerto no reabre Google;<br>5. las rutas nuevas, en el barrido. | Tareas de `tests/isolation/test_center_calendar_isolation.py`, una por cada una de las cinco, y el barrido de `test_console_scope.py`. |
| **Licencias** | Ninguna dependencia nueva. | No aplica. |
| **Medidor** | Nada. Escribir en Google no se cobra al cliente. | No aplica. |

## Estructura

### Documentación

```text
specs/100-calendario-del-centro/
├── spec.md
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/center-calendar.md
├── checklists/requirements.md
└── tasks.md            # /speckit-tasks
```

### Código

```text
apps/api/
├── alembic/versions/0252_center_calendar.py                 # tablas, disparador, enlace, vocabulario
├── src/nexus_api/services/reservations/
│   ├── calendar_sync.py           # marca del centro, busy() la ignora, _using() mira el centro,
│   │                              # puerta: create_event con título y zona; center_events()
│   ├── center_calendar.py         # NUEVO: conexión, título, pasada del centro (_sync_center)
│   ├── configure.py               # link/connect/choose/disconnect/refresh del centro (sin need("services"))
│   └── admin.py                   # apply_choice: el centro sobrevive al cambio de modo (comentario + prueba)
├── src/nexus_api/services/channel_signup_links.py           # canal calendar_center: mint, revoke, consume
├── src/nexus_api/services/tenant_lifecycle.py               # revoca también la conexión del centro
├── src/nexus_api/api/console/lite/reservas.py               # rutas lite del centro
├── src/nexus_api/api/console/lite/reservas_schemas.py       # SettingsOut.center_calendar, used_by
├── src/nexus_api/api/console/reservas.py                    # rutas del partner del centro
├── src/nexus_api/api/console/channel_signup.py              # despacha por canal
└── tests/
    ├── integration/reservas/test_calendario_del_centro.py   # NUEVO
    ├── integration/reservas/test_100_center_link.py          # NUEVO (enlace y página)
    ├── integration/reservas/test_100_center_migration.py     # NUEVO (0252, disparador)
    ├── unit/test_reservations_center_title.py                # NUEVO (título y huella)
    └── isolation/test_center_calendar_isolation.py           # NUEVO
apps/worker/                       # sin cambios de código; su suite corre (cron existente)
apps/console/src/
├── components/business/sections/team-section.tsx            # sin calendarios
├── components/business/sections/reservas-business-section.tsx # bloque «Calendarios de Google»
├── components/business/sections/business-sections.tsx       # comentarios y refresh
├── components/reservas/settings/center-calendar.tsx         # NUEVO
├── components/reservas/settings/actions-context.tsx         # acciones del centro
├── components/reservas/settings/services-settings.tsx       # fila del centro
├── components/reservas/settings/capacity-settings.tsx       # fila del centro
├── app/(console)/reservas/{actions.ts,settings-actions.ts}
├── app/(console)/clients/[ref]/business/reservas-actions.ts
├── lib/backend/{reservas.ts,reservas-partner.ts}
├── app/connect/calendar/*                                   # variante del centro
└── i18n/lanes/reservas.ts
apps/mobile/src/api/              # esquema regenerado (pnpm gen)
docs/reservas.md · docs/console.md
specs/043-reservas/spec.md · specs/097-reservas-del-partner/spec.md   # enmiendas (requisito 11)
```

**Decisión de estructura:** la lógica del centro va en un módulo propio, `center_calendar.py`. Así no crece aún más `calendar_sync.py`, que ya tiene 2.042 líneas. Reutiliza su puerta, `_own_tx`, `_failure` y las constantes. `sync_tenant` llama al centro en un solo punto.

## Orden de entrega

1. **Historia 1 (P1).** Solo consola y documentos. Se puede fusionar antes, como un PR propio si Luis quiere verla ya en staging.
2. **Base:** la migración, el disparador, el canal del enlace y el vocabulario, con sus pruebas de aislamiento en rojo primero.
3. **Historia 2 (P2):** la pasada del centro en servicios, las rutas, la página y la consola.
4. **Historia 3 (P3):** el título de aforo y el cambio de modo.
5. **Cierre:**
   - las enmiendas de la 043 y la 097, y los documentos;
   - el esquema de la app (`export_openapi.py`, `pnpm gen`, `verify.sh mobile`);
   - las cuatro puertas de UI del espacio de trabajo, sobre el bloque movido y la fila del centro:
     - `ui-states-checklist`;
     - `a11y-audit`;
     - `responsive-audit`;
     - `design-tokens`;
   - `verify.sh lint` (ruff y `mypy --strict`), las suites tocadas, la suite entera del worker y `next build` de la consola;
   - el `/cso`.

## Seguimiento de la complejidad

Ninguna violación de la constitución que justificar. Lo único que la spec no pedía es el módulo nuevo, `center_calendar.py`, y está justificado arriba.
