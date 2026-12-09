# Índices de logs (data-model.md §2; criterios 3.1, 3.3 y 3.4).
#
# Uno por entorno, con su retención y una cuota diaria de eventos. Prod
# escribe unas 17.000 líneas al día tras la 096 (ritmo del 2026-12-08), y
# staging menos: la cuota es unas 9 veces el volumen, deja margen para un pico
# real y corta un bucle de errores antes de que se coma el mes. El techo de
# ADR-051 (120 US$) aguanta prod a cuota llena durante 30 días.
#
# Lo que pasa de la cuota deja de indexarse, pero se sigue archivando
# (archive.tf) y sigue contando para las métricas desde logs (log_metrics.tf).
# Ojo: un monitor de logs de A3 no ve lo que no se indexa.
#
# Exclusiones: ninguna al principio, porque la 096 ya quitó el ruido. Si una
# semana de datos señala una fuente de bajo valor, se añade un
# `exclusion_filter` con su porqué en un comentario (criterio 3.4).
#
# Retención de 7 días (R19): Datadog admite 3, 7, 15, 30, 45 y 60 si la org
# tiene activada la retención fuera de contrato. Si el `apply` la rechaza, la
# activa el administrador de la org (Luis) y se vuelve a aplicar.
#
# Los dos índices existen desde el primer `apply`, aunque prod no mande nada
# hasta `main`: así su retención y su cuota ya están fijadas ese día.

resource "datadog_logs_index" "prod" {
  name = "nexus-prod"

  filter {
    query = "env:prod"
  }

  # 15 días, la retención del contrato: Datadog rechaza 30 y 7 («Out of
  # contract retentions», 2026-12-09) y Luis eligió no pagarlas aparte.
  retention_days = 15
  daily_limit    = 150000
}

resource "datadog_logs_index" "staging" {
  name = "nexus-staging"

  filter {
    query = "env:staging"
  }

  retention_days = 15
  daily_limit    = 50000

  lifecycle {
    precondition {
      condition     = terraform.workspace == "shared"
      error_message = local.workspace_error
    }
  }
}

# Una línea entra en el primer índice cuyo filtro casa. La org trae un índice
# `main` que lo casa todo (`*`), y nada garantiza que un índice nuevo quede
# delante de él: sin este orden, `main` podría quedarse con todo, con su
# retención y sin cuota. Los demás índices de la org siguen detrás, en el orden
# que tenían.
data "datadog_logs_indexes_order" "current" {}

resource "datadog_logs_index_order" "nexus" {
  name = "nexus"
  indexes = distinct(concat(
    [datadog_logs_index.prod.name, datadog_logs_index.staging.name],
    data.datadog_logs_indexes_order.current.index_names,
  ))
}
