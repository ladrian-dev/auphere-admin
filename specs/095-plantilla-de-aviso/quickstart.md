# Validación: spec 095

## En local

```bash
./scripts/verify.sh lint
cd apps/api && uv run pytest tests/integration/channels/test_escalation_recipients.py tests/integration/channels/test_operator_alert_sender.py tests/integration/channels/test_channel_config.py tests/isolation/test_095_escalation_template_scope.py tests/unit/test_template_edit_rules.py -x
cd apps/console && pnpm vitest run src/components/builder
```

## En la consola local o en staging

1. Abre un canal de WhatsApp sin `alert_escalation_v1` y añade un destinatario por WhatsApp. Sale la alerta con el nombre de la plantilla y «Crear la plantilla de aviso». El destinatario se guarda.
2. Pulsa el botón. Se abre el editor con el nombre fijo, Utilidad, español, el texto propuesto y las variables `{{1}}` (cliente) y `{{2}}` (motivo). Quita `{{2}}`: el editor bloquea el envío.
3. Envía la plantilla. La alerta pasa a «En revisión de Meta» y la tabla dice lo mismo.
4. Cuando Meta la apruebe: no hay alerta, y el texto dice «Los avisos por WhatsApp saldrán de este número».
5. Fuerza un escalado. El destinatario recibe el aviso desde el número del canal.
6. En la tabla, la fila sale marcada como «Aviso de escalado». «Borrar» avisa de que los avisos dejarán de salir.
7. Abre un canal de Instagram. «Por dónde» no ofrece WhatsApp, y ningún texto menciona el número de Auphere.
