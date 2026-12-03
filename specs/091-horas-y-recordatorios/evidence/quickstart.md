# Quickstart de la 091, ejecutado (T072)

Fecha: 2026-12-03, en el worktree `091-horas-y-recordatorios`, sin commit.

- Base propia `nexus_test_091_main` (en el contenedor de Postgres, puerto 5433) y Redis `/5`.
- No se corrió `uv sync`: el entorno ya estaba al día y el lockfile no se toca.
- Las rutas de worker y mcp se corren con `uv run --directory apps/api pytest <ruta absoluta>`, como en el resto del repo.

| Paso del quickstart | Resultado |
|---|---|
| 1. Formato: `test_091_clock.py` | 293 en verde |
| 1. Formato: `test_091_time_format.py` | 15 en verde |
| 1. Formato: `@nexus/ui` (clock) | 151 en verde |
| 1. Formato: consola, `basics-time-format` | 13 en verde |
| 2. Agente: worker `test_091_now_note.py` | 57 en verde |
| 2. Agente: mcp `test_091_no_utc_instants.py` y `test_091_tool_times.py` | 27 en verde |
| 2. Agente: aislamiento `test_091_clock_per_tenant`, `test_5`, `test_48` | 29 en verde |
| 3. Recordatorios: `test_091_notice_plan`, `test_worker_crons`, `test_worker_outbox`, `test_091_notices` | 96 en verde |
| 4. Ajustes: `test_api_services.py` | 38 en verde |
| 4. Ajustes: consola, `reservas/settings` | 50 en verde |
| 4. Ajustes: `./scripts/verify.sh mobile` | «Todo verde» (78 suites, 1052 pruebas) |
| 5. Pantallas: `test_091_screen_days.py` | 12 en verde |
| 5. Pantallas: consola, `091` con `TZ=Europe/Madrid` y con `TZ=UTC` | 42 y 42 en verde |
| 6. Una sola zona: `test_091_zone_single_writer` y `test_091_zone_change` | 16 en verde |
| 7. `./scripts/verify.sh lint` | «Todo verde» (ruff y `mypy --strict` en api, worker, mcp y el resto) |
| 7. `./scripts/verify.sh js` | Ver abajo |
| 7. `./scripts/verify.sh py` | No se corrió entero (ver abajo) |

**`verify.sh js`:**
- `@nexus/ui`: 32 archivos en verde. Consola: 314 archivos y 3019 pruebas en verde. `companion-ui` y `desktop`: en verde. Los `next build` compilan.
- **El panel dio dos archivos en rojo** (`qa/__tests__/resume.test.tsx` y `playground-agent-and-mode.test.tsx`): `Failed to resolve import "@nexus/ucm-preview-whatsapp"`.
  - Causa: es un paquete interno del panel que en un worktree nuevo no está construido cuando corren las pruebas. `verify.sh` lo construye después, en el `prebuild`.
  - No es de la 091: la 091 no toca `qa/`.
  - Repetido con el paquete ya construido: 119 archivos y 986 pruebas en verde.

**`verify.sh py` entero no se corrió.** Es la regla de Luis desde el 2026-11-03: las suites completas corren de camino a `main`, en la tubería. Se corrió lo tocado:
- este quickstart;
- las pruebas de cada unidad y las suites que ya existían en los archivos tocados;
- sobre el árbol final: `tests/isolation` entero (4528 en verde y 1 saltada, con `test_43` y `test_21` sin cambios en su inventario), el worker entero (1374) y `apps/mcp/tests` (427).

**Fuera del alcance de este quickstart** (piden staging o producción): T033 paso 3, T066 en navegador, T068, T069, T071 y T078.
