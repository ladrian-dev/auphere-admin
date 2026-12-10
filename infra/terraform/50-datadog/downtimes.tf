# Spec 101 (criterio 7.5): staging se aparca de 03:00 a 09:00, hora de Madrid
# (20-services/staging_parking.tf). Sin silencio, los monitores de ausencia
# saltarían cada noche. Media hora más para el arranque y el `worker_dead` que el
# vigilante registra cada mañana; las tareas horarias tardan dos periodos en
# volver a contar (research R6).

locals {
  staging_monitored = contains(var.monitor_environments, "staging")
}

resource "datadog_downtime_schedule" "staging_parked" {
  count = local.staging_monitored ? 1 : 0

  scope   = "*"
  message = "Staging aparcado (03:00–09:00, Madrid) y su arranque. Spec 101."

  monitor_identifier {
    monitor_tags = ["env:staging"]
  }

  recurring_schedule {
    timezone = "Europe/Madrid"

    recurrence {
      start    = "2026-12-11T03:00:00"
      duration = "6h30m"
      rrule    = "FREQ=DAILY;INTERVAL=1"
    }
  }

  display_timezone                 = "Europe/Madrid"
  mute_first_recovery_notification = true
}

resource "datadog_downtime_schedule" "staging_parked_crons" {
  count = local.staging_monitored ? 1 : 0

  scope   = "*"
  message = "Staging aparcado: las tareas horarias vuelven a contar dos periodos después. Spec 101."

  monitor_identifier {
    monitor_tags = ["env:staging", "senal:cron"]
  }

  recurring_schedule {
    timezone = "Europe/Madrid"

    recurrence {
      start    = "2026-12-11T03:00:00"
      duration = "8h30m"
      rrule    = "FREQ=DAILY;INTERVAL=1"
    }
  }

  display_timezone                 = "Europe/Madrid"
  mute_first_recovery_notification = true
}
