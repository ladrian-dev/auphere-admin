# La integración de Datadog con AWS (research R13 y R15; criterios 7.1–7.4).
#
# Datadog (su cuenta de EU1, 464622532012) asume un rol en la nuestra para leer
# métricas de CloudWatch y escribir el archivo de logs. Es una cuenta ajena: el
# rol lleva lo mínimo, y una prueba de aislamiento
# (`tests/isolation/test_099_datadog_role_reads_nothing_else.py`) falla si
# puede leer un secreto, un parámetro cifrado, una clave de KMS, un log de
# CloudWatch o cualquier bucket que no sea el archivo.
#
# **Comprobación de staging antes de construir encima (quickstart §2).**
# eu-south-2 no aparece en ninguna página de Datadog. Se aplica primero solo
# esto (el identificador externo, el rol, su política y la cuenta), y en 30
# minutos `aws.rds.cpuutilization{region:eu-south-2}` tiene que tener datos.
# Si no: activar eu-south-2 en la ficha de la integración y volver a mirar. Si
# sigue sin datos, la alternativa de R13: las métricas de AWS se quedan en
# CloudWatch (A3 mantiene sus tres alarmas de datos), A2 cierra sin la
# historia 5 y se borran este fichero y `firehose_aurora.tf`.

# Caduca si la cuenta no se aplica en 48 h: van en el mismo `apply`.
resource "datadog_integration_aws_external_id" "this" {}

data "aws_iam_policy_document" "datadog_integration_trust" {
  statement {
    actions = ["sts:AssumeRole"]

    principals {
      type        = "AWS"
      identifiers = ["arn:aws:iam::464622532012:root"]
    }

    condition {
      test     = "StringEquals"
      variable = "sts:ExternalId"
      values   = [datadog_integration_aws_external_id.this.id]
    }
  }
}

resource "aws_iam_role" "datadog_integration" {
  name               = "nexus-datadog-integration"
  description        = "Datadog EU1: métricas de CloudWatch de eu-south-2 y el archivo de logs (spec 099)."
  assume_role_policy = data.aws_iam_policy_document.datadog_integration_trust.json

  lifecycle {
    precondition {
      condition     = terraform.workspace == "shared"
      error_message = local.workspace_error
    }
  }
}

# Datadog publica una sola política, de 125 acciones, y ninguna solo para
# métricas (R13). Esta lleva lo que piden las métricas de los cuatro espacios
# y el archivo. Si Datadog se queja de un permiso que falta, se añade uno a
# uno, con su porqué; nunca su política entera.
#
# `ecs:Describe*` incluye `DescribeTaskDefinition`, que devuelve las variables
# `environment` de las tareas. Ninguna lleva secretos: los secretos van por
# `secrets` (`valueFrom`), que solo da el ARN.
data "aws_iam_policy_document" "datadog_integration" {
  statement {
    sid = "ReadMetrics"
    actions = [
      "cloudwatch:Get*",
      "cloudwatch:List*",
      "cloudwatch:Describe*",
    ]
    resources = ["*"]
  }

  # Las etiquetas de los recursos: con ellas filtra por `environment` (R15).
  statement {
    sid = "ReadTags"
    actions = [
      "tag:GetResources",
      "tag:GetTagKeys",
      "tag:GetTagValues",
    ]
    resources = ["*"]
  }

  # ECS sin DescribeTaskDefinition ni DescribeTasks: enseñarían el entorno en
  # claro de las tareas (revisión de seguridad del 2026-12-09).
  statement {
    sid = "DescribeMonitoredResources"
    actions = [
      "ecs:ListClusters",
      "ecs:ListServices",
      "ecs:ListContainerInstances",
      "ecs:DescribeClusters",
      "ecs:DescribeServices",
      "ecs:DescribeContainerInstances",
      "rds:Describe*",
      "rds:List*",
      "elasticache:Describe*",
      "elasticache:List*",
      "elasticloadbalancing:Describe*",
    ]
    resources = ["*"]
  }

  # La única excepción a «el rol no lee S3» (R18, criterio 3.2): escribir el
  # archivo, y leerlo para buscar en él y rehidratar.
  statement {
    sid = "WriteAndReadLogArchive"
    actions = [
      "s3:PutObject",
      "s3:GetObject",
    ]
    resources = ["${aws_s3_bucket.datadog_archive.arn}/*"]
  }

  statement {
    sid       = "ListLogArchive"
    actions   = ["s3:ListBucket"]
    resources = [aws_s3_bucket.datadog_archive.arn]
  }
}

resource "aws_iam_role_policy" "datadog_integration" {
  name   = "datadog-integration"
  role   = aws_iam_role.datadog_integration.id
  policy = data.aws_iam_policy_document.datadog_integration.json
}

locals {
  # Criterio 7.3: los cuatro espacios y nada más. Ni `Nexus` ni `Nexus/Scaling`
  # (además, `collect_custom_metrics = false`), ni `AWS/Usage`.
  integration_namespaces = ["AWS/ECS", "AWS/RDS", "AWS/ApplicationELB", "AWS/ElastiCache"]

  # El `service` de `resource_type_tag_filters`, uno por espacio. Datadog no
  # publica la lista de valores; su propia prueba del proveedor usa `ec2` con
  # `resource_types = ["instance"]`, el prefijo de servicio de los ARN. La API
  # exige `resource_types` (400 sin él, 2026-12-09); `["*"]` es todo el servicio.
  integration_tag_filter_services = ["ecs", "rds", "elasticloadbalancing", "elasticache"]

  # Criterio 7.4: hasta `main`, solo lo que lleva `Environment=staging` (las
  # etiquetas llegan en minúsculas a Datadog). Con prod en la lista, un solo
  # filtro por servicio con los dos entornos unidos por OR: la documentación
  # no dice cómo se combinan dos filtros del mismo servicio, y un AND dejaría
  # la integración sin datos.
  integration_tag_expression = join(" OR ", [for env in var.sending_environments : "environment:${env}"])
}

# **Comprobación de staging (quickstart §2, R15).** Ninguna serie lleva
# `environment:prod`, y se anota qué servicios aceptan su filtro. El
# `tag_filters` antiguo deja de funcionar el 2027-03-17 y solo admitía `rds` y
# `application_elb` de estos cuatro. Si un servicio no admite el filtro (el
# `apply` lo rechaza, o llegan series de prod), su espacio sale de
# `integration_namespaces` hasta `main` (criterio 7.4) y se anota en la spec.
resource "datadog_integration_aws_account" "this" {
  aws_account_id = local.account_id
  aws_partition  = "aws"

  auth_config {
    aws_auth_config_role {
      role_name   = aws_iam_role.datadog_integration.name
      external_id = datadog_integration_aws_external_id.this.id
    }
  }

  aws_regions {
    include_only = [var.region]
  }

  metrics_config {
    enabled                   = true
    collect_custom_metrics    = false
    collect_cloudwatch_alarms = false

    namespace_filters {
      include_only = local.integration_namespaces
    }

    dynamic "resource_type_tag_filters" {
      for_each = local.integration_tag_filter_services

      content {
        service        = resource_type_tag_filters.value
        resource_types = ["*"]
        expression     = local.integration_tag_expression
      }
    }
  }

  # Sin logs por Lambda (los de Aurora van por Firehose) ni trazas de X-Ray.
  logs_config {
    lambda_forwarder {}
  }

  traces_config {
    xray_services {}
  }

  # `extended_collection` vale `true` si no se dice: leería la configuración
  # de cada recurso, que no hace falta para métricas.
  resources_config {
    extended_collection                          = false
    cloud_security_posture_management_collection = false
  }

  # Datadog valida el rol al crear la cuenta: la política tiene que estar ya.
  depends_on = [aws_iam_role_policy.datadog_integration]
}
