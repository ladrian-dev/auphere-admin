# El pipeline de Nexus (plan §5; criterios 4.1, 4.2, 4.4 y 8.1).
#
# Las líneas de las imágenes `api` y `worker` llegan con `source:python` y las
# de PgBouncer con `source:pgbouncer` (el enrutador de logs, 20-services). La
# forma de una línea es el contrato de la 096
# (`specs/096-logs-limpios/contracts/log-record.md`):
#
# - `level` pasa a ser el estado de la línea;
# - `version` (el commit de la imagen) pasa además a etiqueta;
# - `error.kind`, `error.message` y `error.stack` (anidados), y `http.method`,
#   `http.route` y `http.status_code` ya se llaman como los atributos estándar
#   de Datadog: no hace falta remapearlos;
# - `tenant_id` y `channel_id` se quedan como atributos, buscables (4.2). Nunca
#   como etiqueta: cada negocio sería una serie más en todo lo que se mida.
#
# **Comprobación de staging (quickstart §4).** La 096 escribe `http.*` como
# claves planas con punto (`"http.route": …`) y `error` como objeto anidado.
# Con el primer envío, `@http.route:\/webhook\/meta*` y
# `@http.status_code:[500 TO 599]` tienen que encontrar líneas, y
# `nexus.http.requests` tiene que salir con `surface` y `status_class`. Si las
# claves con punto no se leen como ruta anidada, se añade aquí, antes de las
# categorías, un `attribute_remapper` por clave hacia su atributo estándar, y
# se anota en la spec.

resource "datadog_logs_custom_pipeline" "nexus" {
  name       = "nexus"
  is_enabled = true

  filter {
    query = "source:(python OR pgbouncer)"
  }

  # PgBouncer escribe texto, no JSON (criterio 4.4):
  #   2026-12-09 10:00:00.123 UTC [1] LOG process up: PgBouncer 1.23.1, …
  # El parser saca su nivel, y una categoría lo traduce al de la 096; el
  # `status_remapper` de abajo hace el resto para las dos fuentes.
  processor {
    pipeline {
      name       = "pgbouncer"
      is_enabled = true

      filter {
        query = "source:pgbouncer"
      }

      processor {
        grok_parser {
          name       = "pgbouncer: nivel y pid"
          is_enabled = true
          source     = "message"
          samples = [
            "2026-12-09 10:00:00.123 UTC [1] LOG process up: PgBouncer 1.23.1, libevent 2.1.12-stable (epoll)",
            "2026-12-09 10:00:01.456 UTC [1] WARNING C-0x55d0: nexus/nexus@10.0.1.12:51234 pooler error: password authentication failed",
          ]

          # `%%{` es `%{` escapado: en HCL, `%{` abre una directiva de plantilla.
          grok {
            support_rules = ""
            match_rules   = <<-EOT
              pgbouncer_line %%{notSpace} %%{notSpace} %%{notSpace} \[%%{integer:pgbouncer.pid}\] %%{word:pgbouncer.level} %%{data}
            EOT
          }
        }
      }

      processor {
        category_processor {
          name       = "pgbouncer: nivel de la 096"
          is_enabled = true
          target     = "level"

          category {
            name = "error"
            filter {
              query = "@pgbouncer.level:(ERROR OR FATAL OR PANIC)"
            }
          }

          category {
            name = "warning"
            filter {
              query = "@pgbouncer.level:WARNING"
            }
          }

          category {
            name = "info"
            filter {
              query = "@pgbouncer.level:LOG"
            }
          }

          category {
            name = "debug"
            filter {
              query = "@pgbouncer.level:(DEBUG OR NOISE)"
            }
          }
        }
      }
    }
  }

  processor {
    status_remapper {
      name       = "estado desde level"
      is_enabled = true
      sources    = ["level"]
    }
  }

  # El servicio lo pone el enrutador (`dd_service`); el remapeo deja escrito
  # de dónde sale, también para una línea que lo traiga dentro.
  processor {
    service_remapper {
      name       = "servicio"
      is_enabled = true
      sources    = ["service"]
    }
  }

  # `version` sigue siendo atributo (la búsqueda `-@version:*` de quickstart
  # §4) y además etiqueta, para cortar por despliegue.
  processor {
    attribute_remapper {
      name                 = "version como etiqueta"
      is_enabled           = true
      source_type          = "attribute"
      sources              = ["version"]
      target               = "version"
      target_type          = "tag"
      preserve_source      = true
      override_on_conflict = false
    }
  }

  # Criterio 8.1 y data-model.md §3.2: la superficie, de la plantilla de ruta.
  # La primera categoría que casa gana; `other` exige que haya ruta, para que
  # las líneas que no son `http.request` no la lleven.
  processor {
    category_processor {
      name       = "superficie http"
      is_enabled = true
      target     = "http.surface"

      category {
        name = "webhook_meta"
        filter {
          query = "@http.route:\\/webhook\\/meta*"
        }
      }

      category {
        name = "webhook_billing"
        filter {
          query = "@http.route:\\/webhook\\/billing*"
        }
      }

      category {
        name = "console"
        filter {
          query = "@http.route:\\/console*"
        }
      }

      category {
        name = "admin"
        filter {
          query = "@http.route:\\/admin*"
        }
      }

      category {
        name = "public_api"
        filter {
          query = "@http.route:(\\/v1* OR \\/v2*)"
        }
      }

      category {
        name = "other"
        filter {
          query = "@http.route:*"
        }
      }
    }
  }

  # El estado, por clase: el código concreto, con la ruta, se mira en los logs.
  processor {
    category_processor {
      name       = "clase de estado http"
      is_enabled = true
      target     = "http.status_class"

      category {
        name = "2xx"
        filter {
          query = "@http.status_code:[200 TO 299]"
        }
      }

      category {
        name = "3xx"
        filter {
          query = "@http.status_code:[300 TO 399]"
        }
      }

      category {
        name = "4xx"
        filter {
          query = "@http.status_code:[400 TO 499]"
        }
      }

      category {
        name = "5xx"
        filter {
          query = "@http.status_code:[500 TO 599]"
        }
      }
    }
  }
}
