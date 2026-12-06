# Cambios de contrato: spec 095

Sobre `specs/047-la-fabrica-de-agentes/contracts/console-api.md`.

## `GET /console/clients/{ref}/channels/{channel_id}` (§5)

- `config.notify_from`: `"channel" | "none"`. **Desaparece `"auphere"`.**
- `checks[]`: `escalation_template_missing` solo en canales de WhatsApp, con `fix: "create_escalation_template"` (antes `null`).

## `POST /console/clients/{ref}/channels/whatsapp/templates` (y el del panel)

Nuevos `422` para una plantilla del sistema que no cuadra:

```json
{ "detail": { "code": "system_variables", "missing": ["2"], "extra": ["cliente"] } }
{ "detail": { "code": "escalation_shape", "problem": "header_variable" | "button_variable" } }
```

`system_variables` ya existía en la edición (spec 075). Ahora vale también al crear, para cualquier plantilla de `SYSTEM_TEMPLATES` en español.

## `GET …/channels/whatsapp/templates`

La fila de `alert_escalation_v1` en español trae `system_variables: { "mode": "exact", "variables": ["1", "2"] }`, como las `reserva_*`.

## Worker → Meta

Sin cambios de forma: el cuerpo sigue con dos parámetros posicionales. Solo cambia el segundo valor cuando el resumen está apagado: «lo verás en la Bandeja».
