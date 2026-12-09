# Spec 099 (historia 4): las métricas del autoescalado, sin ADOT.
#
# ``runner`` y ``egress`` publican ellos mismos, con ``PutMetricData``, lo que
# leen sus políticas de autoescalado (``nexus_api/core/scaling_metrics.py``):
# ``queue_oldest_pending_seconds`` por ``stream`` y ``outbound_pending_messages``
# sin dimensiones. En su propio espacio, ``Nexus/Scaling``, para compararlas un
# día con las de ADOT antes de cambiar la política y la alarma (criterio 6.4).
#
# ``PutMetricData`` no admite ARN de recurso: se acota con la condición
# ``cloudwatch:namespace``. Fuera de ese espacio, la llamada se rechaza.

data "aws_iam_policy_document" "scaling_metrics" {
  statement {
    sid       = "PublishScalingMetrics"
    actions   = ["cloudwatch:PutMetricData"]
    resources = ["*"]

    condition {
      test     = "StringEquals"
      variable = "cloudwatch:namespace"
      values   = ["Nexus/Scaling"]
    }
  }
}

resource "aws_iam_role_policy" "scaling_metrics" {
  for_each = toset(["runner", "egress"])

  name   = "scaling-metrics"
  role   = aws_iam_role.task[each.key].id
  policy = data.aws_iam_policy_document.scaling_metrics.json
}
