# Investigación: spec 095

Los hechos de producción están en la nota de KB `research/2026-12-06-plantilla-de-aviso.md`. Aquí van las decisiones de diseño.

## R1 — Dónde vive la regla de la forma

- **Decisión:** en `SYSTEM_TEMPLATES` (`services/whatsapp_template_edit.py`), como `exact` con `1` y `2`, aplicada al editar (ya lo hace) y también al crear (nuevo, en `submit_template`).
- **Por qué:** es el registro de las plantillas que Auphere manda por su nombre. El editor de la consola y el del panel ya pintan sus variables y bloquean si no cuadran. Un solo sitio para la regla.
- **Alternativas:** una validación aparte en la ruta de la consola, que dejaría fuera el panel; una regla solo en el editor, que dejaría fuera a quien llama a la API.

## R2 — Variables posicionales, `{{1}}` y `{{2}}`

- **Decisión:** se quedan como hoy, `{{1}}` el cliente y `{{2}}` el motivo. El worker no cambia, salvo el valor sin resumen.
- **Por qué:** flor-y-encanto tiene `alert_escalation_v1` aprobada así en su cuenta, y avisa desde su número desde el 5-oct (logs de prod: 4 `operator_alerter.sent`, después de dos `#132001` del 30-sep y el 1-oct). Pasar a variables con nombre rompería sus avisos.
- **Experiencia:** el texto propuesto se explica solo («Cliente: {{1}}. Motivo: {{2}}.»), y el editor dice qué es cada número.
- **Alternativa descartada:** `{{cliente}}` y `{{motivo}}`, que se leen mejor pero rompen la plantilla que ya funciona.

## R3 — De dónde sale el estado que enseña la alerta

- **Decisión:** de la lista de plantillas que la página ya pide a Meta (estado en vivo y motivo de rechazo del espejo), compartida con la tabla.
- **Por qué:** la alerta y la tabla no pueden contradecirse (2.4), y no se añade ninguna llamada a Meta.
- **Hueco aceptado:** el envío decide con el espejo del webhook. Si Meta aprueba y el webhook no llega, la tabla dice «Aprobada» y el aviso aún no sale. Para ese caso la alerta dice que está aprobada y que los avisos empezarán a salir en cuanto Meta lo confirme. Los webhooks de la cuenta de Jemma llegan (comprobado el 2026-12-06).

## R4 — Qué cuenta como «otra forma» en la consola

- **Decisión:** la fila aprobada (el español primero) no sirve si:
  - sus variables de cuerpo (`draft`) no son exactamente `1` y `2`; o
  - su `edit_blocker` es `media_header`, `header_variable` o `url_variable` (hay que rellenarlos al enviar); o
  - no hay `draft`.
- **Por qué:** son exactamente los casos en que Meta rechazaría el envío con dos parámetros de cuerpo.

## R5 — Instagram y Messenger con destinatarios por WhatsApp de antes

- **Decisión:** la API los sigue aceptando al guardar, para no bloquear un guardado por algo que ya estaba. La consola no ofrece la vía y pone una nota junto a cada uno. El worker no llega a enviar (`source="none"`).
- **Alternativa:** rechazar al guardar. Bloquearía cualquier cambio de la página hasta tocar a esa persona.

## R6 — La cuenta en la que se crea

- **Decisión:** la del cliente (`require_meta_credentials`), como ya hace la lista. La comprobación del envío lee `channel.config.waba_id`.
- **Por qué:** en todos los clientes de hoy coinciden, porque tienen un solo número de WhatsApp por cuenta. Un cliente con dos números en cuentas distintas queda como caso límite, sin arreglo en esta spec: la lista y el envío ya miran cuentas distintas hoy.
