# Guía de comprobación: envío a Datadog

Lo que las pruebas no pueden ver se comprueba aquí, en staging, en el orden del plan. Cada comprobación dice qué se espera y qué se hace si falla. Perfil de AWS `nexus`, región `eu-south-2`. En Datadog, la org de contacto@ en EU1.

## 1. Local

```bash
./scripts/verify.sh lint
cd apps/api && NEXUS_DATABASE_URL=postgresql+asyncpg://nexus:nexus@localhost:5433/nexus_test_099 \
  uv run pytest tests/unit/test_099_*.py tests/isolation/test_099_*.py tests/unit/test_log_pipeline.py tests/isolation/test_096_*.py -q
uv run --directory apps/worker --with lupa pytest tests/unit -q -k "scaling or litellm or consumer or outbound"
terraform -chdir=infra/terraform/50-datadog validate
```

Se espera: todo en verde. La prueba de velocidad de la 096 sigue por debajo de 4.

## 2. Integración con AWS (R13)

Aplicar solo `datadog_integration_aws_external_id`, el rol y `datadog_integration_aws_account`.

- **En los 30 minutos siguientes**, en Datadog, `aws.rds.cpuutilization{region:eu-south-2}` tiene datos. Si no, se activa eu-south-2 en la ficha de la integración y se vuelve a mirar.
- **Si sigue sin datos**, se aplica la alternativa de R13.
- **Filtro por entorno (R15).** Ninguna serie lleva `environment:prod`. Anotar qué espacios admiten `resource_type_tag_filters`.

## 3. Aurora y Firehose (R11, R14)

- **Parámetros.** `describe-db-cluster-parameters` muestra los tres con `Source = user`.
- **Una consulta lenta de prueba** (`SELECT pg_sleep(2.5)` con un parámetro) deja en CloudWatch su línea, sin `DETAIL: parameters`.
- **El flujo de Firehose de staging** se crea sin error. En Datadog aparece `source:rds` con esa línea.

## 4. Envío doble (CE-001, CE-002, CE-003)

Requisito: la revisión de las 48 h de la 096 pasada (puerta 11.1).

- **Tras el `apply` con `log_router_enabled = true`**, cada servicio aparece en Datadog con `service`, `env:staging` y `version`.
- **24 h después**, por servicio:
  - cuentas de Datadog frente a Logs Insights, con una diferencia de ≤ 1 %;
  - `cron.run_complete` frente a lo que toca según el calendario;
  - volumen frente a la misma franja de la semana anterior.
- **`-@version:*`** en las imágenes `api` y `worker`: cero líneas sin parsear.
- **Una semana después**, en Datadog:
  - una búsqueda de secuencias de 8 o más dígitos, `?…` y `parameters:` no encuentra datos de clientes;
  - el escáner muestra lo que ha tapado.
- **Los cuatro filtros de métricas de CloudWatch** siguen recibiendo datos: `describe-metric-filters` y un evento de prueba.

## 5. Fallos (CE-006, criterio 9.2)

- **Clave inválida.** Se crea a mano una versión del secreto de staging con una clave inválida. Esa versión la escribe Luis, porque es un valor de secreto. Se redespliega y se esperan 30 minutos:
  - las tareas siguen sanas;
  - CloudWatch recibe todo;
  - el grupo `log-router` muestra el rechazo.

  Después se vuelve a la versión buena.
- **Enrutador que se cae.** Una revisión de tarea de prueba con un enrutador que sale a los 120 s. Se espera:
  - la app sigue;
  - el enrutador vuelve en menos de 1 minuto;
  - las líneas de ese hueco llegan después.

  Si no se cumple, se aplica la alternativa de R17: el enrutador pasa a esencial.

## 6. Autoescalado (CE-005)

- **Un día con las dos publicaciones.** `get-metric-data` de `Nexus` (ADOT) frente a `Nexus/Scaling`, por `stream`: la misma forma, con diferencias de un periodo como mucho.
- **Tras el cambio de la política y la alarma, y con ADOT retirado:**
  - una prueba de carga (mensajes de prueba en la cola de entrada) escala `runner` como antes, con un margen de 1 minuto;
  - `runner-queue-stalled` no queda en `INSUFFICIENT_DATA`.

## 7. Métricas de la app y coste (CE-004, CE-007)

- **Siete días de métricas de staging.** En «Plan and Usage», las métricas propias son ≤ 300 y ninguna lleva `tenant`, `task_arn` ni `container_id`.
- **El uso estimado de tareas de Fargate** no sube por la OTLP. Si sube, se aplica la alternativa de R16.
- **Primera semana de prod.** El uso estimado proyecta ≤ 92 US$ al mes.
