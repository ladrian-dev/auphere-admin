# Modelo de datos: alertas en Datadog

No hay tablas ni migraciones. Las entidades son configuración de Datadog, definida en `infra/terraform/50-datadog`. El catálogo de monitores es `alerts/monitors.json`, y este documento lo resume: si no coinciden, manda el JSON.

## 1. Monitor (entrada del catálogo)

| Campo | Qué es |
|---|---|
| `name` | Nombre visible. Terraform le añade `[P<n>]` delante y `· <entorno>` detrás |
| `type` | `log alert`, `query alert` o `error-tracking alert`. Los compuestos van aparte |
| `query` | La consulta, con `${logs_env}`, `${metrics_env}`, `${aws_env}`, `${index}`, `${lat_agg}` y `${critical}` (research R1 y R2) |
| `critical` | El umbral. `critical_by_env` lo cambia en un entorno |
| `priority` | 1, 2 o 3. 4 para los componentes de un compuesto. En staging, como mucho 2 |
| `envs` | `staging`, `prod` u `org` (una sola vez, para lo que es de toda la org) |
| `service` | Etiqueta `servicio:` |
| `signal` | `cron`, para el silencio largo de staging |
| `aws`, `app_metrics`, `error_tracking`, `component` | Marcas: retraso de evaluación de 900 s; solo hay datos con las métricas de la app; solo con Error Tracking activo; no notifica |
| `message` | Qué pasa, primer paso y dónde mirar (criterio 1.5). Sin datos del cliente final |
| `replaces` | Las alarmas de CloudWatch a las que sustituye (§5) |

**Compuesto**: `name`, `priority`, `service`, `envs`, `components` (claves del catálogo), `formula` (con `${componente}`) y `message`.

## 2. Los monitores

| Monitor | P | Señal | Umbral | Entornos |
|---|---|---|---|---|
| Agentes en silencio (compuesto) | 1 | logs: `inbound.outcome` `turn` y `pipeline.run.done` `replied` | ≥ 10 y < 1 en 30 min | ambos |
| Proveedor LLM caído | 1 | logs: `llm.call_complete` `exhausted` o `failed`, por `@provider` | ≥ 3 en 10 min | ambos |
| Webhook de Meta con errores | 1 | `nexus.http.requests` `webhook_meta` `5xx` | ≥ 3 en 10 min | ambos |
| API caída (compuesto) | 1 | ALB: 5xx / peticiones, volumen, destinos sin salud | > 5 % con ≥ 20, o ≥ 1 sin salud | ambos |
| Cola de entrada atascada | 1 | `queue_oldest_pending_seconds` por `stream` (métricas de la app) | > 120 s en 10 min | ambos (staging, solo en su semana) |
| Servicio sin logs: api / scheduler | 1 | logs del servicio | < 1 en 10 min | ambos |
| Servicio sin logs: worker sin latido | 1 | logs: `platform_alert` `worker_dead` | > 0 en 10 min | ambos |
| Fuga de aislamiento | 1 | logs: `tool.whitelist_violation`, `isolation.unscoped_query`, `isolation_watcher.audit_emitted`, `isolation_events.queue_full` | > 0 en 5 min | ambos |
| Cobro roto | 2 | logs: los cuatro eventos de cobro y saldo; `nexus.http.requests` `webhook_billing` `5xx` | > 0 en 15 min | ambos |
| Meta rechaza envíos | 2 | logs: `outbound.outcome` sin `sent`, por `@error.code` | ≥ 20 en 10 min | ambos |
| Mensajes muertos nuevos | 2 | logs: `consumer.dead_lettered` | > 0 en 15 min | ambos |
| Cron crítico sin correr (×5) | 2 | logs: `cron.run_complete` por `@cron` | < 1 en dos periodos | ambos; la retención, solo prod |
| Errores en la consola | 2 | `nexus.http.requests` `console` `5xx` | > 10 en 15 min | ambos |
| Cliente sin saldo | 2 | logs: `inbound.outcome` `gated` `wallet_empty`, por `@tenant_id` | ≥ 5 en 1 h | ambos |
| Respuesta más lenta | 2 | `turn_latency_ms` (`${lat_agg}`) / la semana anterior | > 2 en 30 min | prod |
| Datos al límite (×3) | 2 | Aurora ACU, conexiones; Valkey memoria | > 90 %; > 400 (staging) / 1600 (prod); > 75 % | ambos |
| Error nuevo | 2 | Error Tracking, problemas nuevos y regresiones | > 0 | ambos, con Error Tracking activo |
| Servicio por debajo de lo pedido | 2 | ECS: en marcha − pedidas, por servicio | < 0 durante 10 min | ambos |
| Acceso a la base rechazado | 2 | logs: `"password authentication failed"` | > 0 en 5 min | ambos |
| Líder del scheduler caído | 2 | logs: `leader.term_failed` | > 5 en 5 min | ambos |
| Aviso de plataforma | 2 | logs: `platform_alert`, por `@kind`, sin los tipos que ya tienen monitor | > 0 en 30 min | ambos |
| Aviso de plataforma: conciliación de Meta | 2 | logs: `ops.meta_reconciliation` | > 0 en 1 h | ambos |
| Cuota de logs al 80 % | 2 | uso estimado, logs indexados del índice | > 40.000 (staging) / 120.000 (prod) en 24 h | ambos |
| Caché de prompts baja (compuesto) | 3 | `llm_tokens_total` `cache_read` / `input`, y `llm_call_ms` ≥ 20 | < 0,3 en 1 h | ambos (staging, solo en su semana) |
| Gasto de Datadog: series propias | 3 | uso estimado, series propias | > 300 | org |

**Comprobado en el catálogo de métricas de la org (2026-12-10)**:
- existen `aws.applicationelb.httpcode_target_5xx`, `request_count` y `un_healthy_host_count`, `aws.rds.acuutilization` y `database_connections`, `aws.elasticache.database_memory_usage_percentage`, y `aws.ecs.service.running` y `desired`;
- `datadog.estimated_usage.logs.ingested_events` lleva `datadog_index:nexus-staging` y `datadog_is_excluded:false`;
- `nexus.*` aparecen con los logs de la app (099 T014).

**Sin comprobar** (T027):
- las métricas de la app: `turn_latency_ms` (si llega como distribución o como `.count` y `.sum`), `llm_call_ms.count`, `llm_tokens_total` con `type`, `queue_oldest_pending_seconds` y `outbound_pending_messages`;
- `datadog.estimated_usage.metrics.custom`, que aún no existe en la org.

Un nombre equivocado deja un monitor de `app_metrics` en «No Data», y quickstart §2 lo daría por silencio esperado.

El plan de Terraform valida la sintaxis de cada monitor contra Datadog. Pasó el 2026-12-10, con 46 recursos.

## 3. Silencios de staging

| Silencio | Monitores | Ventana (Europe/Madrid) |
|---|---|---|
| `staging_parked` | `env:staging` | 03:00–09:30, cada día |
| `staging_parked_crons` | `env:staging` y `senal:cron` | 03:00–11:30, cada día |

## 4. Objetivos y series

| Objetivo | Bueno / total | Meta | Entornos |
|---|---|---|---|
| El agente contesta | `nexus.turns.good` / (`good` + `nexus.turns.bad`) | 99 % · 30 días | `monitor_environments` |
| Contesta a tiempo | intervalos de 300 s con `turn_latency_ms` (`p95` o `avg`) < 30.000 | 95 % · 30 días | prod |
| Los webhooks y la API responden | `nexus.http.requests` de `webhook_meta`, `webhook_billing` y `console` sin `5xx` / todas | 99,9 % · 30 días | `monitor_environments` |

**Series nuevas**:
- `nexus.turns.good` y `nexus.turns.bad`: 2 entornos × 1 = 4.
- Con `turn_latency_percentiles`: unas 20 más (research R9).

Sobre las ~281 de la 099 con prod, sin percentiles quedan unas 285. Ningún objetivo ni panel de métrica agrupa por negocio (criterio 5.3; prueba de aislamiento).

## 5. Qué sustituye a cada alarma de CloudWatch

La prueba `test_101_cloudwatch_replacements.py` genera la lista desde `30-observability`.

| Alarma (sin el prefijo de entorno) | Sustituto |
|---|---|
| `api-5xx`, `api-unhealthy-hosts` | API caída |
| `runner-queue-stalled`, `platform-alert-queue-backlog` | Cola de entrada atascada |
| `aurora-acu-ceiling`, `aurora-connections`, `valkey-memory` | Datos al límite |
| `platform-alert-worker-dead` | Servicio sin logs: worker sin latido |
| `platform-alert-dlq-entries` | Mensajes muertos nuevos |
| `platform-alert-meta-failure-burst` | Meta rechaza envíos |
| `platform-alert-cache-ratio-low` | Caché de prompts baja |
| `platform-alert-turn-error-burst`, `platform-alert-simulated-model-failure-burst` | Aviso de plataforma |
| `meta-reconciliation` | Aviso de plataforma: conciliación de Meta |
| `db-auth-failures` (prod, creada a mano) | Acceso a la base rechazado |
| `scheduler-leader-failed` (prod, creada a mano) | Líder del scheduler caído |
| regla `task_failed_to_start` | Servicio por debajo de lo pedido y Servicio sin logs |

## 6. Tableros

Uno por tablero y por entorno (`alerts/dashboards/*.json.tftpl`):

- **Pulso**:
  - turnos con respuesta en 24 h;
  - tiempo del turno;
  - 5xx y fallos de modelo de la última hora;
  - monitores en alerta;
  - turnos buenos y malos;
  - una nota: los despliegues aún no llegan como eventos, llegan con la spec B (criterio 5.4).
- **Clientes finales y agentes**:
  - entrantes, salientes, llamadas al modelo y herramientas por resultado;
  - negocios sin saldo, desde logs;
  - rechazos de Meta por código;
  - tiempo del turno por canal;
  - lectura de la caché.
- **Plataforma**:
  - tareas en marcha frente a pedidas;
  - antigüedad de la cola y salientes pendientes;
  - peticiones por superficie y clase;
  - tareas periódicas con fallo;
  - Aurora y Valkey;
  - logs indexados.
