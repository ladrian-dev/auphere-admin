# Modelo de datos: envío a Datadog

No hay tablas nuevas. Lo que esta spec fija son listas cerradas: qué se envía, con qué etiquetas y cuánto se guarda. Las pruebas leen estas listas.

## 1. Fuentes de logs

| Contenedor | Tarea | Se envía | Etiquetas en Datadog |
|---|---|---|---|
| `api` | `api` | sí | `service:api`, `env:<entorno>`, `source:python` |
| `runner` | `runner` | sí | `service:runner`, `env`, `source:python` |
| `scheduler` | `scheduler` | sí | `service:scheduler`, `env`, `source:python` |
| `egress` | `egress` | sí | `service:egress`, `env`, `source:python` |
| `metering` | `metering` | sí | `service:metering`, `env`, `source:python` |
| `pgbouncer` | `pgbouncer` | sí | `service:pgbouncer`, `env`, `source:pgbouncer` |
| `migrate` | `migrate` | sí | `service:migrate`, `env`, `source:python` |
| `log_router` | todas | no: va a `/nexus/<entorno>/log-router`, 7 días | — |
| `litellm` | `litellm` (staging) | no | — |
| `renderer` | `renderer` (apagado) | no | — |
| `grafana` | `grafana` (staging) | no | — |

- **`version`** no es etiqueta del enrutador: va dentro de cada línea, como desde la 096, y el pipeline la lee como atributo estándar.
- **pgbouncer** no lleva versión de commit: es una imagen de terceros.
- **La prueba del criterio 12.1** lee esta tabla. Es la que está en `apps/api/tests/unit/test_099_log_sources.py`, como constante.

## 2. Índices y archivo

| Índice | Filtro | Retención | Cuota diaria | Exclusiones |
|---|---|---|---|---|
| `nexus-prod` | `env:prod` | 15 días | 150.000 eventos | ninguna al principio |
| `nexus-staging` | `env:staging` | 15 días | 50.000 eventos | ninguna al principio |

- **Cuotas.** Prod escribe unas 17.000 líneas al día tras la 096, en el ritmo del 2026-12-08, y staging menos. La cuota es unas 9 veces el volumen: deja margen para un pico real y corta un bucle de errores antes de que se coma el mes. El techo de ADR-051 (120 US$) aguanta prod a cuota llena durante 30 días.
- **Exclusiones.** Ninguna al principio: la 096 ya quitó el ruido. Si una semana de datos señala una fuente de bajo valor, se añade con su porqué (criterio 3.4).
- **Archivo.** Un bucket, `nexus-datadog-archive-<cuenta>`, en eu-south-2, con prefijo por entorno (`env=<entorno>/`):
  - una regla de ciclo de vida borra a los 365 días;
  - sin acceso público, con cifrado SSE-S3 y versionado apagado;
  - solo pueden escribir el rol de la integración y Terraform.

## 3. Métricas propias

Una serie es una combinación de etiquetas. Una distribución (los histogramas de OTel) cuenta 5 series por combinación (`count`, `sum`, `min`, `max`, `avg`), y 10 si se encienden los percentiles. El tope es de 300 series en la org (criterio 5.3).

### 3.1 Instrumentos de la app (solo prod, y staging durante la verificación)

| Instrumento | Tipo | Etiquetas | Combinaciones | Series |
|---|---|---|---|---|
| `turn_latency_ms` | distribución con percentiles | `channel` | 4 | 40 |
| `llm_call_ms` | distribución | `provider` | 3 | 15 |
| `webhook_ack_ms` | distribución | `provider` | 5 | 25 |
| `outbound_delivery_ms` | distribución | `provider` | 5 | 25 |
| `turn_errors_total` | contador | `stage` | 4 | 4 |
| `llm_tokens_total` | contador | `type`, `model` | 4 × 8 | 32 |
| `meta_send_failures_total` | contador | `code` | ~10 | 10 |
| `partner_rate_limit_rejections_total` y `_degraded_total` | contador | `surface`, `degraded` | ~9 | 9 |
| `companion_*` (9 contadores) | contador | ninguna | 9 | 9 |
| `companion_turn_*` (3) | distribución | ninguna | 3 | 15 |
| `queue_*` y `outbound_*` (4 gauges) | gauge | `stream` en las dos de cola | 6 | 6 |
| **Total** | | | | **~190** |

Cambios en el código respecto a hoy:

- **`turn_latency_ms`** pierde `tenant` (criterio 5.2) y también `intent`. Con la intención serían unas 32 combinaciones × 10, y la métrica pasaría ella sola del tope. La latencia por intención se mira en los logs.
- **`llm_call_ms`** cambia `model` y `role` por `provider` (`provider_of(model)`): con modelo y rol serían unas 150 series. El modelo sigue en `llm_tokens_total`, que es un contador y cuesta una serie por combinación, y en `llm.call_complete`.
- **`turn_errors_total`** pierde `tenant`.

**Atributos de recurso.** Solo `service.name`, `service.version` y `deployment.environment`. La prueba de R4 falla si aparece `service.instance.id`, `host.*` o `container.*`: cada tarea nueva crearía series nuevas.

### 3.2 Métricas desde logs

| Métrica | Consulta | Agrupada por | Entornos | Combinaciones |
|---|---|---|---|---|
| `nexus.http.requests` | `@event:http.request` | `env`, `@http.surface`, `@http.status_class` | los dos | 2 × 6 × 4 = 48 |
| `nexus.cron.failures` | `@event:cron.run_complete @outcome:failed` | `env` | los dos | 2 |
| `nexus.inbound.outcomes` | `env:prod @event:inbound.outcome` | `@provider`, `@outcome` | prod | 4 × 5 = 20 |
| `nexus.outbound.outcomes` | `env:prod @event:outbound.outcome` | `@outcome` | prod | ~8 |
| `nexus.llm.failures` | `env:prod @event:llm.call_complete -@outcome:ok` | `@provider`, `@outcome` | prod | 3 × 3 = 9 |
| `nexus.tool.failures` | `env:prod @event:tool.call_complete -@outcome:ok` | `@outcome` | prod | ~4 |
| **Total** | | | | **~91** |

- **Cron y herramienta concretos.** Se miran en los logs, no en series.
- **Estado.** Va por clase (`2xx`, `3xx`, `4xx`, `5xx`); el código concreto, con la ruta, se mira en los logs.
- **`http.surface` y `http.status_class`** los pone el pipeline a partir de `http.route` y `http.status_code` (criterio 8.1). La superficie sale así:

| Prefijo de `http.route` | `http.surface` |
|---|---|
| `/webhook/meta` | `webhook_meta` |
| `/webhook/billing` | `webhook_billing` |
| `/console` | `console` |
| `/admin` | `admin` |
| `/v1`, `/v2` | `public_api` |
| lo demás | `other` |

### 3.3 El tope, sumado

| | Series |
|---|---|
| Hasta `main`, fuera de la verificación (solo métricas desde logs; las de prod, sin datos) | ~25 |
| Hasta `main`, durante la verificación (staging manda las de la app) | ~215 |
| Con prod | ~190 + ~91 = **~281** |

La prueba de R4 comprueba las etiquetas, pero no puede contar series reales. Eso lo comprueban CE-004, sobre el uso estimado de Datadog, y un monitor de A3, que vigila que no pasen de 300.

## 4. Reglas del escáner (Sensitive Data Scanner)

Un grupo, `nexus-logs`, con el filtro `*` (todo lo que entra), y estas reglas de la biblioteca estándar de Datadog:

- teléfono, en formato internacional y español;
- correo;
- IBAN;
- tarjeta de crédito;
- clave de AWS (de acceso y secreta);
- clave de API de OpenAI y de Anthropic;
- clave de Stripe;
- token de acceso de Meta.

**Acción:** sustituir por `[redacted:<regla>]`. Si alguna regla no está en la biblioteca, la define el plan con su expresión.

**Atributos que el escáner no toca:** los seudónimos de la 096 (`*_hash`, `customer_ref`…), que son HMAC en hexadecimal y no casan con ningún patrón de la lista.
