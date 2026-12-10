# Spec 101: alertas, objetivos y tableros. El catálogo, en alerts/monitors.json.

variable "monitor_environments" {
  description = <<-EOT
    Entornos con monitores, objetivos y tableros. Empieza en staging; prod entra
    en el paso a `main`, con el criterio 11.2 de la 099 cumplido (spec 101,
    criterio 7.2). Siempre un subconjunto de `sending_environments`.
  EOT
  type        = list(string)
  default     = ["staging"]

  validation {
    condition     = alltrue([for e in var.monitor_environments : contains(["staging", "prod"], e)])
    error_message = "Solo staging y prod."
  }
}

variable "p1_handle_parameter" {
  description = "Parámetro de SSM con el usuario de Datadog al que suenan los P1 de prod (fuera de git, criterio 1.4)."
  type        = string
  default     = "/nexus/shared/datadog-p1-handle"
}

variable "turn_latency_percentiles" {
  description = <<-EOT
    Percentiles en `turn_latency_ms` (research R9): unas 20 series más. Sin
    ellos, «Respuesta más lenta» y «Contesta a tiempo» usan la media. Se decide
    con la medida de CE-004 de la 099.
  EOT
  type        = bool
  default     = false
}

variable "error_tracking_enabled" {
  description = "Error Tracking sobre logs activado en la org (research R7). Lo activa Luis; hasta entonces no se crea «Error nuevo»."
  type        = bool
  default     = false
}

# Solo se lee cuando prod tiene monitores: staging nunca nombra a nadie.
data "aws_ssm_parameter" "p1_handle" {
  count = contains(var.monitor_environments, "prod") ? 1 : 0
  name  = var.p1_handle_parameter
}
