# WP-15 — PgBouncer en modo transaction delante de Aurora.
#
# Por qué PgBouncer y no RDS Proxy: mismo modelo de multiplexado, pero RDS
# Proxy factura por ACU del cluster (mínimo 8 ACU ≈ 88 USD/mes incluso en
# staging) mientras una task Fargate de 256/512 cuesta ~9 USD/mes; y el
# plan (WP-15) ya fijó PgBouncer con el código de la app preparado para
# ello (set_config transaccional + connect_args sin prepared statements).
#
# La app llega por Cloud Map: ``pgbouncer.nexus-<ws>.internal:5432``.
# Alembic y el checkpointer de LangGraph NO pasan por aquí — usan
# NEXUS_DATABASE_URL_DIRECT (conexiones de sesión).
#
# La imagen es el espejo en ECR de edoburu/pgbouncer (ver bootstrap) — la
# config sale de DATABASE_URL (el secreto de app) + envs PGBOUNCER_*.

variable "pgbouncer_image_tag" {
  type    = string
  default = "v1.24.1-p1"
}

locals {
  pgbouncer_sizing = {
    staging = {
      count             = 1
      default_pool_size = 20
      max_client_conn   = 500
    }
    prod = {
      # 1 réplica al crear el entorno (2026-08-12). Con 2 el pool era
      # 2 x 50 = 100 conexiones de servidor; con 1 son 50, que sigue muy
      # por debajo del max_connections de Aurora y sobra para el volumen
      # de hoy. La contrapartida honesta: PgBouncer pasa a ser un punto
      # único de fallo en el camino a la base. Subir a 2 es un apply.
      count             = 1
      default_pool_size = 50
      max_client_conn   = 2000
    }
  }

  pgbouncer = local.pgbouncer_sizing[local.env]
}

# ── Cloud Map (DNS privado del VPC) ────────────────────────────────────

resource "aws_service_discovery_private_dns_namespace" "internal" {
  name        = "nexus-${terraform.workspace}.internal"
  description = "Descubrimiento interno Nexus ${terraform.workspace}"
  vpc         = local.network.vpc_id
}

resource "aws_service_discovery_service" "pgbouncer" {
  name = "pgbouncer"

  dns_config {
    namespace_id   = aws_service_discovery_private_dns_namespace.internal.id
    routing_policy = "MULTIVALUE"

    dns_records {
      ttl  = 10
      type = "A"
    }
  }

  health_check_custom_config {
    failure_threshold = 1
  }
}

# ── Task definition + servicio ─────────────────────────────────────────

resource "aws_cloudwatch_log_group" "pgbouncer" {
  name              = "/nexus/${terraform.workspace}/pgbouncer"
  retention_in_days = terraform.workspace == "prod" ? 90 : 30
}

resource "aws_ecs_task_definition" "pgbouncer" {
  family                   = "${local.name}-pgbouncer"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = 256
  memory                   = 512
  execution_role_arn       = aws_iam_role.execution.arn
  # Spec 099: el rol solo hace falta con el enrutador (log_router.tf); apagado,
  # la definición de tarea no cambia y PgBouncer no se reinicia.
  task_role_arn = var.log_router_enabled ? aws_iam_role.pgbouncer_task.arn : null

  container_definitions = jsonencode(concat([
    {
      name         = "pgbouncer"
      image        = "${local.ecr_base}/nexus-pgbouncer:${var.pgbouncer_image_tag}"
      essential    = true
      portMappings = [{ containerPort = 5432, protocol = "tcp" }]
      environment = [
        { name = "POOL_MODE", value = "transaction" },
        { name = "MAX_CLIENT_CONN", value = tostring(local.pgbouncer.max_client_conn) },
        { name = "DEFAULT_POOL_SIZE", value = tostring(local.pgbouncer.default_pool_size) },
        # Spec 096 (requisito 6): ni una línea por conexión ni las
        # estadísticas de cada minuto. LOG_POOLER_ERRORS se queda como viene:
        # los fallos de login tienen que seguir viéndose.
        { name = "LOG_CONNECTIONS", value = "0" },
        { name = "LOG_DISCONNECTIONS", value = "0" },
        { name = "LOG_STATS", value = "0" },
        # plain A PROPÓSITO (iteración 3 — el historial completo está en el
        # session log del 2026-08-09):
        #   scram-sha-256 → la userlist que genera la imagen es md5 → SASL
        #     failed en el tramo cliente→pooler.
        #   md5 → clientes entran, pero el pooler→Aurora no puede negociar
        #     SCRAM desde un hash md5 ("cannot do SCRAM authentication:
        #     wrong password type").
        #   plain → userlist en claro: clientes autentican y el pooler
        #     negocia SCRAM con Aurora. El tramo va por subred privada con
        #     SG que solo admite a los servicios. Endurecer (auth_query /
        #     verifier SCRAM) queda para WP-27.
        { name = "AUTH_TYPE", value = "plain" },
        # Config por variables sueltas, NO por DATABASE_URL: las URLs del
        # secreto de app llevan la password percent-encodeada y la imagen
        # hashea la string cruda → los clientes (que mandan la password
        # decodificada) fallaban el login md5. La password CRUDA vive en
        # el secreto que gestiona RDS y llega por valueFrom abajo.
        { name = "DB_HOST", value = local.data.aurora_cluster_endpoint },
        { name = "DB_PORT", value = "5432" },
        { name = "DB_USER", value = "nexus" },
        { name = "DB_NAME", value = "nexus" },
        # Los admin listados pueden ejecutar SHOW POOLS etc. vía psql.
        { name = "ADMIN_USERS", value = "nexus" },
      ]
      secrets = [
        { name = "DB_PASSWORD", valueFrom = "${local.data.aurora_master_secret_arn}:password::" }
      ]
      logConfiguration = local.log_configuration["pgbouncer"]
    }
  ], local.log_router_containers["pgbouncer"]))

  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "X86_64"
  }
}

resource "aws_ecs_service" "pgbouncer" {
  name            = "${local.name}-pgbouncer"
  cluster         = aws_ecs_cluster.main.id
  task_definition = aws_ecs_task_definition.pgbouncer.arn
  desired_count   = local.pgbouncer.count
  launch_type     = "FARGATE"

  network_configuration {
    subnets          = local.network.private_subnet_ids
    security_groups  = [local.network.pgbouncer_security_group_id]
    assign_public_ip = false
  }

  service_registries {
    registry_arn = aws_service_discovery_service.pgbouncer.arn
  }

  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }

  deployment_maximum_percent         = 200
  deployment_minimum_healthy_percent = 100

  # Application Auto Scaling es dueño de desired_count desde que el apagado
  # nocturno de staging registra su target (staging_parking.tf). Sin esto, un
  # apply dentro de la ventana 03:00-09:00 lo devolvería a 1 y pelearía con
  # la acción programada.
  lifecycle {
    ignore_changes = [desired_count]
  }

}

output "pgbouncer_dns" {
  value = "pgbouncer.${aws_service_discovery_private_dns_namespace.internal.name}"
}
