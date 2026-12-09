# Task definitions (WP-24). Dos imágenes, cuatro servicios: runner /
# scheduler / egress son ``nexus-worker`` con command distinto — el mismo
# patrón que infra/railway/*.toml. Cada task lleva un sidecar ADOT que
# recibe OTLP de la app y lo exporta a CloudWatch EMF (namespace ``Nexus``),
# que es de donde leen las políticas de autoescalado y las alarmas.

locals {
  sizing = {
    staging = {
      # "Lite" de verdad (2026-08-12), dimensionado con la utilización REAL
      # de 3 días medida en Container Insights, no a ojo:
      #
      #   servicio   CPU máx/asignada   MEM máx/asignada
      #   api            512 / 512         379 / 1024
      #   runner         511 / 512         341 / 1024
      #   scheduler      256 / 256         305 / 512
      #   egress         257 / 256         306 / 512
      #   metering       190 / 256         301 / 512
      #
      # La CPU máxima toca el techo en los picos de arranque, pero la
      # MEDIA va entre el 1% y el 4%. Así que se recorta CPU —que a
      # 0,0466 $/vCPU-h es ~9 veces más cara por unidad que la memoria a
      # 0,0051 $/GB-h— y se CONSERVA la memoria de api y runner: sus picos
      # reales (379 y 341 MiB) dejarían sólo un 30% de holgura sobre 512,
      # y quedarse corto de memoria no degrada, mata el contenedor.
      #
      # Contrapartida asumida: con 0,25 vCPU los arranques y los picos van
      # más lentos, así que staging deja de ser un instrumento válido para
      # medir el p95 del ack. Esa medición se muda a prod (decisión de
      # Luis del 2026-08-12 al mover allí el reloj de la Fase 1).
      cpu    = { api = 256, runner = 256, scheduler = 256, egress = 256, metering = 256 }
      memory = { api = 1024, runner = 1024, scheduler = 512, egress = 512, metering = 512 }
    }
    prod = {
      # Redimensionado el 2026-08-12: prod arranca con el tamaño que pide
      # el volumen de HOY y crece con el autoescalado de WP-24, que ya
      # está puesto. La api conserva 512/1024 porque es la que recibe los
      # webhooks de Meta y su p95 es un SLI; el resto baja al mínimo de
      # staging. Subirlo es cambiar un número aquí.
      cpu    = { api = 512, runner = 512, scheduler = 256, egress = 256, metering = 256 }
      memory = { api = 1024, runner = 1024, scheduler = 512, egress = 512, metering = 512 }
    }
  }

  cfg = local.sizing[local.env]

  # staging arranca con NEXUS_ENVIRONMENT=staging: el guard de secretos de
  # config.py solo fuerza en "production", y así los logs/Langfuse quedan
  # etiquetados con el entorno real.
  nexus_environment = terraform.workspace == "prod" ? "production" : "staging"

  images = {
    api       = "${local.ecr_base}/nexus-api:${var.image_tag}"
    runner    = "${local.ecr_base}/nexus-worker:${var.image_tag}"
    scheduler = "${local.ecr_base}/nexus-worker:${var.image_tag}"
    egress    = "${local.ecr_base}/nexus-worker:${var.image_tag}"
    metering  = "${local.ecr_base}/nexus-worker:${var.image_tag}"
  }

  # (los command de runner/scheduler/egress van inline en
  # ``container_definitions`` más abajo — un ternario sobre objetos con
  # atributos distintos no tipa en Terraform)

  common_env_base = [
    { name = "NEXUS_ENVIRONMENT", value = local.nexus_environment },
    # WP-15: NEXUS_DATABASE_URL atraviesa PgBouncer en modo transaction —
    # sin prepared statements compartidos. Inofensivo si la URL fuera
    # directa (solo pierde el cache de statements).
    { name = "NEXUS_DB_TRANSACTION_POOLING", value = "true" },
    { name = "NEXUS_OTEL_ENABLED", value = "true" },
    { name = "OTEL_EXPORTER_OTLP_ENDPOINT", value = "http://127.0.0.1:4318" },
    # Trazas apagadas (2026-11-11). Nadie las consulta y el 98 % eran spans
    # raíz sueltos de SELECT y Valkey de los procesos de fondo: 214 k trazas
    # al día y ~31 USD/mes de X-Ray sin que nadie las leyera. La regla de
    # muestreo de X-Ray (`nexus-base`, 30-observability) no servía: el SDK no
    # la consulta y, sin esta variable, usa `parentbased_always_on`.
    # Las métricas (turn_latency_ms, colas, p95, autoescalado) no dependen de
    # esto: se registran aparte y viajan por el pipeline `metrics`.
    # Volver a encenderlas es borrar esta línea y aplicar.
    { name = "OTEL_TRACES_SAMPLER", value = "always_off" },
    # Los dos ajustes que hacen MEDIBLES en CloudWatch los SLI del plan.
    # Por defecto el SDK exporta acumulativo y con histogramas de buckets
    # explícitos, y así:
    #   - acumulativo → cada minuto se re-publica el agregado desde el
    #     arranque del proceso, de modo que el Maximum de la métrica no
    #     decae nunca y no dice nada del minuto que se está mirando;
    #   - buckets explícitos → el exportador EMF los manda como
    #     StatisticSet (min/max/sum/count) y CloudWatch NO puede calcular
    #     percentiles sobre eso: p95 sale vacío.
    # Delta + histograma exponencial base-2 hacen que EMF publique
    # Values/Counts por intervalo, que es lo que CloudWatch necesita para
    # p95. Comprobado el 2026-08-09: antes de esto, `webhook_ack_ms` p95
    # devolvía None y el máximo era el mismo valor en todos los periodos.
    { name = "OTEL_EXPORTER_OTLP_METRICS_TEMPORALITY_PREFERENCE", value = "delta" },
    {
      name  = "OTEL_EXPORTER_OTLP_METRICS_DEFAULT_HISTOGRAM_AGGREGATION"
      value = "base2_exponential_bucket_histogram"
    },
    { name = "NEXUS_LANGFUSE_ENVIRONMENT", value = local.nexus_environment },
    # Spec 065 (T001, T091): LiteLLM con el mapa de modelos que viaja en la imagen, más las
    # entradas de los seis modelos que registra ``nexus_api.core.litellm_map``. Sin esto,
    # cada arranque descargaba el mapa de internet y el mismo código se comportaba distinto
    # según el día. Los ``__init__`` de la API y del worker ya lo fijan con ``setdefault``;
    # esto lo deja escrito en la taskdef.
    { name = "LITELLM_LOCAL_MODEL_COST_MAP", value = "True" },
    # /health/workers en la API espera exactamente estos servicios (WP-07).
    { name = "NEXUS_EXPECTED_WORKER_SERVICES", value = "nexus-runner,nexus-scheduler,nexus-egress" },
    # En Fargate no hay access keys: las credenciales de S3 vienen del task
    # role y boto3 las resuelve por su cadena por defecto. Sin este flag el
    # gate ``media_s3_enabled`` exigía claves explícitas y la media se
    # guardaba en memoria en vez de en S3, sin un solo error.
    { name = "NEXUS_MEDIA_S3_USE_DEFAULT_CREDENTIALS", value = "true" },
    # El alta autónoma de partners (spec 006). Encenderla abre una escritura
    # **sin sesión** que crea un ``partner``, la raíz de la que cuelga todo lo
    # demás. Por eso el defecto del código es ``False`` y por eso vive aquí, en
    # un diff, y no en la edición silenciosa de un secreto.
    #
    # **Tiene que coincidir con ``NEXUS_SIGNUP_ENABLED`` de la consola en
    # Vercel**, y el desajuste NO es simétrico: consola encendida con API
    # apagada da un 503 al enviar el formulario, que es peor que no existir;
    # API encendida con consola apagada sólo significa que no se enseña el
    # formulario. Si hay que desincronizarlas un rato, que sea en ese orden.
    #
    # Encendida en staging y en prod el 2026-09-14, después de verificar el
    # recorrido completo en staging: alta → correo entregado desde
    # ``no-reply@auphere.com`` → nombrar empresa → dentro como propietario en
    # plan gratuito, sin que nadie ejecutara nada (T053, CE-001).
    { name = "NEXUS_SIGNUP_ENABLED", value = "true" },
    # Instagram y Messenger para todos los partners (spec 049, requisito 5.5).
    # Meta aprobó los permisos el 2026-11-19 (solicitud del 2026-11-03). Sin
    # la bandera solo los ven los partners con el canal en
    # ``partners.beta_channels``. Va aquí, en un diff, como el alta autónoma:
    # abre una superficie a todos los partners de golpe. La API la lee para
    # la consola y el panel; el resto de servicios, sin efecto.
    { name = "NEXUS_META_SOCIAL_GENERAL_AVAILABILITY", value = "true" },
    # Human Agent aprobado en la misma solicitud: una persona del equipo
    # puede responder en Instagram y Messenger hasta 7 días después del
    # último mensaje del contacto, con la etiqueta HUMAN_AGENT. El agente
    # sigue con 24 horas. La lee la API (bandeja) y el worker que envía
    # (``streams/outbound.py``): por eso va en el entorno común. Sin ella, Meta recibe
    # 24 horas y la bandeja cierra el compositor a las 24 horas (INC-59).
    { name = "NEXUS_META_HUMAN_AGENT_APPROVED", value = "true" },
  ]

  # Solo con ``llm_via_proxy``: staging y prod van directos al proveedor
  # (enmienda de ADR-036, 2026-11-03). Hay que quitar las dos variables a la
  # vez: sin la bandera pero con la URL, un partner con clave saldría por el
  # proxy y otro sin clave, directo. El hostname es el Cloud Map de litellm.tf,
  # no un ALB.
  #
  # ``NEXUS_LLM_PROXY_REQUIRED`` (ADR-036) va aquí y NO en el secreto de
  # aplicación a propósito: no es una credencial, y ``app_secret_keys`` es
  # una lista compartida por los dos workspaces — añadirla ahí obligaría a
  # crearla también en ``nexus/prod/app`` o ECS abortaría el arranque de
  # producción por un ``valueFrom`` que no resuelve. El defecto del código es
  # ``False``, que es ir al vendor directo.
  common_env = concat(
    local.common_env_base,
    local.llm_via_proxy ? [
      { name = "LITELLM_PROXY_API_BASE", value = "http://litellm.nexus-staging.internal:4000" },
      { name = "NEXUS_LLM_PROXY_REQUIRED", value = "true" },
    ] : [],
    # Spec 099 (5.4): las métricas de la app, directas a Datadog EU1. Solo
    # durante la verificación de staging (criterio 11.3) y en prod tras main.
    var.datadog_app_metrics ? [{ name = "NEXUS_DATADOG_METRICS", value = "true" }] : [],
  )

  secrets = concat(
    [
      for key in concat(var.app_secret_keys, var.push_secret_keys) : {
        name      = key
        valueFrom = "${local.data.app_secret_arn}:${key}::"
      }
    ],
    # Spec 096: la clave del seudónimo de los logs. Secreto propio y en texto
    # plano: el valueFrom es el secreto entero, sin clave JSON detrás.
    [
      {
        name      = "NEXUS_LOG_PSEUDONYM_KEY"
        valueFrom = data.aws_secretsmanager_secret.log_pseudonym.arn
      },
    ],
    # Spec 099 (10.1): la clave de Datadog, solo con las métricas encendidas.
    var.datadog_app_metrics ? [{ name = "NEXUS_DATADOG_API_KEY", valueFrom = "${data.aws_secretsmanager_secret.datadog.arn}:DD_API_KEY::" }] : [],
  )

  # Mapping VK: solo api/runner y solo con ``llm_via_proxy``. El JSON entero del
  # secreto (no una clave dentro). Prod y el resto de servicios no lo ven.
  partner_keys_secret = local.llm_via_proxy ? [
    {
      name      = "LITELLM_PROXY_VIRTUAL_KEYS"
      valueFrom = aws_secretsmanager_secret.litellm_partner_keys[0].arn
    },
  ] : []

  # OTLP → EMF. dimension_rollup NoDimensionRollup: queremos exactamente
  # las series con dimensión ``stream`` que usan autoescalado y alarmas,
  # no el producto cartesiano de rollups.
  #
  # ``metric_declarations`` NO es opcional aquí, es el contrato: sin ellas
  # el exportador añade por su cuenta una dimensión ``OTelLib`` a TODAS las
  # series. En CloudWatch la identidad de una métrica es su conjunto EXACTO
  # de dimensiones, así que una política que pide ``{stream}`` no encuentra
  # una serie publicada como ``{stream, OTelLib}``: el autoescalado del
  # runner y la alarma de cola llevaban desde el primer despliegue mirando
  # a una métrica sin datos (y la alarma, con ``notBreaching``, sin poder
  # dispararse jamás). Verificado con ``list-metrics`` el 2026-08-09.
  #
  # Cada entrada declara el conjunto de dimensiones EXPORTADO — y solo se
  # exporta lo declarado, lo que además evita pagar por series que nadie
  # consulta. Fuera va deliberadamente ``tenant``: a escala de plataforma
  # es una serie por cliente y por métrica; ese corte es trabajo del WP de
  # Grafana/Langfuse self-hosted (D8), no de CloudWatch.
  adot_config = yamlencode({
    receivers = {
      otlp = {
        protocols = {
          grpc = { endpoint = "127.0.0.1:4317" }
          http = { endpoint = "127.0.0.1:4318" }
        }
      }
    }
    processors = {
      batch = {}
    }
    exporters = {
      awsemf = {
        namespace                        = "Nexus"
        region                           = var.region
        log_group_name                   = "/nexus/${terraform.workspace}/emf"
        dimension_rollup_option          = "NoDimensionRollup"
        resource_to_telemetry_conversion = { enabled = false }

        metric_declarations = [
          # Sin dimensiones: los SLI agregados del plan y el gauge del que
          # autoescala egress (su política declara la métrica sin
          # dimensiones — ver autoscaling.tf).
          {
            dimensions = [[]]
            metric_name_selectors = [
              "turn_latency_ms",
              "turn_errors_total",
              "llm_call_ms",
              "outbound_pending_messages",
              "outbound_oldest_pending_seconds",
            ]
          },
          # Cola de entrada por tier (WP-10): autoescalado del runner y
          # alarma de cola envejecida.
          {
            dimensions            = [["stream"]]
            metric_name_selectors = ["queue_lag_entries", "queue_oldest_pending_seconds"]
          },
          {
            dimensions            = [["provider"]]
            metric_name_selectors = ["webhook_ack_ms", "outbound_delivery_ms"]
          },
          # Dónde falla un turno, y por qué rebota Meta.
          {
            dimensions            = [["stage"]]
            metric_name_selectors = ["turn_errors_total"]
          },
          {
            dimensions            = [["code"]]
            metric_name_selectors = ["meta_send_failures_total"]
          },
          # ``type`` es lo que hace derivable el ratio de cache read.
          {
            dimensions            = [["type"], ["model"]]
            metric_name_selectors = ["llm_tokens_total"]
          },
          {
            dimensions            = [["pool.name", "state"]]
            metric_name_selectors = ["db.client.connections.usage"]
          },
        ]
      }
      awsxray = {
        region = var.region
      }
    }
    service = {
      pipelines = {
        metrics = {
          receivers  = ["otlp"]
          processors = ["batch"]
          exporters  = ["awsemf"]
        }
        # Sin este pipeline los spans OTLP de la app reciben 404 del
        # collector (visto en el primer despliegue). Se queda aunque las
        # trazas estén apagadas (OTEL_TRACES_SAMPLER=always_off, arriba):
        # así volver a encenderlas es cambiar una sola variable.
        traces = {
          receivers  = ["otlp"]
          processors = ["batch"]
          exporters  = ["awsxray"]
        }
      }
    }
  })

  app_base = {
    for svc in local.services : svc => {
      name        = svc
      image       = local.images[svc]
      essential   = true
      environment = local.common_env
      secrets     = concat(local.secrets, contains(["api", "runner"], svc) ? local.partner_keys_secret : [])
      # Spec 099: ``awslogs``, o el enrutador con ``log_router_enabled``.
      logConfiguration = local.log_configuration[svc]
    }
  }

  adot_sidecar = {
    for svc in local.services : svc => {
      name      = "adot"
      image     = var.adot_image
      essential = false # si el collector cae, el servicio sigue; solo se pierden métricas
      environment = [
        { name = "AOT_CONFIG_CONTENT", value = local.adot_config },
      ]
      logConfiguration = {
        logDriver = "awslogs"
        options = {
          "awslogs-group"         = aws_cloudwatch_log_group.service[svc].name
          "awslogs-region"        = var.region
          "awslogs-stream-prefix" = "adot"
        }
      }
    }
  }

  # Mapa literal por servicio (no ternarios sobre objetos heterogéneos:
  # Terraform exige tipos consistentes en ambas ramas de un condicional).
  container_definitions = {
    api = concat([
      merge(local.app_base["api"], {
        # ARN only (not the master). API GetSecretValue via task role.
        # Only with ``llm_via_proxy``; runner / Next / app secret never get this.
        environment = concat(
          local.common_env,
          local.llm_via_proxy ? [
            {
              name  = "LITELLM_ADMIN_SECRET_ARN"
              value = aws_secretsmanager_secret.litellm_admin[0].arn
            },
          ] : [],
          # Spec 076: los clientes que ven «Resultados en anuncios» en la página
          # de su número. Solo lo lee la API (la consola); la cola y el envío
          # miran la medición de cada número. Vacío, la taskdef no cambia.
          var.ad_measurement_tenants != "" ? [
            { name = "NEXUS_AD_MEASUREMENT_TENANTS", value = var.ad_measurement_tenants },
          ] : [],
        )
        portMappings = [{ containerPort = 8000, protocol = "tcp" }]
        healthCheck = {
          command     = ["CMD-SHELL", "curl --silent --fail http://127.0.0.1:8000/health/live || exit 1"]
          interval    = 30
          timeout     = 5
          retries     = 3
          startPeriod = 20
        }
      }),
      local.adot_sidecar["api"],
    ], local.log_router_containers["api"])
    runner = concat([
      merge(local.app_base["runner"], {
        command = ["nexus-runner"]
        # Spec 047 (T203): el navegador de respaldo. Listas vacías salvo con
        # ``renderer_enabled`` (renderer.tf), así que apagado no cambia nada.
        environment = concat(
          local.app_base["runner"].environment,
          local.renderer_runner_environment,
          # Spec 099 (historia 4): publica la antigüedad de la cola en
          # ``Nexus/Scaling``, para su autoescalado (scaling_metrics.tf).
          [{ name = "NEXUS_SCALING_METRICS", value = "true" }],
        )
        secrets = concat(local.app_base["runner"].secrets, local.renderer_runner_secrets)
      }),
      local.adot_sidecar["runner"],
    ], local.log_router_containers["runner"])
    scheduler = concat([
      merge(local.app_base["scheduler"], { command = ["nexus-scheduler"] }),
      local.adot_sidecar["scheduler"],
    ], local.log_router_containers["scheduler"])
    egress = concat([
      merge(local.app_base["egress"], {
        command = ["nexus-egress"]
        # Spec 099 (historia 4): publica la cola de salida en ``Nexus/Scaling``.
        environment = concat(
          local.app_base["egress"].environment,
          [{ name = "NEXUS_SCALING_METRICS", value = "true" }],
        )
      }),
      local.adot_sidecar["egress"],
    ], local.log_router_containers["egress"])
    # WP-18: ingesta de consumo. Servicio propio y no una tarea del runner
    # porque escribe en una tabla de FACTURACIÓN: no debe competir por los
    # slots del turno ni caerse con él.
    metering = concat([
      merge(local.app_base["metering"], { command = ["nexus-metering"] }),
      local.adot_sidecar["metering"],
    ], local.log_router_containers["metering"])
  }
}

resource "aws_cloudwatch_log_group" "service" {
  for_each = toset(local.services)

  name              = "/nexus/${terraform.workspace}/${each.key}"
  retention_in_days = terraform.workspace == "prod" ? 90 : 30
}

# El collector escribe aquí el EMF del que CloudWatch extrae las métricas.
# Lo creaba el propio collector, y por tanto SIN retención: a volumen de
# producción (un evento EMF por exportación y por serie) es el log group
# más caro de todos, y lo que se guarda ahí ya está en las métricas.
# Una semana basta para depurar una serie rara.
resource "aws_cloudwatch_log_group" "emf" {
  name              = "/nexus/${terraform.workspace}/emf"
  retention_in_days = 7
}

resource "aws_ecs_task_definition" "service" {
  for_each = toset(local.services)

  family                   = "${local.name}-${each.key}"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = local.cfg.cpu[each.key]
  memory                   = local.cfg.memory[each.key]
  execution_role_arn = (
    terraform.workspace == "staging" && contains(["api", "runner"], each.key)
    ? aws_iam_role.execution_proxy[0].arn
    : aws_iam_role.execution.arn
  )
  task_role_arn = aws_iam_role.task[each.key].arn

  container_definitions = jsonencode(local.container_definitions[each.key])

  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "X86_64"
  }
}
