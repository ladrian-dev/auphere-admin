# Modelo de datos: spec 095

**Sin cambios de esquema ni migraciones.**

- **`whatsapp_template_status`** (espejo del webhook, sin RLS a propósito desde la 0019): se lee como hoy, por `waba_id` del canal, nombre y estado `APPROVED`.
- **`channel_escalation_recipients`:** sin cambios. En Instagram y Messenger, la vía `whatsapp` deja de ofrecerse en la consola; las filas de antes se conservan.
- **`operator_notifications.last_error`:** sin cambios. `escalation_whatsapp_unavailable` sigue siendo el motivo cuando el aviso no sale.
- **`SYSTEM_TEMPLATES`** (código, no tabla): entra `alert_escalation_v1` → `exact`, `("1", "2")`.

## Estados de la plantilla de aviso en la consola

`unknown` (la lista no cargó) · `missing` · `pending` · `rejected` · `paused` · `disabled` · `wrong_shape` · `fits`.

- La alerta se enseña en todos menos `fits`.
- `fits` con `notify_from = "none"` es el hueco de R3: aprobada, a la espera de que Meta lo confirme.
