# Investigación: alertas en Datadog

Decisiones de la fase 0. Fuentes:
- el barrido de señales del 2026-12-10 sobre el código de `develop` más la rama `099-cierre`;
- el esquema del proveedor 4.32.0 (`terraform providers schema`);
- la documentación de Datadog (monitores de Error Tracking, de logs y compuestos, SLOs de métricas y uso estimado).

Lo que no está comprobado lo dice.

## R1. El catálogo, en JSON

- **Decisión**: los monitores viven en `50-datadog/alerts/monitors.json`. Terraform lo lee con `jsondecode(file(...))` y sustituye las etiquetas de cada entorno con `templatestring` (Terraform ≥ 1.9). Las variables son `${logs_env}`, `${metrics_env}`, `${aws_env}` y `${handle}`. Las consultas de Datadog no usan `${`, y sus variables de mensaje (`{{...}}`) no chocan.
- **Por qué**: las pruebas 9.1 a 9.3 leen el mismo archivo que despliega Terraform, sin regex sobre HCL.
- **Alternativa descartada**: los monitores en HCL, un bloque por monitor. Son 35 bloques, y las pruebas se romperían con cada cambio de formato.

## R2. Las etiquetas, por fuente

| Fuente | staging | prod |
|---|---|---|
| Logs y métricas desde logs (`log_router.tf`, `log_metrics.tf`) | `env:staging` | `env:prod` |
| Métricas de la app por OTLP (`deployment.environment`) | `env:staging` | `env:production` |
| Integración de AWS (etiqueta del recurso) | `environment:staging` | `environment:prod` |

El servicio también cambia: en los logs es `service:runner`, y en las métricas de la app `service:nexus-runner`. Un `locals` de `monitors.tf` guarda el mapa. Una prueba comprueba que cada consulta usa la variable de su fuente.

En staging, el simulacro no puede distinguir `env:prod` de `env:production`, porque ahí logs y métricas dicen lo mismo. Por eso lo comprueba la prueba estática.

## R3. Métrica cuando la hay en los dos entornos; si no, logs indexados

- **Decisión**: un monitor lee una métrica si existe en los dos entornos:
  - `nexus.http.requests`, `nexus.cron.failures` y las nuevas `nexus.turns.good` y `nexus.turns.bad`;
  - las de AWS;
  - las de la app por OTLP.

  Si no, es un monitor de logs (`log alert`) con la misma consulta en los dos entornos.
- **Por qué**: así el simulacro de staging prueba lo mismo que correrá en prod. Las cuatro métricas desde logs que solo cuentan prod (entrantes, salientes, modelos y herramientas) se quedan para los tableros de prod. Ampliarlas a staging añadiría unas 41 series y pasaría de 300.
- **El riesgo**: un monitor de logs solo ve lo indexado (documentación de Datadog). Si prod llena su cuota diaria (150.000), esos monitores dejan de ver hasta el día siguiente. Por eso «Cuota de logs» es **P2 en prod** y salta al 80 %.

## R4. A quién suena un P1

- **Decisión**: el mensaje de un P1 de prod termina con `@<usuario>`, que se lee del parámetro de SSM `/nexus/shared/datadog-p1-handle` (`data "aws_ssm_parameter"`). El valor queda en el estado y en el monitor, pero no en git (criterio 1.4).
- **Sin comprobar**: que la app móvil de Datadog avise con sonido de una mención directa. Lo comprueba CE-003 con la notificación de prueba de cada P1. Si no suena, se configura en la app la regla de avisos, sin tocar el código.

## R5. Prioridad y notificación

- `priority` de Datadog: P1 = 1, P2 = 2, P3 = 3. En staging, `max(prioridad, 2)`.
- Solo notifican los P1 de prod. Los P2 y P3 no nombran a nadie y se ven en la lista de monitores y en Pulso.
- Etiquetas de cada monitor: `env:<entorno>`, `prioridad:p<n>`, `servicio:<servicio>` y `spec:101`. Además, `senal:cron` en los de tareas periódicas, para su silencio.

## R6. El silencio de staging

- **Decisión**: un `datadog_downtime_schedule` diario de 03:00 a 09:30 (Europe/Madrid) para los monitores `env:staging`. Media hora más que el aparcado, para el arranque y el `worker_dead` que el vigilante registra cada mañana (`30-observability/alarms.tf`).
- Un segundo silencio, de 03:00 a 11:30, para los de `senal:cron`. Una tarea horaria tarda hasta dos periodos en volver a contar.
- Las tareas diarias (retención) solo tienen monitor en prod, porque su ventana de dos días no cabe entre dos aparcados.

## R7. Error Tracking

- **Tipo de monitor**: `error-tracking alert`. Lo admite el proveedor 4.32.
- **Consulta** (documentación de Datadog; el filtro, inferido):

  ```text
  error-tracking("<filtro>").source("backend").new().rollup("count").by("issue.id").last("1d") > 0
  ```

  Un monitor de errores nuevos cubre también las regresiones, porque Error Tracking las vuelve a poner «For Review».
- **Activación**: la documentación no da una API ni un recurso de Terraform para activarlo en la org. Lo activa Luis desde la página de Error Tracking (tarea a mano), y el monitor se aplica después.
- **Requisito de los logs**: `error.kind` o `error.stack`, `service` y estado ERROR o superior. La 096 ya los pone (`contracts/log-record.md`).

## R8. Los tres objetivos

| Objetivo | Tipo | Bueno / total | Meta |
|---|---|---|---|
| El agente contesta | `metric` | `nexus.turns.good` / (`good` + `nexus.turns.bad`) | 99 % en 30 días |
| Contesta a tiempo | `time_slice` | p95 (o media, R9) de `turn_latency_ms` < 30.000 ms por intervalo de 300 s | 95 % en 30 días |
| Los webhooks y la API responden | `metric` | `nexus.http.requests` de `webhook_meta`, `webhook_billing` y `console` sin `5xx` / todas | 99,9 % en 30 días |

- `nexus.turns.good`: `@event:pipeline.run.done -@reason:provider_failure`.
- `nexus.turns.bad`: `@event:turn.failed OR (@event:pipeline.run.done @reason:provider_failure)`.

Las dos se agrupan solo por `env`. `pipeline.run.done` se escribe una vez por pasada del grafo. Un turno roto no la escribe, y escribe `turn.failed` (`runtime/dispatcher.py`).

«Contesta a tiempo» solo existe en prod: en staging, las métricas de la app duran una semana (099, criterio 11.3).

## R9. Percentiles de `turn_latency_ms`

- El p95 pide percentiles en la distribución: 5 series más por combinación, unas 20 en prod con cuatro canales.
- La 099 estima ~281 de 300 con prod. Las métricas nuevas de R8 suman 4.
- **Decisión**: la variable `turn_latency_percentiles`, `false` por defecto. Sin percentiles, «Respuesta más lenta» y «Contesta a tiempo» usan la media.
- Se decide con la medida real de CE-004 de la 099 (semana de staging, hasta el 2026-12-17): con 30 series de holgura o más, se encienden.

## R10. El simulacro de staging (CE-001)

- **Decisión**: invalidar la clave del proveedor de modelos de staging con una **versión nueva** del secreto, sin leer la actual. Después se manda un mensaje de prueba al agente de staging.
- Para volver, se mueve `AWSCURRENT` a la versión anterior (`update-secret-version-stage`) y se fuerza un despliegue. Así nunca hace falta conocer el valor.
- Antes se mira si el fallo simulado del Playground (`simulation/failures.py`) escribe `llm.call_complete` con `failed`. Si lo hace, es más limpio y no toca secretos.

## R11. Qué sustituye a cada alarma

La tabla está en data-model §5. La prueba 9.3 la genera desde los recursos `aws_cloudwatch_metric_alarm` de `30-observability` y la regla `task_failed_to_start`. Cada nombre necesita su sustituto en el catálogo, así que una alarma nueva sin sustituto pone la prueba en rojo.

Hay 30 alarmas, contadas el 2026-12-10: 16 de prod y 14 de staging, más las del autoescalado, que se quedan.

## R12. La retirada (historia 5)

- **Orden en staging**, después del simulacro:
  1. las alarmas y su tema SNS (`30-observability`, con `-target`, nunca entero: destruiría Grafana antes de tiempo);
  2. la regla `task_failed_to_start`;
  3. Grafana;
  4. la salida a CloudWatch del enrutador de los servicios que mandan a Datadog.
- **Prod**: lo mismo, en el paso a `main`, con el criterio 11.2 cumplido y una semana de monitores. Además `nexus-margin` y las dos alarmas creadas a mano, que hoy se adoptan con `import`.
- **Langfuse**: sale del worker (`observability/langfuse_client.py`, `tracing.py` y sus usos en `runtime/`), de `config.py`, de las variables de `20-services` y de `pyproject.toml`.
  - La columna que guarda el id de traza en `db/models/qa.py` se queda: borrarla pide una migración y no aporta nada.
  - Es independiente del simulacro: Langfuse está en modo vacío.
