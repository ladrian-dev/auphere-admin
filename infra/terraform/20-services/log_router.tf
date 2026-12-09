# Spec 099 (historia 1): el enrutador de logs (FireLens con aws-for-fluent-bit).
#
# Con ``log_router_enabled``, los contenedores de ``local.log_sources`` escriben
# por el enrutador, que manda cada línea a dos sitios: a CloudWatch, idéntica a
# la de hoy (los filtros de métricas de las alarmas siguen casando), y a
# Datadog EU1. Apagado (por defecto), cada fuente sigue con ``awslogs`` y su
# definición de tarea no cambia: el ``apply`` de los permisos y del bucket se
# puede hacer antes de la puerta de staging (criterio 11.1).
#
# - El enrutador **no es esencial** y se reinicia solo (``restartPolicy``): si
#   cae, la app sigue atendiendo (criterio 9.2). Lleva un techo de memoria: si
#   lo pasa, ECS lo mata y lo reinicia, y la app no lo nota (9.3).
# - La configuración de las salidas está en ``log-router/extra.conf``; la imagen
#   ``init`` la baja de S3 al arrancar.
# - Sus propios logs van a ``/nexus/<entorno>/log-router``, por ``awslogs``: es
#   donde se ve que el envío falla (una clave rechazada, Datadog caído).
#
# Licencia de la imagen (research R17): «This project is licensed under the
# Apache-2.0 License.» (github.com/aws/aws-for-fluent-bit).

locals {
  # data-model.md §1. litellm (solo staging), renderer (apagado) y grafana
  # (A3) no van a Datadog.
  log_sources = ["api", "runner", "scheduler", "egress", "metering", "pgbouncer", "migrate"]

  log_groups = merge(
    { for svc in local.services : svc => aws_cloudwatch_log_group.service[svc].name },
    {
      pgbouncer = aws_cloudwatch_log_group.pgbouncer.name
      migrate   = aws_cloudwatch_log_group.migrate.name
    },
  )

  # El ``logConfiguration`` de cada fuente. Mismo tipo en las dos ramas
  # (``tomap``): apagado, las opciones son las de siempre, letra por letra.
  log_configuration = {
    for src in local.log_sources : src => {
      logDriver = var.log_router_enabled ? "awsfirelens" : "awslogs"
      options = var.log_router_enabled ? tomap({
        # Líneas que el driver guarda mientras el enrutador no las recoge
        # (arranque, reinicio). Lo que pase de ahí se pierde en vez de crecer.
        "log-driver-buffer-limit" = tostring(var.log_driver_buffer_limit)
        }) : tomap({
        "awslogs-group"         = local.log_groups[src]
        "awslogs-region"        = var.region
        "awslogs-stream-prefix" = src
      })
    }
  }

  # El contenedor del enrutador de cada fuente: una lista vacía si está apagado.
  log_router_containers = {
    for src in local.log_sources : src => var.log_router_enabled ? [{
      name          = "log-router"
      image         = var.log_router_image
      essential     = false
      memory        = var.log_router_memory
      restartPolicy = { enabled = true, restartAttemptPeriod = 60 }
      firelensConfiguration = {
        type = "fluentbit"
      }
      environment = [
        { name = "aws_fluent_bit_init_s3_1", value = "${aws_s3_bucket.log_router_config.arn}/${aws_s3_object.log_router_config.key}" },
        { name = "NEXUS_LOG_SERVICE", value = src },
        { name = "NEXUS_LOG_SOURCE", value = src == "pgbouncer" ? "pgbouncer" : "python" },
        { name = "NEXUS_LOG_GROUP", value = local.log_groups[src] },
        { name = "NEXUS_ENV", value = terraform.workspace },
        { name = "NEXUS_AWS_REGION", value = var.region },
      ]
      secrets = [
        { name = "DD_API_KEY", valueFrom = "${data.aws_secretsmanager_secret.datadog.arn}:DD_API_KEY::" },
      ]
      logConfiguration = {
        logDriver = "awslogs"
        options = {
          "awslogs-group"         = aws_cloudwatch_log_group.log_router.name
          "awslogs-region"        = var.region
          "awslogs-stream-prefix" = src
        }
      }
    }] : []
  }
}

# El secreto lo creó Luis en el paso 0 (``{"DD_API_KEY": …}``); el stack
# ``50-datadog`` lo importa. Aquí solo se referencia: Terraform no lee su valor.
data "aws_secretsmanager_secret" "datadog" {
  name = "nexus/${terraform.workspace}/datadog"
}

resource "aws_cloudwatch_log_group" "log_router" {
  name              = "/nexus/${terraform.workspace}/log-router"
  retention_in_days = 7
}

# ── la configuración de las salidas ──────────────────────────────────────

resource "aws_s3_bucket" "log_router_config" {
  bucket = "nexus-${terraform.workspace}-log-router-config-${local.account_id}"
}

resource "aws_s3_bucket_public_access_block" "log_router_config" {
  bucket = aws_s3_bucket.log_router_config.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_object" "log_router_config" {
  bucket = aws_s3_bucket.log_router_config.id
  key    = "extra.conf"
  source = "${path.module}/log-router/extra.conf"
  etag   = filemd5("${path.module}/log-router/extra.conf")
}

# ── permisos ─────────────────────────────────────────────────────────────

# PgBouncer no tenía rol de tarea; el enrutador lo necesita para escribir en
# CloudWatch y leer su configuración. Solo lleva eso.
resource "aws_iam_role" "pgbouncer_task" {
  name               = "${local.name}-pgbouncer-task"
  assume_role_policy = data.aws_iam_policy_document.ecs_assume.json
}

data "aws_iam_policy_document" "log_router" {
  statement {
    sid = "WriteOwnEnvironmentLogs"
    # Sin CreateLogGroup: los grupos los crea Terraform, con su retención.
    actions = ["logs:CreateLogStream", "logs:PutLogEvents", "logs:DescribeLogStreams"]
    resources = [
      "arn:aws:logs:${var.region}:${local.account_id}:log-group:/nexus/${terraform.workspace}/*",
      "arn:aws:logs:${var.region}:${local.account_id}:log-group:/nexus/${terraform.workspace}/*:*",
    ]
  }

  statement {
    sid       = "ReadRouterConfig"
    actions   = ["s3:GetObject"]
    resources = ["${aws_s3_bucket.log_router_config.arn}/${aws_s3_object.log_router_config.key}"]
  }

  statement {
    sid       = "LocateRouterConfig"
    actions   = ["s3:GetBucketLocation"]
    resources = [aws_s3_bucket.log_router_config.arn]
  }
}

# ``migrate`` corre con el rol de la API, así que lo cubre la entrada ``api``.
resource "aws_iam_role_policy" "log_router" {
  for_each = merge(
    { for svc in local.services : svc => aws_iam_role.task[svc].id },
    { pgbouncer = aws_iam_role.pgbouncer_task.id },
  )

  name   = "log-router"
  role   = each.value
  policy = data.aws_iam_policy_document.log_router.json
}
