variable "region" {
  type    = string
  default = "eu-south-2"
}

# Los entornos que mandan a Datadog: los filtros de la integración, los
# archivos y Firehose de Aurora van por entorno de esta lista. Prod entra el día
# del paso a `main`, y solo si se cumple el criterio 11.2 (la 096 en prod,
# Datadog en `compliance/subencargados.md` y el preaviso a los clientes
# vencido). Quitar un entorno apaga sus envíos sin tocar CloudWatch.
variable "sending_environments" {
  description = "Entornos que mandan a Datadog. [\"staging\"] hasta el paso a main."
  type        = list(string)
  default     = ["staging"]

  validation {
    condition = (
      length(var.sending_environments) > 0 &&
      alltrue([for env in var.sending_environments : contains(["staging", "prod"], env)]) &&
      length(distinct(var.sending_environments)) == length(var.sending_environments)
    )
    error_message = "sending_environments es una lista sin repetidos de staging y prod."
  }
}
