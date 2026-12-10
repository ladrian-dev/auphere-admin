# Los logs de Postgres de Aurora a Datadog, por Firehose (research R11 y R14;
# criterio 7.6).
#
# Por entorno de `var.sending_environments`. Aurora escribe en su grupo de
# CloudWatch (`/aws/rds/cluster/nexus-<entorno>-aurora/postgresql`, 1 día, en
# 10-data); un filtro de suscripción lo pasa a Firehose, y Firehose a la
# entrada HTTP de Datadog EU1, que lo etiqueta `source:rds`.
#
# **Puerta (criterio 7.6).** Un entorno entra en la lista solo cuando 10-data
# tiene aplicados en él los tres parámetros de R20: antes, sus logs llevan los
# parámetros de las consultas. Prod, además, con la puerta 11.2.
#
# **Comprobación de staging (quickstart §3).** Ninguna página confirma el
# destino de Datadog para eu-south-2. El flujo de staging tiene que crearse sin
# error, y una consulta lenta de prueba tiene que aparecer en Datadog con
# `source:rds`. Si no se puede (alternativa de R14): se borra este fichero, los
# logs de Aurora no salen, su grupo pasa a 7 días en 10-data y se anota en la
# spec.

locals {
  aurora_log_groups = {
    for env in var.sending_environments : env => "/aws/rds/cluster/nexus-${env}-aurora/postgresql"
  }
}

# ── lo que no se pudo entregar ────────────────────────────────────────────
#
# Firehose deja aquí lo que Datadog rechaza o no recibe a tiempo. Es lo único
# que guarda: una semana basta para ver qué falló y reenviarlo.

resource "aws_s3_bucket" "firehose_backup" {
  bucket = "nexus-datadog-firehose-backup-${local.account_id}"
}

resource "aws_s3_bucket_public_access_block" "firehose_backup" {
  bucket = aws_s3_bucket.firehose_backup.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "firehose_backup" {
  bucket = aws_s3_bucket.firehose_backup.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "firehose_backup" {
  bucket = aws_s3_bucket.firehose_backup.id

  rule {
    id     = "expire-after-a-week"
    status = "Enabled"

    filter {}

    expiration {
      days = 7
    }

    abort_incomplete_multipart_upload {
      days_after_initiation = 1
    }
  }
}

# Los errores de entrega del propio Firehose: donde se ve que Datadog rechaza.
resource "aws_cloudwatch_log_group" "firehose_aurora" {
  for_each = toset(var.sending_environments)

  name              = "/aws/kinesisfirehose/nexus-${each.key}-aurora-to-datadog"
  retention_in_days = 7

  tags = { Environment = each.key }
}

resource "aws_cloudwatch_log_stream" "firehose_aurora" {
  for_each = toset(var.sending_environments)

  name           = "http-endpoint-delivery"
  log_group_name = aws_cloudwatch_log_group.firehose_aurora[each.key].name
}

# ── el rol de Firehose: escribir el respaldo y sus errores ────────────────

data "aws_iam_policy_document" "firehose_assume" {
  statement {
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["firehose.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "sts:ExternalId"
      values   = [local.account_id]
    }
  }
}

resource "aws_iam_role" "firehose_aurora" {
  for_each = toset(var.sending_environments)

  name               = "nexus-${each.key}-aurora-firehose"
  assume_role_policy = data.aws_iam_policy_document.firehose_assume.json

  tags = { Environment = each.key }
}

data "aws_iam_policy_document" "firehose_aurora" {
  for_each = toset(var.sending_environments)

  statement {
    sid = "WriteBackup"
    actions = [
      "s3:AbortMultipartUpload",
      "s3:GetBucketLocation",
      "s3:GetObject",
      "s3:ListBucket",
      "s3:ListBucketMultipartUploads",
      "s3:PutObject",
    ]
    resources = [
      aws_s3_bucket.firehose_backup.arn,
      "${aws_s3_bucket.firehose_backup.arn}/env=${each.key}/*",
    ]
  }

  statement {
    sid       = "ReadDatadogKey"
    actions   = ["secretsmanager:GetSecretValue"]
    resources = [aws_secretsmanager_secret.datadog["firehose-${each.key}"].arn]
  }

  statement {
    sid       = "WriteDeliveryErrors"
    actions   = ["logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.firehose_aurora[each.key].arn}:*"]
  }
}

resource "aws_iam_role_policy" "firehose_aurora" {
  for_each = toset(var.sending_environments)

  name   = "aurora-firehose"
  role   = aws_iam_role.firehose_aurora[each.key].id
  policy = data.aws_iam_policy_document.firehose_aurora[each.key].json
}

# ── el flujo ──────────────────────────────────────────────────────────────

resource "aws_kinesis_firehose_delivery_stream" "aurora" {
  for_each = toset(var.sending_environments)

  name        = "nexus-${each.key}-aurora-to-datadog"
  destination = "http_endpoint"

  server_side_encryption {
    enabled  = true
    key_type = "AWS_OWNED_CMK"
  }

  http_endpoint_configuration {
    name     = "Datadog EU1"
    url      = "https://aws-kinesis-http-intake.logs.datadoghq.eu/v1/input"
    role_arn = aws_iam_role.firehose_aurora[each.key].arn

    # La clave la lee Firehose de su propio secreto en cada entrega (T036): no
    # pasa por Terraform ni queda en el estado. Ver secrets.tf.
    secrets_manager_configuration {
      enabled    = true
      secret_arn = aws_secretsmanager_secret.datadog["firehose-${each.key}"].arn
      role_arn   = aws_iam_role.firehose_aurora[each.key].arn
    }

    # 2 MiB es lo que recomienda Datadog; con 60 s, un lote pequeño no espera
    # más de un minuto.
    buffering_size     = 2
    buffering_interval = 60
    retry_duration     = 300
    s3_backup_mode     = "FailedDataOnly"

    request_configuration {
      # CloudWatch ya manda los registros comprimidos (gzip): Firehose no
      # comprime otra vez.
      content_encoding = "NONE"

      # Sin `env`, las líneas de Aurora no casan con ningún índice
      # (indexes.tf) ni con ningún archivo (archive.tf).
      common_attributes {
        name  = "env"
        value = each.key
      }

      common_attributes {
        name  = "service"
        value = "aurora"
      }
    }

    s3_configuration {
      role_arn            = aws_iam_role.firehose_aurora[each.key].arn
      bucket_arn          = aws_s3_bucket.firehose_backup.arn
      prefix              = "env=${each.key}/"
      error_output_prefix = "env=${each.key}/errors/"
      # Ya vienen en gzip desde CloudWatch.
      compression_format = "UNCOMPRESSED"
      buffering_size     = 5
      buffering_interval = 300
    }

    cloudwatch_logging_options {
      enabled         = true
      log_group_name  = aws_cloudwatch_log_group.firehose_aurora[each.key].name
      log_stream_name = aws_cloudwatch_log_stream.firehose_aurora[each.key].name
    }
  }

  tags = { Environment = each.key }

  depends_on = [aws_iam_role_policy.firehose_aurora]
}

# ── de CloudWatch a Firehose ──────────────────────────────────────────────

data "aws_iam_policy_document" "cloudwatch_to_firehose_assume" {
  statement {
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["logs.${var.region}.amazonaws.com"]
    }

    condition {
      test     = "StringLike"
      variable = "aws:SourceArn"
      values   = ["arn:aws:logs:${var.region}:${local.account_id}:*"]
    }
  }
}

resource "aws_iam_role" "cloudwatch_to_firehose" {
  for_each = toset(var.sending_environments)

  name               = "nexus-${each.key}-aurora-logs-to-firehose"
  assume_role_policy = data.aws_iam_policy_document.cloudwatch_to_firehose_assume.json

  tags = { Environment = each.key }
}

data "aws_iam_policy_document" "cloudwatch_to_firehose" {
  for_each = toset(var.sending_environments)

  statement {
    actions   = ["firehose:PutRecord", "firehose:PutRecordBatch"]
    resources = [aws_kinesis_firehose_delivery_stream.aurora[each.key].arn]
  }
}

resource "aws_iam_role_policy" "cloudwatch_to_firehose" {
  for_each = toset(var.sending_environments)

  name   = "aurora-logs-to-firehose"
  role   = aws_iam_role.cloudwatch_to_firehose[each.key].id
  policy = data.aws_iam_policy_document.cloudwatch_to_firehose[each.key].json
}

# Un grupo admite dos suscripciones; esta es la única del de Aurora.
resource "aws_cloudwatch_log_subscription_filter" "aurora_to_datadog" {
  for_each = toset(var.sending_environments)

  name            = "datadog"
  log_group_name  = local.aurora_log_groups[each.key]
  filter_pattern  = ""
  destination_arn = aws_kinesis_firehose_delivery_stream.aurora[each.key].arn
  role_arn        = aws_iam_role.cloudwatch_to_firehose[each.key].arn

  depends_on = [aws_iam_role_policy.cloudwatch_to_firehose]
}
