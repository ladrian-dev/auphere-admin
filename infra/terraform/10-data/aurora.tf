# Aurora PostgreSQL Serverless v2.
#
# pgvector NO se habilita aquí: en Aurora PG 16 la extensión ``vector`` viene
# disponible y la crea la migración de la app (``CREATE EXTENSION IF NOT
# EXISTS vector``) — igual que en el Postgres de dev. Apache AGE no existe en
# Aurora; el KG es relacional (decisión de Bloque B, sin cambio aquí).

locals {
  aurora_sizing = {
    staging = {
      # WP-25: mínimos. 0.5 ACU idle ≈ 43 USD/mes.
      #
      # 2026-09-08: min_acu = 0 activa el auto-pause (Fase 5 del plan de
      # costes). Staging consumía MÁS ACU que producción —0,737 frente a
      # 0,501 de media— porque nunca bajaba de 16 conexiones.
      #
      # ⚠️ ESTO SOLO AHORRA SI staging_parking.tf (20-services) APAGA LOS
      # SIETE SERVICIOS. Cualquier conexión de usuario viva impide la pausa,
      # y pgbouncer mantiene el pool abierto. Si alguien desactiva el
      # apagado nocturno, esto se queda en cero ahorro y encima añade ~15 s
      # de arranque en frío a la primera conexión. Van juntos o no van.
      #
      # Aurora PostgreSQL 16.13 ≥ 16.3, que es el mínimo para min = 0.
      min_acu        = 0
      max_acu        = 2
      instance_count = 1 # sin réplica de lectura en staging
      # max_connections fijo y DOCUMENTADO (WP-23). El default de Aurora
      # deriva del techo de ACU y se mueve con él; fijarlo hace el fallo
      # explícito ("too many connections") en vez de un techo móvil que
      # nadie recuerda. El pooling real llega con PgBouncer/RDS Proxy
      # (WP-15); estos valores son el tope duro, no el pool de trabajo.
      max_connections  = "500"
      backup_days      = 7
      deletion_protect = false
      skip_final_snap  = true
      perf_insights    = false
    }
    prod = {
      # Redimensionado el 2026-08-12 al crear el entorno (decisión de Luis).
      # El plan pedía 8-32 ACU x2 instancias. A la tarifa real de
      # eu-south-2 (0,14 $/ACU-hora, consultada en la API de precios) eso
      # son **1.635 $/mes con la base parada**: Serverless v2 cobra el
      # mínimo siempre, esté ociosa o no, y por instancia. El mínimo no es
      # un suelo de rendimiento, es una suscripción.
      #
      # 0,5-4 ACU con UNA instancia son 51 $/mes y el techo sigue siendo
      # 8x el suelo. El autoescalado de WP-24 ya está puesto para subir
      # cuando llegue tráfico real; subir el máximo aquí es un apply.
      min_acu = 0.5
      max_acu = 4
      # UNA instancia: el ALMACENAMIENTO de Aurora es Multi-AZ igualmente,
      # así que no se pierden datos. Lo que no hay es conmutación
      # automática de CÓMPUTO — perder la AZ significa minutos de agente
      # mudo mientras Aurora relanza en otra. Asumido con el volumen de
      # hoy; añadir la réplica es cambiar este 1 por un 2.
      instance_count   = 1
      max_connections  = "2000"
      backup_days      = 30
      deletion_protect = true
      skip_final_snap  = false
      perf_insights    = true
    }
  }

  aurora = local.aurora_sizing[local.env]
}

resource "aws_db_subnet_group" "aurora" {
  name       = "${local.name}-aurora"
  subnet_ids = local.network.private_subnet_ids
}

resource "aws_rds_cluster_parameter_group" "aurora" {
  name_prefix = "${local.name}-aurora-pg16-"
  family      = "aurora-postgresql16"

  parameter {
    name         = "max_connections"
    value        = local.aurora.max_connections
    apply_method = "pending-reboot"
  }

  # Diagnóstico de queries lentas desde el día uno (el barrido de prod de
  # Astroluv enseñó que sin esto se diagnostica a ciegas).
  parameter {
    name  = "log_min_duration_statement"
    value = "2000"
  }

  # Spec 099 (R11, R20; criterios 7.5 y 12.6): los logs de Postgres salen a
  # Datadog, y antes no pueden llevar datos de clientes. El 2026-12-09, 3 de 39
  # líneas de una semana de staging traían «DETAIL: parameters: …».
  #
  # - ``log_parameter_max_length = 0``: la línea de una consulta lenta deja de
  #   copiar sus parámetros (por defecto, -1: enteros).
  # - ``_on_error = 0``: lo mismo al fallar. Ya vale 0 por defecto; se fija para
  #   que nadie lo suba sin que una prueba lo vea.
  # - ``terse``: quita DETAIL (la fila de «Key (phone)=(…)»), HINT, QUERY y
  #   CONTEXT. Para leer un error de SQL queda la línea de la app, que lo resume
  #   sin la fila desde la 096.
  #
  # Los tres son dinámicos (comprobado con describe-db-cluster-parameters): se
  # aplican sin reiniciar, con el ``apply_method`` por defecto. Un valor escrito
  # literal en el SQL no es un parámetro y seguiría saliendo; la app no los
  # usa, y el escáner de Datadog es la segunda red.
  parameter {
    name  = "log_parameter_max_length"
    value = "0"
  }

  parameter {
    name  = "log_parameter_max_length_on_error"
    value = "0"
  }

  parameter {
    name  = "log_error_verbosity"
    value = "terse"
  }

  lifecycle {
    create_before_destroy = true
  }
}

# El grupo donde Aurora escribe sus logs (``enabled_cloudwatch_logs_exports``).
# Lo crea RDS al exportar, sin caducidad: hasta ahora guardaba para siempre las
# líneas con parámetros. Spec 099 (R11, criterio 7.7): entra en Terraform con
# 1 día, en los dos entornos, se envíe o no a Datadog. Firehose (50-datadog) lo
# lee al vuelo y no necesita más; si Firehose no se puede usar en eu-south-2
# (R14), los logs de Aurora no salen y este grupo pasa a 7 días para poder
# leerlos aquí.
#
# El import se queda: cuando el grupo ya está en el estado, no hace nada. Si
# algún día se recrea el clúster, RDS lo volvería a crear con su nombre.
import {
  to = aws_cloudwatch_log_group.aurora_postgresql
  id = "/aws/rds/cluster/nexus-${terraform.workspace}-aurora/postgresql"
}

resource "aws_cloudwatch_log_group" "aurora_postgresql" {
  name              = "/aws/rds/cluster/nexus-${terraform.workspace}-aurora/postgresql"
  retention_in_days = 1
}

resource "aws_rds_cluster" "main" {
  cluster_identifier = "${local.name}-aurora"

  engine         = "aurora-postgresql"
  engine_mode    = "provisioned" # Serverless v2 usa engine_mode provisioned + instancias db.serverless
  engine_version = var.aurora_engine_version

  database_name               = "nexus"
  master_username             = "nexus"
  manage_master_user_password = true # RDS guarda la password en su propio secreto

  db_subnet_group_name            = aws_db_subnet_group.aurora.name
  vpc_security_group_ids          = [local.network.aurora_security_group_id]
  db_cluster_parameter_group_name = aws_rds_cluster_parameter_group.aurora.name

  serverlessv2_scaling_configuration {
    min_capacity = local.aurora.min_acu
    max_capacity = local.aurora.max_acu

    # Solo tiene efecto con min_capacity = 0. 300 s es el mínimo que admite
    # AWS y es el valor correcto para una ventana corta: con los 900 s por
    # defecto se perderían 15 de los 360 minutos de pausa cada noche.
    seconds_until_auto_pause = local.aurora.min_acu == 0 ? 300 : null
  }

  storage_encrypted               = true
  backup_retention_period         = local.aurora.backup_days
  preferred_backup_window         = "03:00-04:00"
  preferred_maintenance_window    = "sun:04:30-sun:05:30"
  deletion_protection             = local.aurora.deletion_protect
  skip_final_snapshot             = local.aurora.skip_final_snap
  final_snapshot_identifier       = local.aurora.skip_final_snap ? null : "${local.name}-aurora-final"
  enabled_cloudwatch_logs_exports = ["postgresql"]
  apply_immediately               = terraform.workspace == "staging"

  lifecycle {
    precondition {
      condition     = contains(["staging", "prod"], terraform.workspace)
      error_message = "Workspace inválido '${terraform.workspace}': terraform workspace select staging|prod."
    }
  }
}

resource "aws_rds_cluster_instance" "main" {
  count = local.aurora.instance_count

  identifier          = "${local.name}-aurora-${count.index}"
  cluster_identifier  = aws_rds_cluster.main.id
  instance_class      = "db.serverless"
  engine              = aws_rds_cluster.main.engine
  engine_version      = aws_rds_cluster.main.engine_version
  publicly_accessible = false

  # count.index reparte writer/reader entre AZs vía el subnet group; el
  # reader (tier 1) es a la vez réplica de lectura y objetivo de failover.
  promotion_tier               = count.index
  performance_insights_enabled = local.aurora.perf_insights
}

variable "aurora_engine_version" {
  # En eu-south-2 los 16.x serverless disponibles empiezan en 16.8
  # (verificado 2026-08-09 con describe-orderable-db-instance-options).
  type    = string
  default = "16.13"
}
