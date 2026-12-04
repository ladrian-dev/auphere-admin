# Plan de implementación: Conector Amigable Cobro v2

**Rama**: `089-conector-amigable-v2` · **Fecha**: 2026-12-02 · **Spec**: [spec.md](spec.md) · **Investigación**: [research.md](research.md)

## Summary

El agente deja de sumar. Entran cuatro herramientas sobre tres recursos de Amigable que el conector no usaba:
- `portfolio_summary` y `client_balance` sobre el resumen;
- `collection_kpis` sobre los indicadores por periodo;
- `register_global_payment` sobre el abono global, de escritura.

Además:
- el listado se recorre una sola vez, sin repetidas, con las vencidas, y dice cuándo no cuadra con el resumen;
- el dominio por defecto pasa a ser el actual, y reconectar ya no lo borra;
- el abono se registra una vez aunque la llamada se repita: el turno, la propia herramienta y sin reintento HTTP.

Llega a Mouna como una versión nueva de su configuración, aceptada en el Playground, y a la semilla de cobranza.

## Technical Context

- **Language/Version**: Python 3.11 en MCP, API y worker.
- **Primary Dependencies**: httpx, Pydantic 2, SQLAlchemy 2 async y Alembic. Sin dependencias nuevas.
- **Storage**: PostgreSQL.
  - Sin tablas nuevas.
  - Filas de `tool_catalog` (migración 0247).
  - Filas de `turn_effects` (tabla de la 047, con RLS).
- **Testing**:
  - pytest con un cliente falso y respuestas sintéticas de Amigable. Nada de datos de Mouna: las docs públicas los llevan.
  - Isolation (garantías 2 y 8).
  - Integración para la reconexión y para `turn_effects`.
  - Una pasada real fuera de la suite (T060).
- **Target Platform**: el worker que ejecuta los turnos y la API que conecta los conectores.
- **Constraints**:
  - Toda salida por debajo de 6.000 caracteres (D7).
  - Salidas aditivas en las herramientas que ya existen, porque cambian en el despliegue para todo agente que las tenga.
  - El abono global no se reintenta nunca solo.
- **Scale/Scope**: Mouna tiene unas 270 cuentas y 41 deudores. El recorrido tiene un tope de 40 páginas (1.200 cuentas).

## Constitution Check

| # | Principio | ¿Cumple? | Prueba / justificación |
|---|---|---|---|
| I | Aislamiento | ☑ | Garantía 2: barrido en `tests/isolation/test_089_billing_tools_sweep.py` (D11). Garantía 8: `test_51` con 4 entradas razonadas y el techo de 32 a 36 (D10). Garantía 1, rozada: ningún esquema acepta negocio ni dominio (1.5), en el mismo barrido. |
| II | Superficie | ☑ | `0`. La misma API, la misma conexión y las mismas credenciales del cliente. El campo de dominio con lista de permitidos queda fuera (spec propia, con `/cso`). |
| III | Lo leído es dato | ☑ | Lo que devuelve Amigable entra como resultado de herramienta, recortado a campos conocidos de un modelo Pydantic. Los nombres de deudores no se interpretan. |
| IV | Acción consecuente | ☑ | Como en la 061: el permiso del conector por agente (047: `read`, `ask_before_write` o `read_write`) decide si una escritura pasa por la aprobación durable del dueño; T063 comprueba cuál tiene Mouna. Además, el abono pide confirmación del administrador en la conversación, como las 7 escrituras `billing.*` que ya existen (abajo). Se registra como mucho una vez por turno y nunca a un cliente ambiguo. El admin de solo lectura no la recibe. La fila de `turn_effects` es del turno, que es de la conversación del administrador que lo pidió. |
| V | Estados honestos | ☑ | El estado `parcial`, en tres sitios: `complete=false` en el listado, `accounts_complete=false` en el detalle por teléfono, y «N de M» en el ranking. Si el resumen falla, se dice y no se suma. Un timeout del abono se dice como «puede que se haya registrado». |
| VI | Por API | ☑ | La API REST de Amigable. Nada de navegador. |
| VII | Test primero | ☑ | Fase 2 en rojo antes de la Fase 3; cada criterio con su test. Nada de `skip`. |
| VIII | Licencias | ☑ | Sin dependencias nuevas. |
| IX | KB | ☑ | `[[research/2026-12-02-conector-amigable-v2]]` enlaza a esta carpeta, y la spec la cita. T062 la pone al día con lo que diga T060. |

### Las tres puertas que `/speckit-tasks` comprueba

| Puerta | Respuesta | Tarea que la cubre |
|---|---|---|
| **Aislamiento** | Garantía 2 (lista blanca y solo lectura); garantía 8 (argumentos que buscan a un deudor); garantía 1 rozada (el negocio sale de la conexión) | T010 y T011 en `tests/isolation/`; T012, el filtro de solo lectura del worker |
| **Licencias** | Ninguna dependencia nueva | — |
| **Medidor** | Nada nuevo. Ni llamadas al modelo nuevas ni herramientas de pago; Amigable no se cobra. El consumo por turno baja (1 llamada en lugar de 9). | — (CE-003 en T066) |

## Project Structure

```text
specs/089-conector-amigable-v2/
├── plan.md · research.md · data-model.md · quickstart.md
├── contracts/tools.md
└── tasks.md

apps/mcp/src/nexus_mcp/servers/amigable_cobro/
├── client.py      # DEFAULT_BASE_URL nuevo; get_resumen, get_kpis, abono_global (sin reintento)
├── schemas.py     # entradas y salidas nuevas; campos aditivos en las que cambian
└── tools.py       # _walk_accounts, is_pending, 4 herramientas, list_overdue estable, AMIGABLE_COBRO_TOOLS
apps/mcp/tests/
├── test_amigable_cobro_tools_unit.py   # _READS/_WRITES, efectos, recorridos que ya existen
└── test_amigable_cobro_v2_unit.py      # nuevo: resumen, kpis, cliente, listado, abono
apps/worker/src/nexus_worker/runtime/turn_effects.py   # _EFFECT_BY_PREFIX + claim por clave propia
apps/worker/tests/unit/test_readonly_tool_filter.py    # la lista de cobranza con las 4
apps/api/
├── alembic/versions/0247_amigable_cobro_v2.py (+ alembic/data/0247_amigable_cobro_v2.json)
├── src/nexus_api/services/connectors/service.py          # bootstrap_api_key conserva endpoint_meta no declarado
├── src/nexus_api/services/connectors/seeds/amigable_cobro.yaml
├── src/nexus_api/services/templating/seeds/cobranza_v1.yaml
├── src/nexus_api/api/console/capability_names.py
├── tests/isolation/test_51_new_tools_take_no_end_customer.py
├── tests/isolation/test_089_billing_tools_sweep.py       # nuevo
├── tests/integration/connectors/test_reconnect_keeps_endpoint_meta.py   # nuevo
└── tests/integration/test_089_global_payment_once.py     # nuevo
docs/   # el documento del subsistema de conectores, si describe el dominio o la reconexión (T050)
```

**Structure Decision**: todo vive en el paquete del conector que ya existe. Lo único fuera es:
- la reconexión, que es de todos los conectores por clave;
- `turn_effects`, que es del runtime;
- las semillas, el catálogo y las pruebas.

## Diseño por capas

- **Cliente** (`client.py`):
  - `get_resumen(client_name|client_phone|search)` devuelve `(summary, ranking)`;
  - `get_kpis(period)`;
  - `abono_global(...)` con `max_retries=0`.

  Los tres mandan `business_uuid` de la conexión. Los errores son los de hoy (`AuthError`, `NotFound`, `RateLimited`, `ValidationError`, `Unavailable`).
- **Recorrido** (`tools.py`):
  - `_walk_accounts` sustituye a los tres bucles;
  - `is_pending` es la definición única;
  - `_completeness(walk, expected)` compara con el resumen y devuelve `True`, `False` o `None` si el resumen falló.
- **Herramientas nuevas**: las cuatro de [contracts/tools.md](contracts/tools.md). Las lecturas heredan de `_AmigableTool` y la escritura de `_AmigableWriteTool`.
- **Abono una vez** (D5):
  - la herramienta pide una clave a un `once` inyectable;
  - en producción, `turn_effects.claim_key(...)`, función nueva del worker que reutiliza `_claim`, `_store` y `_release`;
  - en las pruebas, un almacén en memoria;
  - fuera de un turno, corre sin clave.
- **Reconexión**: `bootstrap_api_key` fusiona `endpoint_meta`. Sobre lo anterior se escribe lo declarado en el formulario.
- **Catálogo**:
  - la instantánea 0247 se genera desde el registro con un guion de una vez, sin dejar el guion en el repo;
  - la migración hace upsert de las 4 nuevas y pone al día las 5 que cambian;
  - `capability_names` lleva los nombres de las 4 y `register_global_payment` en `TOOL_ACTIONS` como `collect`.

## Orden y puertas operativas

1. **Código, pruebas y migración** (Fases 1–8 de `tasks.md`), y `verify.sh lint` más las suites tocadas.
2. **`/cso`**: la reconexión toca el flujo de credenciales y hay una escritura nueva.
3. **Fusión en `develop`** y staging. Staging no tiene clientes reales de Amigable.
4. **T060, la API real.** Bloquea el PR a `main` y el despliegue a Mouna. Necesita:
   - credenciales del negocio de muestra o el OK de Luis para leer Mouna;
   - y, para el abono, solo el negocio de muestra.
5. **PR a `main`.** En el despliegue cambian las 5 herramientas que ya existen para todo agente que las tenga. Las 4 nuevas no llegan a nadie hasta que una versión las añade.
6. **Mouna** (T063–T066): versión nueva en el panel, Playground, publicar, y una semana de trazas.
7. **La herramienta de abono no entra en la versión de Mouna** sin la pasada de T060 en el negocio de muestra.

## Complexity Tracking

| Qué | Por qué | Alternativa más simple, descartada porque |
|---|---|---|
| Confirmación del abono en la conversación, no un objeto de aprobación (§IV) | El administrador que pide el abono es quien decide. Está en la conversación y ya es personal del negocio (`admin_only`). Es el mismo camino de las 7 escrituras `billing.*`. «Preguntar antes de escribir» (`tool_approvals`) consulta al dueño por su canal de avisos: aquí sería preguntarle a la misma persona por otro chat. | El objeto durable de §IV lo cubren `turn_effects` (una vez, con el turno y la conversación) y la traza del turno. «Preguntar antes de escribir» ya existe por integración (047, 35.5), por si Luis lo quiere en Mouna. |
| `test_51`: el techo sube de 32 a 36 | Las dos herramientas nuevas buscan a un deudor del negocio por teléfono o documento, como `find_client` (D10). | Llamar `query` al argumento lo sacaría del barrido sin dejar de buscar a una persona. |
| Una clave propia en `turn_effects`, además de `tool_once` | `tool_once` numera las llamadas: dos iguales en el mismo turno pagarían dos veces. | Cambiar `tool_once` para todas las herramientas tocaría las reservas. |
