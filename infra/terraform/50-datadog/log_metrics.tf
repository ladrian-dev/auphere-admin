# Métricas desde logs (data-model.md §3.2; criterios 8.1–8.3).
#
# Series baratas para los monitores de A3, sin tocar el código. Se calculan
# sobre todo lo que entra, también lo que no se indexa (por cuota o por
# exclusión), y solo con logs de los últimos 20 minutos (R19).
#
# Cada combinación de etiquetas es una serie, y el tope es de 300 en la org
# entera, con los dos entornos (criterio 5.3). Por eso ninguna agrupa por
# negocio, usuario, plantilla de ruta, código de estado, cron, herramienta ni
# modelo (criterio 8.2): eso se mira en los logs. Con los dos entornos suman
# ~91 series (data-model.md §3.3).
#
# Las de prod existen desde el primer `apply` y no tienen datos hasta `main`.
#
# En `group_by`, `@campo` es un atributo de la línea y un nombre sin `@`
# (`env`) es una etiqueta.

# 2 entornos × 6 superficies × 4 clases = 48. La superficie y la clase las pone
# el pipeline (pipeline.tf), a partir de la plantilla de ruta y del estado.
resource "datadog_logs_metric" "http_requests" {
  name = "nexus.http.requests"

  compute {
    aggregation_type = "count"
  }

  filter {
    query = "@event:http.request"
  }

  group_by {
    path     = "env"
    tag_name = "env"
  }

  group_by {
    path     = "@http.surface"
    tag_name = "surface"
  }

  group_by {
    path     = "@http.status_class"
    tag_name = "status_class"
  }
}

# 2 series. Qué cron falló se mira en los logs.
resource "datadog_logs_metric" "cron_failures" {
  name = "nexus.cron.failures"

  compute {
    aggregation_type = "count"
  }

  filter {
    query = "@event:cron.run_complete @outcome:failed"
  }

  group_by {
    path     = "env"
    tag_name = "env"
  }
}

# Solo prod: 4 canales × 5 resultados = 20.
resource "datadog_logs_metric" "inbound_outcomes" {
  name = "nexus.inbound.outcomes"

  compute {
    aggregation_type = "count"
  }

  filter {
    query = "env:prod @event:inbound.outcome"
  }

  group_by {
    path     = "@provider"
    tag_name = "provider"
  }

  group_by {
    path     = "@outcome"
    tag_name = "outcome"
  }
}

# Solo prod: ~8.
resource "datadog_logs_metric" "outbound_outcomes" {
  name = "nexus.outbound.outcomes"

  compute {
    aggregation_type = "count"
  }

  filter {
    query = "env:prod @event:outbound.outcome"
  }

  group_by {
    path     = "@outcome"
    tag_name = "outcome"
  }
}

# Solo prod: 3 proveedores × 3 tipos de fallo = 9.
resource "datadog_logs_metric" "llm_failures" {
  name = "nexus.llm.failures"

  compute {
    aggregation_type = "count"
  }

  filter {
    query = "env:prod @event:llm.call_complete -@outcome:ok"
  }

  group_by {
    path     = "@provider"
    tag_name = "provider"
  }

  group_by {
    path     = "@outcome"
    tag_name = "outcome"
  }
}

# Solo prod: ~4. Qué herramienta falló se mira en los logs.
resource "datadog_logs_metric" "tool_failures" {
  name = "nexus.tool.failures"

  compute {
    aggregation_type = "count"
  }

  filter {
    query = "env:prod @event:tool.call_complete -@outcome:ok"
  }

  group_by {
    path     = "@outcome"
    tag_name = "outcome"
  }
}

# Spec 101 (research R8): los turnos, para «El agente contesta» y Pulso. Una
# línea `pipeline.run.done` por pasada del grafo; un turno roto escribe
# `turn.failed` y no la otra. Solo por entorno: 2 + 2 series (data-model §4).
resource "datadog_logs_metric" "turns_good" {
  name = "nexus.turns.good"

  compute {
    aggregation_type = "count"
  }

  filter {
    query = "@event:pipeline.run.done -@reason:provider_failure"
  }

  group_by {
    path     = "env"
    tag_name = "env"
  }
}

resource "datadog_logs_metric" "turns_bad" {
  name = "nexus.turns.bad"

  compute {
    aggregation_type = "count"
  }

  filter {
    query = "@event:turn.failed OR (@event:pipeline.run.done @reason:provider_failure)"
  }

  group_by {
    path     = "env"
    tag_name = "env"
  }
}
