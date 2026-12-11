# Las claves de Datadog (research R10; criterios 10.1 y 10.3).
#
# Luis creó los tres secretos a mano en el paso 0, con su valor dentro. Aquí
# entran en Terraform **sin su versión**: `aws_secretsmanager_secret` gestiona
# el nombre, las etiquetas y que un `destroy` no los borre, y nunca toca el
# valor. Rotar una clave es crear una versión nueva en Secrets Manager.
#
# | Secreto                          | Campo        | Lo usa                                       |
# |----------------------------------|--------------|----------------------------------------------|
# | `nexus/staging/datadog`          | `DD_API_KEY` | Tareas de staging (20-services)              |
# | `nexus/prod/datadog`             | `DD_API_KEY` | Tareas de prod, este proveedor               |
# | `nexus/shared/datadog-terraform` | `DD_APP_KEY` | Este proveedor                               |
# | `nexus/<entorno>/datadog-firehose` | `api_key`  | Firehose de Aurora de ese entorno (T036)     |
#
# El de Firehose repite la clave de API del entorno con la forma que pide
# Firehose (`{"api_key": …}`): así la lee él en cada entrega y la clave no pasa
# por Terraform. Rotar la clave de un entorno es cambiar los dos secretos.
# Luis crea el de un entorno antes de que entre en `var.sending_environments`.
#
# Si el primer plan quiere cambiar algo más que las etiquetas (una
# `description` que Luis puso al crearlos), se copia aquí lo que tienen: el
# import no debe cambiar nada que no sea de Terraform.

locals {
  datadog_secrets = merge(
    {
      staging   = "nexus/staging/datadog"
      prod      = "nexus/prod/datadog"
      terraform = "nexus/shared/datadog-terraform"
    },
    { for env in var.sending_environments : "firehose-${env}" => "nexus/${env}/datadog-firehose" },
  )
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

# La descripción y las etiquetas, las que ya tienen: sin ellas, el import las
# borraba y ponía `Environment = shared` también al de prod (2026-12-09).
locals {
  datadog_secret_meta = merge({
    staging = {
      environment = "staging"
      description = "Clave de API de Datadog (DD_API_KEY) de staging, nexus-staging. Se carga a mano; la spec A2 lo importa a Terraform."
    }
    prod = {
      environment = "prod"
      description = "Clave de API de Datadog (DD_API_KEY) de prod, nexus-prod. Se carga a mano; la spec A2 lo importa a Terraform."
    }
    terraform = {
      environment = "shared"
      description = "Clave de aplicacion de Datadog (DD_APP_KEY) de la cuenta de servicio nexus-terraform. Una sola org para staging y prod. Se carga a mano."
    }
    }, { for env in var.sending_environments : "firehose-${env}" => {
      environment = env
      description = "Clave de API de Datadog de ${env} con la forma que pide Firehose ({\"api_key\": ...}). Se carga a mano; la lee Firehose."
  } })
}

resource "aws_secretsmanager_secret" "datadog" {
  for_each = local.datadog_secrets

  name        = each.value
  description = local.datadog_secret_meta[each.key].description

  tags = {
    Environment = local.datadog_secret_meta[each.key].environment
    ManagedBy   = "manual"
  }

  lifecycle {
    prevent_destroy = true
  }
}

# ── los valores, solo para el proveedor ──────────────────────────────────
#
# Efímeros (Terraform 1.10): se leen en cada plan y cada apply, y no quedan en
# el plan ni en el estado (T036, hallazgo de /cso). Por nombre y no por el
# recurso de arriba, para que el primer plan tenga claves con las que hablar
# con Datadog.

ephemeral "aws_secretsmanager_secret_version" "datadog_api_key" {
  secret_id = "nexus/prod/datadog"
}

ephemeral "aws_secretsmanager_secret_version" "datadog_app_key" {
  secret_id = "nexus/shared/datadog-terraform"
}
