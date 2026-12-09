# Las claves de Datadog (research R10; criterios 10.1 y 10.3).
#
# Luis creó los tres secretos a mano en el paso 0, con su valor dentro. Aquí
# entran en Terraform **sin su versión**: `aws_secretsmanager_secret` gestiona
# el nombre, las etiquetas y que un `destroy` no los borre, y nunca toca el
# valor. Rotar una clave es crear una versión nueva en Secrets Manager.
#
# | Secreto                          | Campo        | Lo usa                                       |
# |----------------------------------|--------------|----------------------------------------------|
# | `nexus/staging/datadog`          | `DD_API_KEY` | Tareas de staging (20-services), Firehose    |
# | `nexus/prod/datadog`             | `DD_API_KEY` | Tareas de prod, Firehose, este proveedor     |
# | `nexus/shared/datadog-terraform` | `DD_APP_KEY` | Este proveedor                               |
#
# Si el primer plan quiere cambiar algo más que las etiquetas (una
# `description` que Luis puso al crearlos), se copia aquí lo que tienen: el
# import no debe cambiar nada que no sea de Terraform.

locals {
  datadog_secrets = {
    staging   = "nexus/staging/datadog"
    prod      = "nexus/prod/datadog"
    terraform = "nexus/shared/datadog-terraform"
  }
}

# El import de un secreto va por su ARN, que lleva un sufijo aleatorio: se
# busca por nombre. Leer el secreto (no su versión) no lee su valor.
data "aws_secretsmanager_secret" "datadog" {
  for_each = local.datadog_secrets

  name = each.value
}

import {
  for_each = local.datadog_secrets

  to = aws_secretsmanager_secret.datadog[each.key]
  id = data.aws_secretsmanager_secret.datadog[each.key].arn
}

resource "aws_secretsmanager_secret" "datadog" {
  for_each = local.datadog_secrets

  name = each.value

  lifecycle {
    prevent_destroy = true
  }
}

# ── los valores, solo para quien los usa ─────────────────────────────────
#
# Por nombre y no por el recurso de arriba: si dependieran de él, el primer
# plan (con el import y las etiquetas pendientes) dejaría su lectura para el
# `apply`, y el proveedor de Datadog no tendría claves con las que planificar.

data "aws_secretsmanager_secret_version" "datadog_api_key" {
  secret_id = "nexus/prod/datadog"
}

data "aws_secretsmanager_secret_version" "datadog_app_key" {
  secret_id = "nexus/shared/datadog-terraform"
}

# La clave de cada entorno que manda, para su flujo de Firehose.
data "aws_secretsmanager_secret_version" "datadog_env" {
  for_each = toset(var.sending_environments)

  secret_id = "nexus/${each.key}/datadog"
}
