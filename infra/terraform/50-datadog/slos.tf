# Spec 101 (requisito 5, research R8): los tres objetivos de servicio, a 30 días,
# por entorno de `monitor_environments`. Ninguno agrupa por negocio (5.3).

locals {
  slo_envs = toset(var.monitor_environments)
  latency  = var.turn_latency_percentiles ? "p95" : "avg"
}

resource "datadog_service_level_objective" "agent_replies" {
  for_each = local.slo_envs

  name        = "El agente contesta · ${each.key}"
  type        = "metric"
  description = "Turnos que acaban con respuesta o con un paso a persona por diseño, frente a todos. Malos: los que fallan por el modelo y los que se rompen. Spec 101."

  query {
    numerator   = "sum:nexus.turns.good{${local.env_tags[each.key].logs_env}}.as_count()"
    denominator = "sum:nexus.turns.good{${local.env_tags[each.key].logs_env}}.as_count() + sum:nexus.turns.bad{${local.env_tags[each.key].logs_env}}.as_count()"
  }

  thresholds {
    timeframe = "30d"
    target    = 99
  }

  timeframe        = "30d"
  target_threshold = 99
  tags             = ["env:${each.key}", "spec:101"]
}

# Solo prod: en staging las métricas de la app duran una semana (099, 11.3).
resource "datadog_service_level_objective" "replies_on_time" {
  for_each = contains(var.monitor_environments, "prod") ? toset(["prod"]) : toset([])

  name        = "Contesta a tiempo · ${each.key}"
  type        = "time_slice"
  description = "Intervalos de 5 minutos en que el turno (${local.latency}) está por debajo de 30 s. La espera en la cola la vigila «Cola de entrada atascada». Spec 101."

  sli_specification {
    time_slice {
      comparator             = "<"
      threshold              = 30000
      query_interval_seconds = 300

      query {
        formula {
          formula_expression = "query1"
        }

        query {
          metric_query {
            name        = "query1"
            data_source = "metrics"
            query       = "${local.latency}:turn_latency_ms{${local.env_tags[each.key].metrics_env}}"
          }
        }
      }
    }
  }

  thresholds {
    timeframe = "30d"
    target    = 95
  }

  timeframe        = "30d"
  target_threshold = 95
  tags             = ["env:${each.key}", "spec:101"]
}

resource "datadog_service_level_objective" "webhooks_respond" {
  for_each = local.slo_envs

  name        = "Los webhooks y la API responden · ${each.key}"
  type        = "metric"
  description = "Peticiones a los webhooks de Meta y de cobros y a la consola que no acaban en 5xx. Spec 101."

  query {
    numerator   = "sum:nexus.http.requests{${local.env_tags[each.key].logs_env} AND (surface:webhook_meta OR surface:webhook_billing OR surface:console) AND NOT status_class:5xx}.as_count()"
    denominator = "sum:nexus.http.requests{${local.env_tags[each.key].logs_env} AND (surface:webhook_meta OR surface:webhook_billing OR surface:console)}.as_count()"
  }

  thresholds {
    timeframe = "30d"
    target    = 99.9
  }

  timeframe        = "30d"
  target_threshold = 99.9
  tags             = ["env:${each.key}", "spec:101"]
}
