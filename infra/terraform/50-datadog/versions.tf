# Datadog (spec 099, A2 de ADR-051): lo que vive en la org de Datadog (índices,
# pipeline, escáner, métricas desde logs, archivo) y lo que Datadog necesita en
# la cuenta de AWS (rol de la integración, bucket del archivo, Firehose de
# Aurora y los secretos de sus claves).
#
# **Un solo workspace, `shared`** (research R9). La org de Datadog y la cuenta
# de AWS son una para staging y prod: con un workspace por entorno, el secreto
# compartido y la integración vivirían en dos estados a la vez, y el que
# aplicase segundo pelearía con el primero. Lo que va por entorno sale de
# `var.sending_environments`, que es `["staging"]` hasta el paso a `main`.
#
# Proveedor `DataDog/datadog` (research R21): licencia MPL-2.0 (el `LICENSE`
# de github.com/DataDog/terraform-provider-datadog empieza «Mozilla Public
# License Version 2.0»). Es una herramienta que corre en la máquina de quien
# aplica y no se distribuye con el producto (constitución §VIII).

terraform {
  required_version = ">= 1.9"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = ">= 5.70, < 7.0"
    }
    datadog = {
      source  = "DataDog/datadog"
      version = "~> 4.32"
    }
  }

  backend "s3" {
    key = "nexus/50-datadog.tfstate"
  }
}

provider "aws" {
  region = var.region

  default_tags {
    tags = {
      Project     = "nexus"
      ManagedBy   = "terraform"
      Stack       = "50-datadog"
      Environment = terraform.workspace
    }
  }
}

# EU1 (Alemania). Las claves salen de Secrets Manager (secrets.tf): nadie las
# lee ni las teclea, y quedan en el estado, que ya guarda otros secretos en un
# bucket cifrado y privado (R10). La de API es la de prod porque la org es una.
provider "datadog" {
  api_url = "https://api.datadoghq.eu/"
  api_key = jsondecode(data.aws_secretsmanager_secret_version.datadog_api_key.secret_string)["DD_API_KEY"]
  app_key = jsondecode(data.aws_secretsmanager_secret_version.datadog_app_key.secret_string)["DD_APP_KEY"]
}

# Avisa en el plan; las precondiciones de `aws_iam_role.datadog_integration` y
# `datadog_logs_index.staging` impiden aplicar desde otro workspace.
check "workspace_is_shared" {
  assert {
    condition     = terraform.workspace == "shared"
    error_message = "Este stack tiene un solo workspace: terraform workspace select shared."
  }
}

data "aws_caller_identity" "current" {}

locals {
  account_id = data.aws_caller_identity.current.account_id

  workspace_error = "Workspace '${terraform.workspace}': este stack solo se aplica desde shared (terraform workspace select shared)."
}
