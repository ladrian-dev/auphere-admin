# El archivo de logs en S3 (data-model.md §2, research R18; criterio 3.2).
#
# Todo lo que se envía se archiva 12 meses, también lo que no se indexa (por
# cuota o por exclusión): es lo que se rehidrata si un incidente necesita más
# que los 7 o 30 días del índice. Un bucket, en eu-south-2, con un prefijo por
# entorno (`env=<entorno>/`).
#
# Escribe y lee el rol de la integración (integration_aws.tf), que no tiene S3
# sobre ningún otro bucket. Ningún rol de tarea ni de despliegue tiene S3 sobre
# este; quien administra la cuenta (Terraform) sí. Sin versionado: lo archivado
# no se reescribe, y la regla de ciclo de vida lo borra entero a los 365 días.

resource "aws_s3_bucket" "datadog_archive" {
  bucket = "nexus-datadog-archive-${local.account_id}"
}

resource "aws_s3_bucket_public_access_block" "archive" {
  bucket = aws_s3_bucket.datadog_archive.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "archive" {
  bucket = aws_s3_bucket.datadog_archive.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "archive" {
  bucket = aws_s3_bucket.datadog_archive.id

  rule {
    id     = "expire-after-a-year"
    status = "Enabled"

    filter {}

    expiration {
      days = 365
    }

    abort_incomplete_multipart_upload {
      days_after_initiation = 7
    }
  }
}

# Solo por TLS: una petición sin cifrar al bucket se rechaza, venga de quien venga.
data "aws_iam_policy_document" "archive_tls_only" {
  statement {
    sid     = "DenyInsecureTransport"
    effect  = "Deny"
    actions = ["s3:*"]
    resources = [
      aws_s3_bucket.datadog_archive.arn,
      "${aws_s3_bucket.datadog_archive.arn}/*",
    ]

    principals {
      type        = "*"
      identifiers = ["*"]
    }

    condition {
      test     = "Bool"
      variable = "aws:SecureTransport"
      values   = ["false"]
    }
  }
}

resource "aws_s3_bucket_policy" "archive" {
  bucket = aws_s3_bucket.datadog_archive.id
  policy = data.aws_iam_policy_document.archive_tls_only.json

  depends_on = [aws_s3_bucket_public_access_block.archive]
}

# Un archivo por entorno que manda. Datadog escribe con el rol de la
# integración, así que la cuenta de AWS tiene que estar dada de alta antes: el
# archivo no se puede aplicar sin la integración (T018 va sin él).
resource "datadog_logs_archive" "env" {
  for_each = toset(var.sending_environments)

  name  = "nexus-${each.key}"
  query = "env:${each.key}"

  # Con las etiquetas (`service`, `env`, `version`), lo rehidratado se busca
  # igual que lo indexado.
  include_tags = true

  s3_archive {
    bucket          = aws_s3_bucket.datadog_archive.bucket
    path            = "env=${each.key}"
    account_id      = local.account_id
    role_name       = aws_iam_role.datadog_integration.name
    encryption_type = "SSE_S3"
  }

  depends_on = [
    datadog_integration_aws_account.this,
    aws_iam_role_policy.datadog_integration,
    aws_s3_bucket_server_side_encryption_configuration.archive,
  ]
}
