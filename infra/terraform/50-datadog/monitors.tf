# Spec 101: los monitores. El catálogo vive en alerts/monitors.json, que leen
# también las pruebas (apps/api/tests/unit/test_101_*.py); aquí solo se
# despliega: una copia por entrada y por entorno de `monitor_environments`.
#
# - Prioridad: P1 = 1, P2 = 2, P3 = 3; los componentes de un compuesto, 4. En
#   staging nunca pasa de P2 (criterio 1.2).
# - Solo un P1 de prod nombra a alguien: al usuario de Datadog del parámetro de
#   SSM (criterio 1.1). Los P2 y P3 se ven sin sonar (1.3).
# - Las etiquetas cambian por fuente (research R2): los logs dicen `env:prod`;
#   las métricas de la app, `env:production`; las de AWS, `environment:prod`.
# - Los monitores de `org` (las series de la org) existen una sola vez.

locals {
  catalog = jsondecode(file("${path.module}/alerts/monitors.json"))

  env_tags = {
    staging = { logs_env = "env:staging", metrics_env = "env:staging", aws_env = "environment:staging", index = "nexus-staging" }
    prod    = { logs_env = "env:prod", metrics_env = "env:production", aws_env = "environment:prod", index = "nexus-prod" }
    org     = { logs_env = "", metrics_env = "", aws_env = "", index = "" }
  }

  monitor_envs = concat(var.monitor_environments, ["org"])

  p1_mention = contains(var.monitor_environments, "prod") ? "\n\n@${nonsensitive(data.aws_ssm_parameter.p1_handle[0].value)}" : ""

  monitors = merge([
    for key, m in local.catalog.monitors : {
      for env in m.envs : "${key}|${env}" => merge(m, {
        key      = key
        env      = env
        priority = env == "staging" ? max(m.priority, 2) : m.priority
        critical = try(m.critical_by_env[env], m.critical)
      })
      if contains(local.monitor_envs, env) && (var.error_tracking_enabled || !try(m.error_tracking, false))
    }
  ]...)

  composites = merge([
    for key, c in local.catalog.composites : {
      for env in c.envs : "${key}|${env}" => merge(c, {
        key      = key
        env      = env
        priority = env == "staging" ? max(c.priority, 2) : c.priority
      })
      if contains(local.monitor_envs, env)
    }
  ]...)
}

resource "datadog_monitor" "catalog" {
  for_each = local.monitors

  name     = "[P${each.value.priority}] ${each.value.name} · ${each.value.env}"
  type     = each.value.type
  priority = tostring(each.value.priority)
  query = templatestring(each.value.query, merge(local.env_tags[each.value.env], {
    critical = each.value.critical
    lat_agg  = var.turn_latency_percentiles ? "p95" : "avg"
  }))

  # Un componente nunca nombra a nadie: avisa su compuesto.
  message = "${each.value.message}${each.value.env == "prod" && each.value.priority == 1 && !try(each.value.component, false) ? local.p1_mention : ""}"

  monitor_thresholds {
    critical = each.value.critical
  }

  # Las métricas de AWS llegan por la integración con unos minutos de retraso.
  evaluation_delay    = try(each.value.aws, false) ? 900 : null
  require_full_window = each.value.type == "query alert" ? false : null
  include_tags        = true
  notify_no_data      = false

  tags = compact([
    "env:${each.value.env}",
    "prioridad:p${each.value.priority}",
    "servicio:${each.value.service}",
    "spec:101",
    try("senal:${each.value.signal}", ""),
    try(each.value.component, false) ? "componente:true" : "",
  ])
}

resource "datadog_monitor" "composite" {
  for_each = local.composites

  name     = "[P${each.value.priority}] ${each.value.name} · ${each.value.env}"
  type     = "composite"
  priority = tostring(each.value.priority)
  query = templatestring(each.value.formula, {
    for k in each.value.components : k => datadog_monitor.catalog["${k}|${each.value.env}"].id
  })

  message = "${each.value.message}${each.value.env == "prod" && each.value.priority == 1 ? local.p1_mention : ""}"

  tags = [
    "env:${each.value.env}",
    "prioridad:p${each.value.priority}",
    "servicio:${each.value.service}",
    "spec:101",
  ]
}
