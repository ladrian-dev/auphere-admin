# Datadog

Logs y métricas de Nexus en Datadog EU1 (spec 099, A2 de ADR-051). El porqué
está en la KB, en `decisions/ADR-051-observabilidad-en-datadog.md`; los detalles,
en `specs/099-envio-a-datadog/`. Los monitores son de A3.

## Qué llega

| Qué | Por dónde | Interruptor |
|---|---|---|
| Logs de `api`, `runner`, `scheduler`, `egress`, `metering`, `pgbouncer` y `migrate` | Enrutador de logs (FireLens) en cada tarea: a CloudWatch **y** a Datadog | `log_router_enabled` (`20-services`) |
| Métricas de la app (`otel_metrics.py`) | OTLP directo a `otlp.datadoghq.eu`, en delta | `datadog_app_metrics` (`20-services`) |
| Métricas de AWS (ECS, RDS, ALB, ElastiCache) | La integración de Datadog, con un rol de solo lectura | `sending_environments` (`50-datadog`) |
| Logs de Aurora | Firehose, desde su grupo de CloudWatch | `sending_environments` (`50-datadog`) |

Las dos métricas del autoescalado **no** van a Datadog: `runner` y `egress` las
publican en CloudWatch (`Nexus/Scaling`, `nexus_api/core/scaling_metrics.py`),
siempre con la dimensión `environment`: staging y prod comparten cuenta y región.

## Lo que nunca llega

- **Un teléfono, un `user_id` o un `thread_id` en claro.** Lo seudonimiza la
  cadena de la 096, y el Sensitive Data Scanner hace de segunda red.
- **Una URL firmada o una credencial.** `strip_url_secrets` las quita
  ([`docs/logs.md`](logs.md), «Las URL»).
- **Una etiqueta de métrica por negocio, usuario o tarea.** Solo las de
  `otel_metrics.ALLOWED_LABELS`, más tres de las métricas automáticas
  (`INSTRUMENTATION_LABELS`); la vista del SDK quita las demás. Lo vigila
  `tests/isolation/test_099_metrics_carry_no_tenant.py`.
- **Los parámetros de las consultas de Aurora.** `log_parameter_max_length = 0`
  y `log_error_verbosity = terse`, en el grupo de parámetros del clúster.

## Las claves

En Secrets Manager, creadas a mano en el paso 0 y nunca leídas por una persona:

| Secreto | Campo | Lo usa |
|---|---|---|
| `nexus/staging/datadog`, `nexus/prod/datadog` | `DD_API_KEY` | El enrutador y la app, como secreto de ECS (`valueFrom …:DD_API_KEY::`) |
| `nexus/shared/datadog-terraform` | `DD_APP_KEY` | El proveedor de Terraform de `50-datadog`. Clave con permisos acotados (T037) |
| `nexus/<entorno>/datadog-firehose` | `api_key` | Firehose de Aurora, que lo lee en cada entrega. Repite la clave de API del entorno con la forma que pide Firehose |

Un secreto que falte o no sea JSON impide arrancar las tareas (ECS resuelve los secretos antes de arrancar): una regla de `30-observability` (`task_launch.tf`) avisa por el tema de alertas de cada tarea con `TaskFailedToStart`.

`50-datadog` importa los secretos (el secreto, no su versión). Ninguna clave
queda en su estado: el proveedor las lee como recursos efímeros (Terraform 1.10
o más) y Firehose lee la suya del secreto (T036). Las versiones antiguas del
estado, de antes del 2026-12-10, sí guardan las claves de entonces: por eso se
revocaron (T037).

Para rotar la clave de API de un entorno se crea en Datadog una nueva, se pone
en **los dos** secretos del entorno (`DD_API_KEY` y `api_key`), se fuerza un
despliegue de sus servicios (las tareas la leen al arrancar) y solo entonces se
revoca la antigua. Firehose coge la nueva solo. Ninguno de estos pasos muestra
el valor: se lee con `read -s` y se escribe con `jq`.

### Crear y rotar las claves sin verlas (T037)

En Datadog EU1, *Organization Settings*. Cada clave se copia del navegador y se
pega en `read -s`, que no la enseña ni la deja en el historial.

1. **Clave de aplicación de Terraform.** *Service Accounts* → `nexus-terraform`
   → *New Key*, con estos permisos (se pueden cambiar después; si un `apply`
   da 403, el error dice cuál falta):
   `aws_configuration_read`, `aws_configuration_edit`, `aws_configurations_manage`,
   `logs_modify_indexes`, `logs_write_exclusion_filters`, `logs_write_archives`,
   `logs_read_archives`, `logs_write_pipelines`, `logs_write_processors`,
   `logs_generate_metrics`, `logs_read_data`, `data_scanner_read`,
   `data_scanner_write`, `monitors_read`, `monitors_write`, `monitors_downtime`,
   `slos_read`, `slos_write`, `dashboards_read`, `dashboards_write`,
   `error_tracking_read`.

   ```bash
   read -s DD_KEY && jq -n --arg k "$DD_KEY" '{DD_APP_KEY:$k}' | AWS_PROFILE=nexus aws --region eu-south-2 secretsmanager put-secret-value --secret-id nexus/shared/datadog-terraform --secret-string file:///dev/stdin && unset DD_KEY
   ```

2. **Clave de API de staging**, nueva (*API Keys* → *New Key*). Va a los dos
   secretos de staging; el de Firehose se crea la primera vez y después se
   actualiza con `put-secret-value`:

   ```bash
   read -s DD_KEY && jq -n --arg k "$DD_KEY" '{DD_API_KEY:$k}' | AWS_PROFILE=nexus aws --region eu-south-2 secretsmanager put-secret-value --secret-id nexus/staging/datadog --secret-string file:///dev/stdin && jq -n --arg k "$DD_KEY" '{api_key:$k}' | AWS_PROFILE=nexus aws --region eu-south-2 secretsmanager create-secret --name nexus/staging/datadog-firehose --description 'Clave de API de Datadog de staging con la forma que pide Firehose ({"api_key": ...}). Se carga a mano; la lee Firehose.' --tags Key=Environment,Value=staging Key=ManagedBy,Value=manual --secret-string file:///dev/stdin && unset DD_KEY
   ```

3. **Clave de API de prod**, nueva. Prod aún no manda nada; su secreto de
   Firehose se crea en T035, antes de que prod entre en `sending_environments`.

   ```bash
   read -s DD_KEY && jq -n --arg k "$DD_KEY" '{DD_API_KEY:$k}' | AWS_PROFILE=nexus aws --region eu-south-2 secretsmanager put-secret-value --secret-id nexus/prod/datadog --secret-string file:///dev/stdin && unset DD_KEY
   ```

4. `apply` de `50-datadog` (importa el secreto de Firehose y lo usa) y
   despliegue forzado de los servicios de staging.
5. Comprobado que staging y Firehose siguen entregando, **revocar en Datadog las
   tres claves antiguas** (`nexus-staging`, `nexus-prod` y la de aplicación
   anterior de `nexus-terraform`): siguen en las versiones del estado de antes
   del 2026-12-10.

## Aplicar

Orden y puertas: `specs/099-envio-a-datadog/plan.md`, «Orden de despliegue».
En corto:

1. `20-services` con los dos interruptores apagados. Crea el bucket de
   configuración del enrutador, su grupo de logs y los permisos. Ninguna tarea
   cambia salvo `runner` y `egress`, que empiezan a publicar en
   `Nexus/Scaling`.
2. `50-datadog` (workspace `shared`), primero solo la integración con AWS:
   comprobar que llegan las métricas de RDS de eu-south-2 (quickstart §2).
3. `10-data` en staging (los parámetros de Aurora) y Firehose (quickstart §3).
4. **Tras la puerta de staging** (la revisión de las 48 h de la 096):
   `log_router_enabled = true` en `staging.tfvars` y `apply`.
5. Prod: solo en el paso a `main`, con Datadog en
   `compliance/subencargados.md` y el preaviso a los clientes vencido.

## Comprobar

`specs/099-envio-a-datadog/quickstart.md` tiene cada comprobación, con lo que
se espera y lo que se hace si falla. Las dos que más importan:

- **Que CloudWatch sigue recibiendo todo.** Los filtros de métricas de las
  alarmas (`platform_alert`, `db_auth_failed`, `scheduler_leader_failed`) leen
  de ahí.
- **Que un fallo del envío no tumba nada.** Con una clave inválida, las tareas
  siguen sanas y el rechazo aparece en `/nexus/<entorno>/log-router`.

## Apagar

- **Logs:** `log_router_enabled = false` y `apply`. Las tareas vuelven a
  `awslogs`, letra por letra como antes.
- **Métricas de la app:** `datadog_app_metrics = false` y `apply`.
- **AWS y Aurora:** quitar el entorno de `sending_environments` en `50-datadog`
  y `apply`.

Nada de esto toca CloudWatch: mientras A3 no lo retire, CloudWatch lo tiene
todo.

## Alertas, objetivos y tableros (spec 101)

Todo en `infra/terraform/50-datadog`; nadie crea un monitor a mano en Datadog.

- **El catálogo es `alerts/monitors.json`.** Un monitor nuevo es una entrada:
  nombre, tipo, consulta, umbral (`critical`), prioridad, entornos, servicio,
  mensaje («Qué pasa», «Primer paso», «Dónde mirar») y, si sustituye a una
  alarma de CloudWatch, `replaces`. Las pruebas `test_101_*` leen el mismo
  archivo: comprueban que el evento existe en el código, que nada agrupa una
  métrica por negocio y que cada alarma tiene sustituto.
- **Las etiquetas cambian por fuente**, y la consulta usa la variable de la
  suya: `${logs_env}` (logs y métricas desde logs: `env:prod`),
  `${metrics_env}` (métricas de la app: `env:production`) y `${aws_env}`
  (integración de AWS: `environment:prod`).
- **Prioridad y aviso.** P1 suena solo en prod, al usuario de Datadog del
  parámetro de SSM `/nexus/shared/datadog-p1-handle` (cambiarlo es cambiar el
  parámetro y aplicar). P2 y P3 se ven sin sonar. Staging nunca pasa de P2 ni
  nombra a nadie.
- **Entornos**: `monitor_environments`, `["staging"]` hasta el paso a `main`.
- **Silencios**: staging se silencia de 03:00 a 09:30 (Madrid) mientras está
  aparcado, y las tareas periódicas hasta las 11:30 (`downtimes.tf`).
- **Objetivos** (`slos.tf`): «El agente contesta», «Contesta a tiempo» (solo
  prod) y «Los webhooks y la API responden». **Tableros** (`dashboards.tf`):
  Pulso, Clientes finales y agentes, y Plataforma, uno por entorno.
- **Error Tracking** se activa a mano en la org; después,
  `error_tracking_enabled = true` y `apply` crea «Error nuevo».

Lo que cada monitor mira y por qué está en
`specs/101-alertas-en-datadog/data-model.md`.
