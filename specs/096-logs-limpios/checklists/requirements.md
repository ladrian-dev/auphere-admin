# Specification Quality Checklist: logs limpios

**Purpose**: Validate specification completeness and quality before proceeding to planning
**Created**: 2026-12-06
**Feature**: [spec.md](../spec.md)

## Content Quality

- [x] No implementation details (languages, frameworks, APIs)
- [x] Focused on user value and business needs
- [x] Written for non-technical stakeholders
- [x] All mandatory sections completed

## Requirement Completeness

- [x] No [NEEDS CLARIFICATION] markers remain
- [x] Requirements are testable and unambiguous
- [x] Success criteria are measurable
- [x] Success criteria are technology-agnostic (no implementation details)
- [x] All acceptance scenarios are defined
- [x] Edge cases are identified
- [x] Scope is clearly bounded
- [x] Dependencies and assumptions identified

## Feature Readiness

- [x] All functional requirements have clear acceptance criteria
- [x] User scenarios cover primary flows
- [x] Feature meets measurable outcomes defined in Success Criteria
- [x] No implementation details leak into specification

## Notes

- Los nombres de campo y de evento (`error.kind`, `version`, `http.request`, `inbound.outcome`, `outbound.outcome`…) aparecen en la spec a propósito: son el contrato que leerán los monitores de la spec A3, no un detalle de implementación. Está dicho en Supuestos.
- La spec nombra pgbouncer, las imágenes `api` y `worker` y los eventos que sustituye para acotar el alcance y aplicar «un flujo por concepto», no para fijar cómo se hace.
- Revisión del 2026-12-07, contra el código de `develop` c64d2439:
  - el Requisito 7 parte de los eventos que ya existen (`llm.call_complete`, `outbound.dispatcher.*`, `pipeline.skipped.*`, `tool.error`, `<cron>.tick`) y los sustituye en lugar de añadir otros al lado;
  - `reply.delivered` pasa a llamarse `outbound.outcome`, con la razón escrita junto al requisito;
  - el Requisito 2 parte de que el worker no enlaza nada al contexto de sus logs (su docstring dice lo contrario);
  - el criterio 1.5 define la forma de la secuencia y lo que queda fuera;
  - el criterio 1.7 y el test 8.3 cubren el punto 12 de ADR-051 (ningún texto de mensajes);
  - el Requisito 9 protege lo que lean los filtros de métricas de CloudWatch (cuatro conocidos en Terraform) y el test de aislamiento 78.
  - los crons de menos de 5 minutos agregan sus pasadas buenas (7.5), para que los eventos de cierre no sumen más líneas de las que quita pgbouncer;
  - dentro de herramientas y llamadas al modelo los errores van sin mensaje (4.4), y el test 8.3 lo prueba con fallos que llevan el centinela;
  - el catálogo citado es el de la 047 (`contracts/events.md` §5), con sus reglas (sin `**kwargs`, `outcome` y no `result`).
- Enmiendas durante `/speckit-plan` (2026-12-07), al cruzar la spec con el código:
  - criterio 1.8: los identificadores del proveedor que llevan dentro el del cliente (el `wamid` lleva el teléfono en base64);
  - 4.4 y 8.3: la marca de «sin texto» viaja con la excepción, y el test mira también los logs que registran el fallo más arriba;
  - 7.7: los cinco eventos de cierre tienen catálogo propio (`contracts/events.md`), barrido con el mismo escáner que el de la 047;
  - `outbound.outcome` cubre 13 finales de hoy, dos de ellos sin rastro, y uno que escribía el teléfono en claro;
  - 7.4: los crons son las tareas periódicas del `scheduler` (más de 40);
  - CE-006 sube a 200.000 líneas al mes por la agrupación de 7.5 (unas 165.000 medidas);
  - Fuera de alcance añade los descartes del webhook antes de encolar, los envíos que no pasan por el despachador, las herramientas de Companion y el Sensitive Data Scanner (A2).
- Enmiendas tras `/speckit-analyze` (2026-12-07):
  - la cabecera declara la superficie `0` (constitución §II);
  - **1.5 cambia de fondo**: con prefijo de BSUID se sustituye el BSUID entero, para que dé el mismo seudónimo que en un campo (1.3);
  - 7.1 nombra los mensajes guardados sin turno (baja, reacción);
  - el supuesto de la clave en prod remite a la decisión pendiente de Luis.
- Enmiendas al implementar (2026-12-08):
  - `event` sale de los campos exentos (`data-model.md` §2): en `logging` estándar es el mensaje formateado y puede llevar un teléfono.
  - El arnés de T016 va por defecto por el camino de producción (ventana de 3000 ms: guardar, programar y `execute_due_turn`), y también sin ventana.
  - `hide_parameters` no basta: Postgres repite la fila en su mensaje. La cadena resume los errores de Postgres que pueden repetirla: tipo, `sqlstate` y nombres (`log-record.md` §2). Las clases 08, 28, 40, 53, 57 y 58 conservan su texto, por la alarma de R8.
  - El barrido de T019 mira también los parámetros con tipo de excepción, `getattr(e, "message")` y los alias dentro del mismo cuerpo (`data-model.md` §5).
  - Las lecturas de código del proveedor junto a `error=exc` pasan a `error_code=`, y quedan en `error.code` (contrato §2, T026).
- Pasaron `/speckit-plan`, `/speckit-tasks` y `/speckit-analyze`; queda una decisión abierta para Luis (paso 5 del despliegue: prod antes de `main`), que no bloquea staging.
