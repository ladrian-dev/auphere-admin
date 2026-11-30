# Implementation Plan: preguntas frecuentes sugeridas, pocas, distintas y a petición

**Branch**: `084-faq-sugeridas` (worktree `funny-pare-ffd5f3`) | **Date**: 2026-11-26 | **Spec**: [spec.md](spec.md)

**Input**: `specs/084-faq-sugeridas/spec.md`

## Summary

El constructor del cliente (`services/builder/client_profile.py`, trabajo `client_builder`)
deja como mucho 2 preguntas por pasada, deduplica por la pregunta normalizada contra todo
lo que el cliente ya tiene o ya vio, y le pasa al modelo lo pendiente y lo descartado.
«Sugerir otra» es la misma ruta (`POST …/business/builder`) con `{"only": "faq"}`, que
encola el mismo trabajo marcado en `progress.input.only`; el trabajo pide solo preguntas y
deja como mucho 1. En la consola, `faqs-section.tsx` enseña dos por confirmar a quien
decide, con el total en el título, y el botón «Sugerir otra» saca primero lo que espera y
solo después llama al constructor, reutilizando la espera de trabajos de la consola
(`waitForJob`) y la lectura de la ficha (`getBusinessAction`).

## Technical Context

**Language/Version**: Python 3.12 (API y worker, `uv`); TypeScript strict (Next.js 16, React 19) en `apps/console`.

**Primary Dependencies**: FastAPI, SQLAlchemy async, Dramatiq/worker propio; `@nexus/ui` (Button, Skeleton, StatusBadge) en la consola. **Ninguna dependencia nueva.**

**Storage**: PostgreSQL con RLS forzada: `business_suggestions`, `business_faqs`, `jobs`. **Sin migración** (la última es la `0244`, de la spec 085).

**Testing**: pytest (unitarias, integración con base propia, aislamiento), vitest + Testing Library + axe en la consola.

**Target Platform**: AWS (staging desde `develop`).

**Project Type**: web-service + consola web.

**Performance Goals**: «Sugerir otra» con preguntas esperando: inmediato (sin red). Con modelo: una llamada `build` como la del constructor de hoy, más corta; CE-003 < 30 s.

**Constraints**: la lista para el modelo, como mucho 40 + 40 preguntas (≤ 300 caracteres cada una). El candado de escritura es de transacción (`pg_advisory_xact_lock`), así que se suelta solo.

**Scale/Scope**: por cliente, decenas de preguntas.

## Diseño

### Servidor (`services/builder/client_profile.py`)

- `MAX_FAQS = 2` (pasada completa) y `MAX_FAQS_ONE = 1` («Sugerir otra»); `ASK_FAQS = 3`
  candidatas pedidas en los dos casos (1.3), escrito en el prompt.
- `normalize_question(q)`: `casefold`, NFKD sin marcas combinantes, todo lo que no es
  letra o dígito a espacio, espacios juntos (2.1).
- `seen_questions(session)` → `(normalized: set[str], pending: list[str], dismissed:
  list[str])`: todas las `business_faqs` del cliente (también las archivadas) y todas las
  `business_suggestions` con `pointer` `/faqs/…`; `pending` son las propuestas sin decidir
  y `dismissed` las descartadas más las preguntas archivadas, las 40 más recientes de cada
  una (2.3). Todo filtrado por `require_current_tenant()` además de la RLS (7.1).
- `write_proposals(..., only=None)`: toma antes `pg_advisory_xact_lock` por
  `faq-proposals:{tenant_id}` (2.5); deduplica cada candidata por la normalizada contra
  `seen` y contra las ya aceptadas en esta pasada (2.1, 2.2); escribe como mucho
  `MAX_FAQS` o `MAX_FAQS_ONE`; el valor es `{q, a}` sin `suggested` (6.1). Con
  `only="faq"` no toca políticas ni `suggested_agents` (4.3).
- `build_client_profile`: lee `progress.input.only` del trabajo; arma el prompt con
  `fence(..., tag="pendientes")` y `fence(..., tag="descartadas")` (2.3, 2.4); con
  `only="faq"` usa `SYSTEM_ONE_FAQ` (solo `{"faqs": [...]}`); sin modelo, `offline_output`
  y la primera que no repite (4.5).
- `launch_client_builder` no cambia: su idempotencia mira `input.fingerprint`, que el
  trabajo de una sola pregunta no lleva (4.4).

### Ruta (`api/console/client_builder.py`)

- `POST /clients/{ref}/business/builder` con cuerpo opcional `BuilderJobIn {only:
  Literal["faq"] | None}` (`extra="forbid"`). Orden: `require_build_room` (402, 3.9) →
  `resolve_mapping` (404 opaco, 7.2) → con `only="faq"`, si hay un `client_builder` en
  `queued`/`running` con `progress.input.only == "faq"`, devuelve su id (4.2); si no, crea
  el trabajo con `progress.input = {"only": "faq", "reason": "another"}` (4.1). Sin cuerpo,
  como hoy (4.7).

### Worker

- `jobs/handlers/client_builder.py` **no cambia**: ya mide con `usage_turn(source=builder)`
  y el trabajo lee su `only` en `build_client_profile` (5.1).

### Consola

- `lib/backend/agent-life.ts`: `startClientBuilder(ref, body?)`.
- `business/client-builder-actions.ts`: `suggestFaqAction({ref})` (`clients:write`), que
  llama a `startClientBuilder(ref, {only: "faq"})`; la espera reutiliza
  `clientBuilderJobAction` y la lectura, `getBusinessAction`.
- `business/sections/faqs-section.tsx`:
  - la cola de «Por confirmar» = guardadas como sugeridas + propuestas, en ese orden;
  - `shown` (2 por defecto) solo para quien escribe (3.1, 3.10); el título lleva el total;
  - al decidir, `shown` baja hasta 2 y la siguiente ocupa el sitio (3.2);
  - «Sugerir otra» / «Sugerir una pregunta» (3.3–3.5): si hay cola sin ver, `shown + 1`;
    si no, `suggest` → `waitForJob(poll)` → `load` → nuevas sugerencias; esqueleto con
    `Skeleton` de la altura de una tarjeta y `aria-busy`; región `role="status"`
    `aria-live="polite"` que anuncia «Pensando otra pregunta…», la nueva o el vacío (3.4,
    3.6, 3.7); `role="alert"` con «Reintentar» para el fallo y el 402 (3.8, 3.9); sin
    botón si la ficha no cargó (3.11).
- `i18n/lanes/amendment.ts`: las claves nuevas, junto a las de `business.faqs.*`.
- Sin colores nuevos: `Button` (variant `outline`, `size="sm"`, 32 px), `Skeleton`,
  `StatusBadge`, tokens `text-muted-foreground`, `text-destructive`, `border-input`.

### Documentación viva (mismo commit)

- `docs/ficha-del-negocio.md` § «El constructor del cliente»: 2 por pasada, deduplicación
  normalizada, lo que ve el modelo, «Sugerir otra».
- `docs/console.md` § Preguntas frecuentes: dos a la vista y «Sugerir otra».

## Coste y medida

Una llamada `build` de «Sugerir otra» lleva el prompt de sistema corto (~250 tokens), la
ficha en JSON (la misma de la pasada completa, típicamente 1.000–3.000 tokens), las dos
listas (≤ 80 preguntas, ~1.500 tokens en el peor caso) y devuelve ≤ 3 preguntas (~200
tokens). Es menos que la pasada completa de hoy, que además pide políticas, agentes y 8
preguntas. **Sin medir**: se mide en staging contando los eventos `build` del turno
`job:{id}` (T018). Paga Auphere en «Construcción y pruebas» hasta el tope del partner; sin
partida, 402 y nada encolado.

## Constitution Check

| # | Principio | ¿Cumple? | Prueba / justificación |
|---|---|---|---|
| I | Aislamiento; `tenant_id` del contexto; whitelist exhaustiva | ☑ | `tests/isolation/test_084_faq_suggestions_scope.py` (T004): lo de otro cliente ni llega al modelo ni descarta; el `ref` ajeno da 404 sin trabajo. Las consultas nuevas filtran por `require_current_tenant()` y corren bajo `tenant_scoped_session`. Sin herramientas nuevas. |
| II | Corte por superficie | ☑ | Superficie `0`, ya abierta. Ni ruta nueva ni tipo de trabajo nuevo. |
| III | Lo leído es dato | ☑ | Las listas van vallas con `fence` (neutraliza las etiquetas) y el sistema dice que son datos; prueba T003 (cerrar `</descartadas>` desde una pregunta). Sin navegador ni `shell_local`. |
| IV | Acción `mutates` con persona | ☑ | El constructor no escribe en la ficha: deja propuestas que decide una persona (18.2, 60.7), como hoy. |
| V | Estados honestos; la ausencia se diseña | ☑ | Cinco estados del bloque nuevo (T011): cargando (esqueleto), vacío («Sugerir una pregunta»), error (fallo, 402), parcial (la ficha no cargó: sin botón; cola con total en el título), ideal. Sin botón apagado. |
| VI | Por API, nunca navegando la consola | ☑ | No aplica: no hay agente que opere la consola. |
| VII | Test primero | ☑ | Cada criterio nace como prueba en rojo (T002–T005, T009–T011) antes de T006–T008 y T012–T014. Ningún `skip`. |
| VIII | Licencias | ☑ | Ninguna dependencia nueva. |
| IX | KB dueña del porqué | ☑ | `[[research/2026-11-26-beta-jemma-p0-p1]]`; la nota enlazará a `specs/084-faq-sugeridas/` (T019). |

### Las tres puertas que `/speckit-tasks` comprueba

| Puerta | Respuesta | Tarea que la cubre |
|---|---|---|
| **Aislamiento** | Garantías 1 (RLS) y 7 (el modelo solo ve su tenant) | T004 en `tests/isolation/test_084_faq_suggestions_scope.py` |
| **Licencias** | Ninguna dependencia nueva | — (nada que leer) |
| **Medidor** | Modelo, tarea `build`, origen `builder`, turno `job:{id}`, «Construcción y pruebas» | T005 (prueba de la medida), T018 (medida en staging) |

**Complejidad que hay que justificar:** el candado de escritura por cliente (2.5) no lo pedía
la historia, pero sí el caso límite de dos pasadas a la vez, que con «Sugerir otra» pasa de
raro a probable (la pasada automática tras una lectura y un clic a la vez).

## Project Structure

```text
specs/084-faq-sugeridas/
├── spec.md
├── plan.md
├── tasks.md
├── contracts/console-api.md
└── checklists/requirements.md

apps/api/src/nexus_api/
├── services/builder/client_profile.py      # tope, deduplicación, listas, only="faq"
└── api/console/client_builder.py           # cuerpo opcional {"only": "faq"}
apps/api/tests/
├── unit/test_084_faq_suggestions.py        # normalizar, prompt, vallas
├── integration/builder/test_084_faq_suggestions.py   # pasada, «Sugerir otra», medida, 402
├── integration/builder/test_client_builder_and_copilot.py  # sin `suggested` en lo propuesto
└── isolation/test_084_faq_suggestions_scope.py
apps/console/src/
├── lib/backend/agent-life.ts
├── app/(console)/clients/[ref]/business/client-builder-actions.ts
├── components/business/sections/faqs-section.tsx
├── components/business/sections/__tests__/faqs-section.test.tsx
└── i18n/lanes/amendment.ts
docs/ficha-del-negocio.md, docs/console.md
```

## Complexity Tracking

| Añadido | Por qué | Alternativa descartada |
|---|---|---|
| `pg_advisory_xact_lock` por cliente al escribir propuestas | Dos pasadas a la vez no deben dejar la misma pregunta (2.5) | Índice único por pregunta normalizada: pediría migración y columna nueva |
