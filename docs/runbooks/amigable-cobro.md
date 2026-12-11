# Amigable Cobro: cómo ver en los logs si el conector de un cliente falla

Spec 089, enmienda del 2026-12-03 (requisito 7). Cada llamada de un agente a una herramienta `billing.*` deja **una sola línea** `amigable_cobro.call`, salga bien, mal o se corte a medias. Antes de la enmienda solo dejaban rastro las que fallaban con excepción (`tool.run_failed`), y el motivo de red iba dentro del traceback.

**Excepción:** en el Playground de QA (`dry_run`), las herramientas que escriben (`create_account`, `register_payment`, `register_global_payment`…) se paran antes de llegar a Amigable y no dejan esta línea. Las de lectura sí, porque se ejecutan de verdad.

Así se vio el corte del 2026-12-03: desde las IP de AWS no se completaba la conexión con Amigable y nadie lo supo hasta buscarlo a mano. Lo cuenta la nota de KB `research/2026-12-03-t060-amigable-mouna`.

## Dónde está

- **Turnos de los agentes:** `/nexus/prod/runner` (staging: `/nexus/staging/runner`). Logs JSON de structlog: Logs Insights filtra por cualquier campo, y los anidados se leen con punto (`requests.listing`).
- **El cron de recordatorios no pasa por las herramientas.** Sus fallos salen en `/nexus/prod/scheduler` como `cobranza_reminder_cron.tenant_failed`, con el `tenant_id` y la clase del error.

## La línea, campo a campo

| Campo | Qué es |
|---|---|
| `tool` | La herramienta: `billing.list_overdue`, `billing.client_balance`… |
| `tenant_id` | El cliente. |
| `outcome` | El resultado (tabla de abajo). |
| `level` | `info` si `outcome` es `ok`; `warning` en el resto. |
| `duration_ms` | Lo que tardó la llamada entera, reintentos incluidos. |
| `host` | El host de Amigable al que fue, sin credenciales. `null` si no llegó a hacer ninguna petición. |
| `requests` | Peticiones por recurso: `listing`, `resumen`, `kpis`, `account`, `account_write`, `create`, `abono_global`. Cada una cuenta una vez, aunque el cliente HTTP la reintente. |
| `error.kind` | Si la herramienta falló: la clase del error (`HTTPConnectorUnavailable`, `AmigableCobroAuthError`, `ToolError`…). Nunca el texto. Hasta la spec 096 era el campo `error`. |
| `network_error` | Si una petición no obtuvo respuesta: `ConnectTimeout` (no conecta), `ConnectError` (conexión rechazada, DNS), `ReadTimeout` (conecta pero no contesta)… |
| `http_status` | Si Amigable contestó con error: el estado (401, 404, 422, 503…). |
| `walk_pages`, `walk_last_page`, `walk_reached_end`, `walk_repeats`, `walk_unique` | El recorrido del listado: las páginas leídas, la última que dice Amigable, si llegó al final, cuántas cuentas vinieron repetidas y cuántas distintas. |
| `accounts_found`, `accounts_expected`, `accounts_complete` | Las cuentas pendientes encontradas en el listado frente a las del resumen, y si cuadran. |
| `summary_unavailable` | El resumen no contestó, y por eso no se pudo comprobar el listado. |
| `resolved_by`, `ranking_rows`, `debtors_count`, `match_count` | Cómo se buscó a un cliente: en el ranking completo (`ranking`), con el filtro de Amigable (`filter`) o por nombre (`name`). Si `ranking_rows < debtors_count`, el ranking venía recortado. |
| `duplicates`, `replayed`, `period` | Posibles duplicados al crear una cuenta, si un abono se repitió dentro del turno, y el periodo de los indicadores. |

**La línea no lleva nunca** nombres, teléfonos, documentos, importes ni el texto de los errores de Amigable. Hay una prueba que lo comprueba: `apps/mcp/tests/test_amigable_cobro_trace_unit.py`.

### Resultados (`outcome`)

| `outcome` | Qué significa | Qué hacer |
|---|---|---|
| `ok` | Bien. | — |
| `error` | La herramienta falló. Mira `network_error` o `http_status`. | Si es `network_error`, Amigable no es alcanzable desde AWS. Si es 401 o 403, las credenciales o el host de la conexión. |
| `cancelled` | El turno se cortó con la llamada a medias (plazo del turno, parada del worker). `requests` dice a qué recurso esperaba. | Si se repite con `duration_ms` alto, Amigable se cuelga sin contestar: igual que `network_error`. |
| `incomplete` | El listado no cuadra con el resumen, o no llegó al final. | El agente ya avisa. Si se repite con un cliente, ver `walk_repeats` y `accounts_*`. |
| `unverified` | El listado no se pudo comparar porque el resumen no contestó. | Igual que `error` en `/resumen`. |
| `balance_unknown` | El resumen no trae a un deudor que el listado sí tiene con cuentas pendientes. La herramienta no da cifra (requisito 2.5). | Avisar a Amigable: su resumen y su listado no coinciden. |
| `no_match` / `ambiguous` | Ningún cliente, o varios, coinciden con lo buscado. | Normal si es poco frecuente. |
| `uncertain` | Un abono sin respuesta de Amigable: puede haberse aplicado. | Comprobarlo en Amigable antes de repetirlo. |
| `rejected` | Amigable rechazó el abono y no se registró nada. | — |

## Consultas de Logs Insights

Sustituye `<tenant>` por el `tenant_id` del cliente. Para un rango, filtra `@timestamp` con milisegundos epoch, no con una fecha entre comillas.

**¿Amigable responde a este cliente? Hora a hora:**

```
filter event = "amigable_cobro.call" and tenant_id = "<tenant>"
| stats count() as llamadas, sum(outcome = "ok") as bien, sum(ispresent(network_error)) as sin_red, sum(ispresent(http_status)) as http by bin(1h)
```

**Desde cuándo no es alcanzable, por cliente y host:**

```
filter event = "amigable_cobro.call" and ispresent(network_error)
| stats min(@timestamp) as primero, max(@timestamp) as ultimo, count() as n by tenant_id, host, network_error
```

**La última llamada buena de cada cliente:**

```
filter event = "amigable_cobro.call" and outcome = "ok"
| stats max(@timestamp) as ultima_buena by tenant_id
```

**Lo que sale mal, por herramienta:**

```
filter event = "amigable_cobro.call" and level = "warning"
| stats count() as n by tenant_id, tool, outcome, error.kind, network_error, http_status
| sort n desc
```

**Listados incompletos, con sus números:**

```
filter event = "amigable_cobro.call" and outcome = "incomplete"
| fields @timestamp, tenant_id, tool, walk_pages, walk_last_page, walk_repeats, walk_reached_end, accounts_found, accounts_expected
| sort @timestamp desc
```

**Cuánto tardan, por herramienta:**

```
filter event = "amigable_cobro.call"
| stats count() as n, avg(duration_ms) as media, pct(duration_ms, 95) as p95, max(duration_ms) as max by tool
```

**Si el ranking viene recortado** (entonces la búsqueda por teléfono o documento usa el filtro de Amigable):

```
filter event = "amigable_cobro.call" and ispresent(resolved_by)
| stats count() as n, sum(ranking_rows < debtors_count) as recortado by tenant_id, resolved_by
```

## Si Amigable no es alcanzable desde AWS

El 2026-12-03, desde nuestras IP de salida no se completaba el TCP con su servidor, y desde fuera sí. Para comprobarlo sin datos de ningún cliente, hay un diagnóstico de red como tarea suelta del scheduler en la KB privada: `research/2026-12-03-t060-amigable-mouna` (`t060_red_prod.py`).

Nuestras IP de salida son las elásticas de los NAT (`nexus-prod-nat-0` y `nexus-staging-nat-0`), y son las que hay que pedir que Amigable acepte. No se apuntan aquí porque el repo es público:

```bash
AWS_PROFILE=nexus AWS_REGION=eu-south-2 aws ec2 describe-nat-gateways --query 'NatGateways[].[Tags[?Key==`Name`].Value|[0],NatGatewayAddresses[0].PublicIp]' --output text
```
