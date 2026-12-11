# Investigación: envío a Datadog

Cada decisión lleva lo elegido, por qué y lo que se descartó. R1–R12 salen del repo (`develop` 5bb7db55). R13–R20 son las comprobaciones externas que la spec no quería dar por hechas.

## Lo que sale del repo

### R1. Qué contenedores se envían

- **Decisión.** Siete fuentes:
  - `api`, `runner`, `scheduler`, `egress` y `metering`;
  - `pgbouncer`;
  - `migrate`.

  No se envían:
  - `litellm`, el proxy de staging, que puede llevar prompts;
  - `renderer`, que está apagado;
  - `grafana`, que se retira en A3;
  - ADOT, que se retira en esta spec.

  El enrutador de logs de cada tarea escribe sus propias líneas en un grupo pequeño de CloudWatch, `/nexus/<entorno>/log-router`, con 7 días. Es la única forma de ver que el enrutador falla cuando falla el envío.
- **Por qué.** Es la lista de la spec (criterio 1.1). Las fuentes que no se envían tienen dueño o fecha propios.
- **Descartado.** Mandar los logs del enrutador a Datadog por el propio enrutador: si el envío falla, su aviso se perdería con él.

### R2. Las líneas sueltas de las imágenes

Cuatro arreglos, uno por cada fuente de texto suelto que se vio en staging el 2026-12-09:

| Fuente | Arreglo |
|---|---|
| LiteLLM imprime `Provider List: …` (más una línea vacía) cuando un modelo no casa con su mapa: 12 líneas por worker al arrancar | `litellm.suppress_debug_info = True` donde se prepara el módulo (`nexus_api/core/litellm_map.py`). El `print` de `get_llm_provider_logic.py` solo sale si esa bandera es `False`. |
| Avisos de Python (`LangChainPendingDeprecationWarning`): 2 líneas | `logging.captureWarnings(True)` en `log_pipeline.configure()`. El aviso pasa por el logger `py.warnings` y, con él, por la cadena. |
| `alembic env.py` monta su propio `fileConfig` (texto a stderr) | `env.py` llama a `log_pipeline.configure()` en lugar de `fileConfig`. Las líneas de Alembic pasan por la cadena. |
| `scripts/release.sh` escribe `echo "release: …"` | Una función de shell, `log_event`, escribe una línea JSON con `event`, `level`, `timestamp` y `version`. Una prueba falla si queda un `echo` a la salida. |

- **Descartado.** Leerlas en Datadog con un parser de texto: se saltarían el seudónimo y la versión, y la regla de la 096 es arreglar en origen.

### R3. URL firmadas fuera de los logs

- **Decisión.** Un paso nuevo en la cadena, `strip_url_secrets`. Va después de `error_fields` y antes de `pseudonymize`, para que alcance también a `error.message` y `error.stack`. Recorre los valores de texto y, en todo lo que parezca una URL, quita dos cosas:
  - la parte de credenciales (`usuario:clave@`);
  - la consulta y el fragmento.

  Lo que queda es `esquema://host/ruta`, con un marcador fijo, `?…`, si había consulta. Antes de buscar con la expresión regular, mira si el valor contiene `://`, que es lo barato.
- **Por qué.** Los dos eventos conocidos (`media_fetch.failed` y `webhook.tiktok.media_download_failed`) escriben la URL firmada del CDN en `media_id`. Pero un error de `httpx` también la cita en su mensaje: arreglar solo los dos eventos dejaría la puerta abierta. La firma va siempre en la consulta, en los CDN de Meta y de TikTok y en las URL prefirmadas de S3.
- **Descartado.**
  - Arreglar solo los dos eventos: no cubre los mensajes de excepción.
  - Quitar la URL entera: el host y la ruta ayudan a diagnosticar y no son secretos.
- **Coste.** Cabe en la prueba de velocidad de la 096: tope de 4 veces la cadena anterior, con 2,96 en el runner.

### R4. Etiquetas de las métricas

- **Decisión.** `record_turn` y `record_turn_error` dejan de poner `tenant`, y el parámetro `tenant_id` desaparece de su firma: el que llama no puede volver a meterlo sin cambiar el contrato.
  - Una lista cerrada en `otel_metrics.py` fija las claves permitidas por instrumento: `intent`, `channel`, `stage`, `model`, `role`, `type`, `provider`, `code`, `stream`, `surface` y `degraded`.
  - Una prueba de aislamiento ejercita todos los helpers con un `InMemoryMetricReader`, y falla si aparece una clave fuera de la lista o una prohibida: `tenant`, `tenant_id`, `user`, `user_id`, `customer`, `phone`, `thread_id`, `channel_id`, `task`, `host` o `service.instance.id`.
- **Por qué.** Lo pide el criterio 5.2. Cada negocio multiplica las series, y el corte por negocio ya está en los logs.
- **Descartado.** Filtrar la etiqueta en el exportador: la métrica seguiría llevándola en el código, y cualquier otro exportador la mandaría.

### R5. Las métricas del autoescalado

- **Decisión.** Un módulo nuevo, `nexus_api/core/scaling_metrics.py`, publica con `boto3` (`cloudwatch.put_metric_data`):
  - **Qué.** Lee el mismo estado que ya alimenta los gauges de OTel: `_queue_lag` en el `runner` y `_outbound_backlog` en `egress`. Publica `queue_oldest_pending_seconds{stream}` y `outbound_pending_messages`.
  - **Dónde.** En el espacio `Nexus/Scaling`.
  - **Cuándo.** Cada 60 s, desde una tarea de asyncio, con la llamada en `asyncio.to_thread`. No publica nada hasta la primera medición.
  - **Si falla.** Un aviso cada 5 minutos como mucho por proceso (`scaling_metrics.publish_failed`), y sigue.
  - **Permiso.** `cloudwatch:PutMetricData` en los roles de `runner` y `egress`, con la condición `cloudwatch:namespace = Nexus/Scaling`.
- **El cambio, en tres pasos:**
  1. La app publica en `Nexus/Scaling` mientras ADOT sigue publicando en `Nexus`. Se comparan durante un día (`get-metric-data` de las dos).
  2. El autoescalado de `runner` y `egress` y la alarma `runner-queue-stalled` pasan a leer `Nexus/Scaling`.
  3. Se retiran ADOT, el grupo `emf`, la política `task_adot` y la regla de X-Ray.
- **Por qué un espacio propio.** En CloudWatch, dos publicadores sobre la misma serie se suman en la misma estadística, y no se podría comparar. Lo dejó escrito la nota de `taskdefs.tf` sobre `OTelLib`: una dimensión de más y la política mira una métrica vacía.
- **Descartado.**
  - Publicar en `Nexus` y apagar ADOT de golpe: sin comparación posible.
  - Escalar por CPU: el `runner` espera al modelo y no gasta CPU (ADR-051).

### R6. El cliente de métricas de Datadog

- **Decisión.** Cuando `NEXUS_DATADOG_METRICS=true`, `install_metrics` monta un `OTLPMetricExporter` con:
  - el endpoint de Datadog (R16);
  - la cabecera `dd-api-key`, que sale de `Settings.datadog_api_key` (secreto `NEXUS_DATADOG_API_KEY`).

  La clave no se escribe nunca: `Settings` la guarda como `SecretStr`. Los fallos de exportación pasan a un aviso cada 5 minutos por proceso, porque el SDK de OTel escribe uno por cada intento fallido; se hace con un filtro sobre su logger.
- **Variable por entorno** (`datadog_app_metrics` en `20-services`): `true` en prod; en staging, `true` solo durante la verificación (≤ 7 días, criterio 11.3).
- **Mientras ADOT siga.** El endpoint de hoy (`127.0.0.1:4318`) se queda. El paso a Datadog va en el mismo `apply` que retira ADOT, en el paso 3 de R5.

### R7. La migración y su código de salida

- **Decisión.** `deploy-staging.yml` y `deploy-prod.yml` leen el código de salida del contenedor llamado `migrate`:

  ```
  tasks[0].containers[?name=='migrate'] | [0].exitCode
  ```

  Hoy leen `containers[0]`.
- **Por qué.** Con el enrutador, la tarea tiene dos contenedores, y ECS no garantiza su orden. Si la consulta leyera el del enrutador, una migración fallida pasaría como buena.

### R8. Roles de tarea

- **`pgbouncer`** no tiene rol de tarea. Le hace falta uno, solo para que el enrutador escriba en CloudWatch durante el envío doble.
- **`migrate`** usa el rol de `api`.
- **Permiso del enrutador.** Para escribir en CloudWatch, `logs:CreateLogStream` y `logs:PutLogEvents` sobre los grupos `/nexus/<entorno>/*`. Sustituye al permiso de escribir logs que hoy tiene la política `adot`, que se va.
- **Leer la clave de Datadog.** Los dos roles de ejecución (`execution` y `execution_proxy`) pueden leer `nexus/<entorno>/datadog`, para pasarla al enrutador (`secretOptions`) y a la app (`secrets`).

### R9. Un stack único para lo que es de la org

- **Decisión.** `infra/terraform/50-datadog/` tiene un solo workspace, `shared`, comprobado con un `check` como los demás stacks. Lleva:
  - **De la org de Datadog:** pipelines, índices, escáner, métricas desde logs y archivo.
  - **De la cuenta de AWS:** el rol de la integración, el bucket del archivo, los secretos y Firehose.

  Lo que va por entorno se declara con `for_each` sobre `var.sending_environments`, que es `["staging"]` hasta `main`. Pasar prod es añadirlo a esa lista, el día del paso a producción.
- **Por qué.** La org y la cuenta son una sola. Con un workspace por entorno, el secreto compartido y la integración estarían en dos estados a la vez, y el que aplica segundo pelearía con el primero.
- **Descartado.** Poner la integración en `30-observability`: ese stack tiene workspaces por entorno, y la trampa de Grafana (`-target`).

### R10. Claves

- **Decisión.**
  - **Los tres secretos del paso 0** entran en `50-datadog` con bloques `import`. Se declaran como `aws_secretsmanager_secret` y nunca como su versión: Terraform no toca su valor.
  - **El proveedor de Datadog** lee `DD_API_KEY` (del secreto de prod: la org es una) y `DD_APP_KEY` (del compartido) con `aws_secretsmanager_secret_version`. Quien ejecuta `apply` no los ve; quedan en el estado, que ya guarda otros secretos en un bucket cifrado y privado.
  - **Las tareas** reciben la clave de su entorno por `valueFrom` (`<arn>:DD_API_KEY::`) y nunca por `value`.
- **Por qué.** Lo piden los criterios 10.1 y 10.3. El valor no pasa por ninguna persona ni por el repo.
- **Descartado.**
  - Variables de entorno `DD_API_KEY` y `DD_APP_KEY` en la máquina de quien aplica: obligaría a leer el secreto a mano, y la regla es no leerlo nunca.

### R11. Logs de Aurora

- **Decisión.**
  - **Parámetros del grupo de Aurora** (`10-data`): `log_parameter_max_length = 0`, `log_parameter_max_length_on_error = 0` y `log_error_verbosity = terse`.
  - **El grupo de CloudWatch** `/aws/rds/cluster/<cluster>/postgresql` entra en Terraform (bloque `import`), con 1 día de retención.
  - **Firehose** sale de `50-datadog`, por entorno de `sending_environments`.
- **Por qué.** El 2026-12-09, en una semana de staging, 3 de 39 líneas traían `DETAIL: parameters: …`. Los dos grupos (staging y prod) no caducan nunca.
- **Qué se pierde.** `terse` quita también `HINT`, `QUERY` y `CONTEXT`. Para leer un error de SQL queda la línea de la app, que ya resume el error sin la fila desde la 096.

### R12. Orden y puertas

En el plan, «Orden de despliegue». Lo de staging se aplica en cuanto pasa la revisión de la 096 a las 48 h (hacia el 2026-12-11). Lo de prod, con el paso a `main`, y solo si se cumple el criterio 11.2.

## Comprobaciones externas

Investigadas el 2026-12-09 en la documentación oficial (Datadog, AWS, registro de Terraform, postgresql.org). Las que la documentación no confirma se comprueban en staging antes de construir encima, y llevan su alternativa escrita.

### R13. La integración con AWS en eu-south-2

- **Lo que dice la documentación.**
  - eu-south-2 **no aparece** en ninguna página de Datadog.
  - Las regiones opcionales (*opt-in*) tienen que estar activadas en AWS y en la ficha de la integración.
  - La cuenta de Datadog para EU1 es `464622532012`.
  - El recurso es `datadog_integration_aws_account` (proveedor 4.32.0):
    - `aws_regions { include_only = ["eu-south-2"] }`;
    - `metrics_config { namespace_filters { include_only = [...] } }`;
    - `logs_config { lambda_forwarder {} }` vacío, sin logs;
    - `resources_config { extended_collection = false, cloud_security_posture_management_collection = false }`: el primero vale `true` si no se dice;
    - `traces_config { xray_services {} }`.
  - El identificador externo sale de `datadog_integration_aws_external_id`, y caduca si la cuenta no se aplica en 48 h.
- **Decisión.** La primera tarea de infraestructura es una comprobación en staging: aplicar solo la integración y ver que las métricas de RDS de eu-south-2 llegan en menos de 30 minutos.
- **Alternativa.** Si no llegan, las métricas de AWS se quedan en CloudWatch: A3 mantiene las tres alarmas de datos y A2 cierra sin la Historia 5. Lo mismo pasa con los logs de Aurora (R14).
- **El permiso.** Datadog publica una sola política, de 125 acciones, y ninguna solo para métricas. El rol lleva:
  - `cloudwatch:Get*`, `cloudwatch:List*` y `cloudwatch:Describe*`;
  - `tag:GetResources`, `tag:GetTagKeys` y `tag:GetTagValues`;
  - `Describe*` y `List*` de `ecs`, `rds`, `elasticache` y `elasticloadbalancing`;
  - y, solo sobre el bucket del archivo, `s3:PutObject`, `s3:GetObject` y `s3:ListBucket` (R18).

  Si Datadog se queja de un permiso que falta, se añade uno a uno, con su porqué.

### R14. Firehose hacia Datadog en eu-south-2

- **Lo que dice la documentación.**
  - Firehose tiene endpoint en eu-south-2.
  - La guía de AWS ofrece el destino «Datadog logs – EU» y no excluye ninguna región, pero nada lo confirma para esta.
  - URL de EU1: `https://aws-kinesis-http-intake.logs.datadoghq.eu/v1/input`.
  - CloudWatch ya manda comprimido (gzip): Firehose no debe comprimir otra vez.
  - Un grupo `/aws/rds/...` llega a Datadog con `source:rds`.
- **Decisión.** Se comprueba en staging al crear el flujo.
- **Alternativa.** Si no se puede, los logs de Aurora no se envían. Su grupo pasa a 7 días en vez de 1, para que se puedan leer en CloudWatch; los parámetros de R11 se aplican igual. Se anota en la spec.

### R15. Filtro por entorno en la integración

- **Lo que dice la documentación.** El `tag_filters` antiguo está obsoleto y deja de funcionar el 2027-03-17, y además solo admitía `rds` y `application_elb` de nuestros cuatro espacios. El nuevo, `resource_type_tag_filters { service, resource_types, expression }` (proveedor ≥ 4.30.0), no publica la lista de servicios que admite. Las etiquetas llegan en minúsculas: `environment:staging`.
- **Decisión.** Se usa `resource_type_tag_filters` en los cuatro espacios.
- **Alternativa.** El espacio que no lo admita no se recoge hasta `main` (criterio 7.4), y se anota cuál.

### R16. La entrada OTLP sin Agent

- **Lo que dice la documentación.**
  - Endpoint de EU1: `https://otlp.datadoghq.eu/v1/metrics`, con la cabecera `dd-api-key`. No lleva aviso de vista previa, pero Datadog recomienda un Agent o un Collector para producción.
  - Los contadores e histogramas **acumulados se descartan con una respuesta de éxito**: hacen falta en delta.
  - Desde el 2026-09-01, los histogramas exponenciales se guardan tal cual.
  - Los atributos `aws.ecs.task.arn` y `container.id` se convierten en etiquetas: una serie por tarea. `service.instance.id`, no, salvo que se pida.
  - La facturación de Fargate es por tarea vigilada, y no se sabe si una tarea que solo manda OTLP cuenta.
- **Decisión.**
  - El exportador se crea con temporalidad delta explícita, y no se fía solo de la variable de entorno. Una prueba lo comprueba (criterio 12.2).
  - El recurso no lleva atributos de ECS, de contenedor ni de host. Hoy no los lleva: el SDK solo usa el detector `otel`. Una prueba lo mantiene.
  - El cobro por tarea se mira en el uso estimado durante la verificación de 7 días (criterio 11.3).
- **Alternativa si cobra por tarea.** Las métricas de la app no van a Datadog. A3 monta sus monitores sobre las métricas desde logs, que no dependen de esto, y las de la app se quedan sin destino: el código las sigue midiendo, sin exportar.

### R17. El enrutador de logs y sus dos salidas

- **Lo que dice la documentación.**
  - En Fargate solo se admite `config-file-type: file`.
  - La imagen `init` de `aws-for-fluent-bit` baja la configuración de S3 al arrancar (variables `aws_fluent_bit_init_s3_N`, con `s3:GetObject` y `s3:GetBucketLocation` en el rol de tarea).
  - FireLens convierte las opciones de `logConfiguration` en una sola salida.
  - La política de reinicio (`restartPolicy`) funciona en Fargate, también en contenedores que no son esenciales. Su periodo va de 60 a 1800 s, y un contenedor que sale antes de ese periodo no se reinicia. AWS recomienda que el enrutador sea esencial.
  - Si se llena `Mem_Buf_Limit`, la entrada se para y se pierden registros. `log-driver-buffer-limit` necesita la versión de plataforma 1.4.0.
- **Decisión.**
  - **Imagen.** El enrutador usa `aws-for-fluent-bit:init-3.5.11`, la última de la región el 2026-12-09, leída del parámetro público de SSM. Se fija por variable y nunca por `stable`. Licencia: «This project is licensed under the Apache-2.0 License.»
  - **Configuración.** Un único fichero, `infra/terraform/20-services/log-router/extra.conf`, subido por Terraform a un bucket por entorno (`nexus-<entorno>-log-router-config`). Usa variables de entorno del contenedor (`${NEXUS_LOG_SERVICE}`, `${NEXUS_LOG_GROUP}`, `${NEXUS_ENV}`) y lleva dos salidas:
    - `cloudwatch_logs`, con `log_key log`: escribe la línea original, idéntica a la de hoy, y los filtros de métricas siguen casando;
    - `datadog`, con `Host http-intake.logs.datadoghq.eu`, `TLS on`, `compress gzip`, `dd_service`, `dd_source`, `dd_tags env:<entorno>`, `dd_message_key log` y `provider ecs`.

    La clave entra por `secretOptions` como variable de entorno del enrutador. El contenedor de la app lleva `logDriver = awsfirelens` sin opciones.
  - **Memoria.** Cada salida lleva `storage.total_limit_size 64M` y `Retry_Limit 5`, y la entrada `Mem_Buf_Limit 16MB`; el búfer del driver se fija en `log-driver-buffer-limit = 10000` líneas. Lo que pase de ahí se pierde, en vez de agotar la tarea.
  - **Si el enrutador se cae** (criterio 9.2). El enrutador **no es esencial** y lleva `restartPolicy` con `restartAttemptPeriod = 60`. Va contra la recomendación de AWS, a propósito: la spec prefiere que la app siga atendiendo. Se prueba en staging con un enrutador que sale a propósito.
  - **Si la prueba falla** (la app se bloquea o no se reinicia), el enrutador pasa a esencial: la tarea entera se sustituye, y el servicio sigue atendiendo con las demás tareas mientras ECS la recrea.
- **Por comprobar.** Que Datadog convierta en atributos el JSON de `log`. Si no lo hace, se añade un filtro `parser` con `Preserve_Key On`, que no toca la salida de CloudWatch.

### R18. Archivo en S3

- **Lo que dice la documentación.**
  - Escribe y lee el rol de la integración.
  - Para escribir basta `s3:PutObject` sobre `bucket/*`.
  - Para buscar y rehidratar hacen falta `s3:GetObject` y `s3:ListBucket`.
  - Recurso `datadog_logs_archive` con `s3_archive { bucket, path, account_id, role_name }`, y `encryption_type = "SSE_S3"`.
- **Decisión.** Como en `data-model.md` §2. Es la única excepción a «el rol no lee S3» (criterio 7.2).

### R19. Escáner, índices y métricas desde logs

- **Escáner.** `datadog_sensitive_data_scanner_group` y `_rule`, con `standard_pattern_id` sacado del data source `datadog_sensitive_data_scanner_standard_pattern`. Están en la biblioteca:
  - teléfono (solo logs);
  - correo;
  - IBAN;
  - tarjetas por marca;
  - claves de AWS;
  - claves de OpenAI y de Anthropic;
  - claves de Stripe;
  - DNI y número de la Seguridad Social de España, que se añaden.

  No hay regla para el token de Meta: se define una propia, con la forma `EAA[A-Za-z0-9]{20,}`. Se cobra por bytes escaneados; con unos 1 GB al mes, es despreciable.
- **Índices.** `retention_days` admite 3, 7, 15, 30, 45 y 60 si la org tiene activada la retención fuera de contrato. Si el `apply` lo rechaza, el administrador la activa en la configuración de la org (Luis).
- **Métricas desde logs.** Se calculan sobre todo lo que entra, también lo excluido o por encima de la cuota, y solo con logs de los últimos 20 minutos. Se cobran como métricas propias (`data-model.md` §3.3).

### R20. Postgres de Aurora

Comprobado el 2026-12-09 con `describe-db-cluster-parameters` sobre el grupo de staging: `log_parameter_max_length`, `log_parameter_max_length_on_error` y `log_error_verbosity` se pueden cambiar en el grupo de clúster, son dinámicos y no necesitan reiniciar.

Según postgresql.org:
- `log_parameter_max_length = 0` deja de escribir los parámetros (vale -1, sin límite, si no se dice);
- `_on_error` ya vale 0;
- `terse` quita `DETAIL`, `HINT`, `QUERY` y `CONTEXT`.

Un valor escrito literalmente en el SQL no es un parámetro y seguiría saliendo. La app usa consultas con parámetros, y la red del escáner cubre el resto.

### R21. Proveedor de Terraform de Datadog

Versión 4.32.0, del 2026-11-25, con licencia MPL-2.0. Es una herramienta que corre en la máquina de quien aplica y no se distribuye con el producto (constitución §VIII). Se fija `~> 4.32`.
