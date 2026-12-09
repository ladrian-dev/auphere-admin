# Una tarea de ECS que no llega a arrancar (spec 099, revisión de seguridad del
# 2026-12-09, hallazgo 2). ECS resuelve los secretos de todos los contenedores
# antes de arrancar la tarea: un secreto de Datadog que falte o no sea JSON
# para las siete fuentes, `migrate` incluida, aunque el enrutador no sea
# esencial. Pasa lo mismo si no baja una imagen. Ninguna métrica de ECS lo
# cuenta; el evento de cambio de estado sí, con `stopCode = TaskFailedToStart`.
#
# En staging el tema no tiene suscriptores (ver main.tf): la regla publica y no
# llega a nadie, igual que las alarmas con `actions_enabled = false`.

resource "aws_cloudwatch_event_rule" "task_failed_to_start" {
  name        = "${local.name}-task-failed-to-start"
  description = "Una tarea de ECS de ${local.name} no llegó a arrancar (secreto, imagen o red)."

  event_pattern = jsonencode({
    source        = ["aws.ecs"]
    "detail-type" = ["ECS Task State Change"]
    detail = {
      clusterArn = [{ suffix = "cluster/${local.name}" }]
      lastStatus = ["STOPPED"]
      stopCode   = ["TaskFailedToStart"]
    }
  })
}

resource "aws_cloudwatch_event_target" "task_failed_to_start" {
  rule      = aws_cloudwatch_event_rule.task_failed_to_start.name
  target_id = "alerts"
  arn       = aws_sns_topic.alerts.arn
}

data "aws_caller_identity" "task_launch" {}

# Una política de tema sustituye a la de por defecto. La primera sentencia es
# esa misma (el dueño de la cuenta publica y administra; las alarmas de
# CloudWatch publican por ella), y la segunda deja publicar solo a esta regla.
data "aws_iam_policy_document" "alerts_topic" {
  statement {
    sid = "DefaultOwner"
    actions = [
      "SNS:GetTopicAttributes",
      "SNS:SetTopicAttributes",
      "SNS:AddPermission",
      "SNS:RemovePermission",
      "SNS:DeleteTopic",
      "SNS:Subscribe",
      "SNS:ListSubscriptionsByTopic",
      "SNS:Publish",
    ]
    resources = [aws_sns_topic.alerts.arn]

    principals {
      type        = "AWS"
      identifiers = ["*"]
    }

    condition {
      test     = "StringEquals"
      variable = "AWS:SourceOwner"
      values   = [data.aws_caller_identity.task_launch.account_id]
    }
  }

  statement {
    sid       = "TaskFailedToStart"
    actions   = ["SNS:Publish"]
    resources = [aws_sns_topic.alerts.arn]

    principals {
      type        = "Service"
      identifiers = ["events.amazonaws.com"]
    }

    condition {
      test     = "ArnEquals"
      variable = "aws:SourceArn"
      values   = [aws_cloudwatch_event_rule.task_failed_to_start.arn]
    }
  }
}

resource "aws_sns_topic_policy" "alerts" {
  arn    = aws_sns_topic.alerts.arn
  policy = data.aws_iam_policy_document.alerts_topic.json
}
