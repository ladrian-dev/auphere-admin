# Spec 101 (requisito 5): Pulso, Clientes finales y agentes, y Plataforma, uno
# por entorno de `monitor_environments`: las etiquetas cambian por fuente
# (research R2), y una variable de plantilla no puede servir a las dos. El
# tablero Producto va con RUM, en la spec C.

locals {
  boards = {
    for pair in setproduct(["pulso", "clientes", "plataforma"], var.monitor_environments) :
    "${pair[0]}|${pair[1]}" => { board = pair[0], env = pair[1] }
  }
}

resource "datadog_dashboard_json" "board" {
  for_each = local.boards

  dashboard = templatefile("${path.module}/alerts/dashboards/${each.value.board}.json.tftpl", merge(local.env_tags[each.value.env], {
    env     = each.value.env
    lat_agg = local.latency
  }))
}
