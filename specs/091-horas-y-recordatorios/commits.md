# Guion de commits: spec 091, horas del negocio y avisos configurables (T074)

Lo ejecuta Luis en el worktree `091-horas-y-recordatorios` (rama `091-horas-y-recordatorios`). Pega cada bloque en la terminal, de uno en uno.

- Son ocho commits, uno por unidad.
- Ningún archivo está repartido entre dos unidades, así que cada `git add` se lleva el archivo entero, sin parches.
- En cada bloque, `git add` y `git commit` van unidos con `&&`: si una ruta falla, ese commit no se hace.
- **No entran:**
  - `HANDOFF.md`, que es el relevo de la sesión;
  - `apps/mcp/uv.lock`, que cambió un `uv sync` y no es de la 091.

**Los ocho suben juntos.** Lo probado es el conjunto, no cada commit por separado. La API cambia los contratos que leen el worker, las herramientas, la consola, el panel y la app:

- `clock` en las respuestas;
- `notices` en los ajustes;
- los `*_said` de las herramientas;
- `for_starts_at` en `BookingBrief`.

**Migración:** `0249_horas_y_avisos` cuelga de `0247` (la cabeza de `develop` el 2026-12-03). La spec 088 (worktree `focused-mclaren-677d7e`) trae una `0248` que también cuelga de `0247`. La que se fusione segunda tiene que apuntar su `down_revision` a la otra, o Alembic tendrá dos cabezas.

## Comprobado al prepararlo (2026-12-03)

- **Lint:** `./scripts/verify.sh lint`, «Todo verde»: ruff y `mypy --strict` en api (659 archivos), worker (156), mcp (75) y el resto.
- **JS:** `./scripts/verify.sh js`.
  - `@nexus/ui`: 535 pruebas. Consola: 3019 pruebas, más `tsc` y eslint. `companion-ui` y `desktop` en verde. Los `next build` compilan.
  - Panel: 986 pruebas. Los dos rojos de la primera pasada eran de un paquete interno del panel sin construir en un worktree nuevo, no de la 091: [evidence/quickstart.md](evidence/quickstart.md).
- **Móvil:** `./scripts/verify.sh mobile`, «Todo verde»: 78 suites, 1052 pruebas, generados y contrato OpenAPI.
- **Python, lo tocado** (`verify.sh py` entero no se corrió; regla del 2026-11-03):
  - las pruebas nuevas de la 091 y las suites que ya existían en los archivos tocados;
  - el quickstart entero ([evidence/quickstart.md](evidence/quickstart.md));
  - sobre el árbol final, en base propia:
    - `tests/isolation` entero: 4528 en verde y 1 saltada; `test_43` y `test_21` con su inventario sin tocar;
    - el worker entero (con `lupa`): 1374 en verde;
    - `apps/mcp/tests`: 427 en verde.
- **Puertas:**
  - garantía 5 en `test_091_clock_per_tenant.py`;
  - garantía 6 con el caso de `reservas.notice.skipped` en `test_6_logs_carry_tenant_id.py`;
  - el medidor, en [evidence/medidor.md](evidence/medidor.md).
- **Seguridad:** revisión acotada de `set_business_zone`, `audit.py`, `admin/tenants.py`, `update_client` y el log de avisos saltados. **Sin hallazgos.**
- **Sin probar todavía:**
  - la consola y la app en un navegador o simulador (360 px y anillo de foco);
  - los casos de evaluación (T033, paso 3).

  Las dos cosas van en staging (T068).

## Para la descripción del PR (T073)

- **Medidor** ([evidence/medidor.md](evidence/medidor.md)):
  - decir las horas en 12 h añade unos 65 tokens por turno a la nota de la hora;
  - en `find_slots`, unos 7 tokens por hueco devuelto.
  - Son cifras aproximadas: el repo no tiene el tokenizador del modelo. Los caracteres sí están medidos: nota de 382 a 599, y `find_slots` con 8 huecos de 327 a 520.
- **El segundo aviso** crea su mensaje saliente igual que el primero, así que se cuenta en Consumo del cliente, en mensajes salientes.
- **`/cso`:** se hizo la revisión acotada de arriba en lugar del `/cso` completo, porque la 091 no toca autenticación, secretos, entrada externa ni dependencias.

## Guion

```bash
cd /Users/lmatos/Workspace/nexus/.claude/worktrees/091-horas-y-recordatorios
```

**1. La spec y la enmienda de la 043**

```bash
git add specs/091-horas-y-recordatorios specs/043-reservas && git commit -m "docs(specs): add spec 091 for business hours and configurable notices, amend 043"
```

**2. API: reloj del negocio, avisos, una sola zona y migración 0249**

```bash
git add apps/api docs/reservas.md docs/ficha-del-negocio.md && git commit -m "feat(api): say hours in the business clock, add two configurable notices and a single zone writer"
```

**3. Worker: hora del turno, bloque de horario y paso «late» de los avisos**

```bash
git add apps/worker docs/agentes.md && git commit -m "feat(worker): give the agent the business clock and send notices on their own schedule"
```

**4. Herramientas MCP: horas dichas en el reloj del negocio**

```bash
git add apps/mcp/src apps/mcp/tests && git commit -m "feat(mcp): return business-clock times alongside the data in the reservas and booking tools"
```

**5. `@nexus/ui`: reloj compartido, campo de hora y anillo de foco**

```bash
git add packages/ui && git commit -m "feat(ui): add the shared business clock, the time field and the focus ring on every input"
```

**6. Consola: horas y días del negocio, ajustes de avisos y formato en la ficha**

```bash
git add apps/console docs/consola-lite.md && git commit -m "feat(console): show business-zone hours in its clock and let partners set both notices"
```

**7. Panel: fechas en la zona del negocio**

```bash
git add apps/admin && git commit -m "feat(admin): show conversation and ticket dates in the business zone"
```

**8. App móvil: reloj del negocio y avisos en Reservas**

```bash
git add apps/mobile docs/app-movil.md && git commit -m "feat(mobile): show business-zone times in its clock and let reservas set both notices"
```

Al terminar, `git status --short` solo debe mostrar `HANDOFF.md` y `apps/mcp/uv.lock`.
