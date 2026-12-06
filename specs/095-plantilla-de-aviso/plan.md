# Plan de implementación: La plantilla de aviso, desde la página del canal

**Rama**: `095-plantilla-de-aviso` | **Fecha**: 2026-12-06 | **Spec**: [spec.md](spec.md)

## Resumen

El aviso de escalado por WhatsApp sale solo del número del canal, y nunca del número de avisos de Auphere. La página nombra la plantilla `alert_escalation_v1` y deja crearla en dos clics con el editor que ya existe (spec 075).

**Indicación de Luis (2026-12-06):** «no hacer 124312 test para una funcionalidad tan sencilla»; que funcione bien, con buena experiencia y buenas prácticas. El plan **reutiliza** lo que hay y no inventa piezas nuevas:

- **Las reglas de la plantilla:** `SYSTEM_TEMPLATES` (075, requisito 4) ya protege las variables de las `reserva_*` al editar. `alert_escalation_v1` entra en ese registro con `{{1}}` (cliente) y `{{2}}` (motivo), y la regla también se aplica al crear.
- **El editor:** `TemplateEditor` (`@nexus/ui`) ya pinta las variables del sistema y bloquea si no cuadran. Solo le falta poder fijar el nombre al crear (`identityLocked`).
- **El cuadro de crear:** `TemplateComposer` ya crea. Recibe el borrador propuesto y las variables del sistema.
- **El estado de la plantilla:** sale de la misma lista que ya carga la página. La alerta y la tabla no pueden contradecirse (2.4): leen los mismos datos.

## Contexto técnico

**Lenguaje**: Python 3.11 (API y worker), TypeScript estricto (consola y `@nexus/ui`).
**Dependencias**: las de siempre. No entra ninguna.
**Almacenamiento**: sin cambios de esquema ni migraciones.
**Pruebas**: pytest (integración de canales, una de aislamiento y una unitaria) y vitest (una función pura y los textos que cambian). **Se reescriben las pruebas que afirmaban el envío por Auphere, en vez de sumar otras.**
**Plataforma**: AWS ECS (API y scheduler) y Next.js 16 (consola).
**Tipo**: servicio web con consola.
**Rendimiento**: sin llamadas nuevas a Meta. La alerta lee la lista que la página ya pide.
**Restricciones**: el envío no cambia de forma, salvo el valor sin resumen. Las variables siguen siendo `{{1}}` y `{{2}}`: flor-y-encanto tiene la plantilla aprobada así y avisa desde su número desde octubre. Los demás avisos al dueño siguen como hoy.
**Alcance**: unos 12 ficheros de código, 3 de pruebas reescritas, 2 nuevas y la documentación.

## Constitution Check

| # | Principio | ¿Cumple? | Prueba / justificación |
|---|---|---|---|
| I | Aislamiento; `tenant_id` del contexto | ☑ | `whatsapp_template_status` no tiene RLS a propósito (0019). La decisión filtra por `channel.config.waba_id`, leído con el alcance del cliente, y no cambia de forma. Prueba nueva: `tests/isolation/test_095_escalation_template_scope.py` (la aprobación en la cuenta de B no hace avisar a A). Crear usa las credenciales del cliente en su sesión (`require_meta_credentials`), como hoy. |
| II | Corte por superficie | ☑ | Superficie `0`: no se abre ninguna. |
| III | Lo leído es dato | ☑ | El motivo de rechazo de Meta se enseña como texto, como ya hace la lista. |
| IV | Acción consecuente con persona | ☑ | Crear la plantilla enseña el texto antes de «Enviar a Meta» y queda en la auditoría (`console.template.create`, con quién). Borrarla avisa antes de confirmar. |
| V | La pantalla no miente; la ausencia se diseña | ☑ | Desaparecen todas las frases sobre el número de Auphere. Sin permiso, la alerta va sin botón y lo dice. Instagram y Messenger no ofrecen WhatsApp. |
| VI | Por API, nunca navegando la consola | ☑ | Todo pasa por las rutas de la consola que ya existen. |
| VII | Test primero; nada de `skip` | ☑ | Cada prueba reescrita o nueva se ve en rojo antes del cambio (tareas). Pocas y con propósito, como pidió Luis. |
| VIII | Licencias | ☑ | No entra ninguna dependencia. |
| IX | La KB es dueña del porqué | ☑ | `[[research/2026-12-06-plantilla-de-aviso]]` |

### Las tres puertas

| Puerta | Respuesta | Tarea que la cubre |
|---|---|---|
| **Aislamiento** | Garantía 1 (RLS), rozada desde fuera: lectura de una tabla sin RLS por la cuenta del canal | T003 en `tests/isolation/` |
| **Licencias** | Ninguna dependencia nueva | — |
| **Medidor** | Nada nuevo. El aviso sale por plantilla desde la cuenta del cliente y Meta se lo cobra a él. Auphere deja de poder pagar avisos de escalado | — |

## Diseño

### API (`apps/api`)

1. **`services/channel_config.py`:**
   - **`notify_from`:** para `ESCALATION_TEMPLATE` devuelve `source="none"` si el canal no tiene la plantilla aprobada; nunca `auphere`. Los demás avisos al dueño conservan su ruta de hoy, con la caída al número de Auphere.
   - **Lo que dice la página:** `notify_from_shown` y `whatsapp_notice_can_leave` se reducen a «aprobada en el canal». `auphere_can_notify` queda solo para los avisos al dueño.
   - **`ESCALATION_VARIABLES = ("1", "2")`.**
   - **Comprobación `escalation_template_missing`:** solo en canales de WhatsApp, con `fix: "create_escalation_template"`.
2. **`api/console/channel_config.py`:** `notify_from: Literal["channel", "none"]`.
3. **`services/whatsapp_template_edit.py`:**
   - `alert_escalation_v1` entra en `SYSTEM_TEMPLATES` como `exact` con `ESCALATION_VARIABLES`.
   - Nueva `check_create(body)`: aplica `check_system_variables` al crear una plantilla del sistema y responde `422 system_variables`, igual que editar.
   - Para `alert_escalation_v1` además rechaza cabecera con variable y botones con variable (`422 escalation_shape`). El editor no los produce: esto cubre a quien llama a la API directamente.
4. **`services/whatsapp_templates.py` · `submit_template`:** llama a `check_create`, y así vale para la consola y para el panel (3.3).

### Worker (`apps/worker`)

5. **`streams/operator_alerts.py`:**
   - **`_send_routed`:** con `route.source == "none"` lanza `WhatsAppAlertUnavailable` sin llamar a nadie. Los canales de Instagram y Messenger caen aquí, porque no tienen cuenta de WhatsApp (5.3).
   - **Sin resumen:** `_NO_SUMMARY = ["un cliente", "lo verás en la Bandeja"]`.

### `@nexus/ui`

6. **`TemplateEditor`:** prop `identityLocked`. Al crear, enseña el nombre y el idioma como en editar y no los deja cambiar.

### Consola (`apps/console`)

7. **`components/builder/escalation-template.ts`:** una función pura, `escalationTemplateState(list)`, que devuelve el estado de la plantilla con la misma regla que el envío:
   - `approved` → `fits` o `wrong_shape`;
   - `pending`, `rejected`, `paused` o `disabled`;
   - `missing`, o `unknown` si la lista no cargó.

   Si hay varios idiomas, manda el aprobado, y entre ellos el español. También exporta el borrador propuesto.
8. **`channel-templates.tsx`:**
   - Un hook nuevo, `useTemplateList(refId, enabled)`, lleva la carga que ya existía. La página lo llama una vez y lo comparte con la tabla y con la alerta.
   - `ChannelTemplates` pasa a recibir la lista.
9. **`components/builder/escalation-notice.tsx`:** la alerta (un `role="status"` en línea, no un modal).
   - Nombra la plantilla, dice su estado y lleva «Crear la plantilla de aviso» (o «Corregirla»).
   - Abre `TemplateComposer` con el borrador, `identityLocked`, `categoryLocked` y `systemVariables`.
   - Sin permiso, la alerta va sin botón y con la frase de quién puede crearla.
   - Sustituye a la frase `notify-from` de hoy.
10. **`channel-page.tsx` · `EscalationSection`:**
    - Enseña la alerta cuando hay un destinatario por WhatsApp y la plantilla no está lista.
    - Si está lista, «Los avisos por WhatsApp saldrán de este número».
    - En Instagram y Messenger:
      - no ofrece WhatsApp, y `emptyRecipient` empieza en «correo»;
      - un destinatario por WhatsApp de antes lleva su nota;
      - la frase dice que los avisos llegan por correo y por la Bandeja.
11. **`channel-model.ts`:** `fixLink("create_escalation_template")` lleva a la sección de escalado.
12. **`templates-section.tsx`:**
    - Marca «Aviso de escalado» en la fila de `alert_escalation_v1`.
    - Su confirmación de borrar avisa de que los avisos dejarán de salir.
13. **`template-composer.tsx`:**
    - Acepta `identityLocked`, `systemVariables`, título y entrada propios.
    - Traduce `system_variables` y `escalation_shape` del servidor al editor.
14. **`i18n/lanes/builder-channels.ts` y los textos de `tpl.*`:**
    - Se quitan las frases del número de Auphere (`notify.auphere*`, `notify.none*`).
    - Entran las de la alerta, la marca y la confirmación de borrar.

### Documentación

15. **`docs/canales.md` §2 y `apps/api/RUNBOOK.md`:** solo del número del cliente, y la plantilla se crea desde la página del canal.

### Pruebas, las justas

| Prueba | Tipo | Qué asegura | Requisitos |
|---|---|---|---|
| `test_escalation_recipients.py`, reescrita la que esperaba Auphere | integración | Con número de Auphere registrado y sin plantilla, no sale de Auphere y `notify_from` es `none`. Con plantilla, sale del canal como hoy | 1.1, 1.2 |
| `test_operator_alert_sender.py`, la del escalado sin plantilla | integración | La ruta antigua (dueño y revisores) tampoco cae a Auphere. Los demás avisos sí, como hoy | 1.3 |
| `test_channel_config.py`, la que esperaba `auphere` | integración | La página dice `channel` o `none`, nunca `auphere` | 1.4 |
| `tests/isolation/test_095_escalation_template_scope.py` | aislamiento | La aprobación en la cuenta de B no hace avisar a A | garantía 1 |
| `tests/unit/test_template_edit_rules.py`, un caso más | unitaria | Crear `alert_escalation_v1` con otras variables (`{{cliente}}`, o una sola) da `system_variables` | 3.3 |
| `escalation-template.test.ts` | vitest | Los estados, incluidos `wrong_shape` y el idioma | 2.3, 2.4 |
| Los textos de `channel-page` y `channel-meta-social-copy`, ajustados | vitest | La alerta, la vía WhatsApp que falta en social y que no se menciona a Auphere | 2.1, 2.6, 5.1, 1.4 |

**Verificación:** `./scripts/verify.sh lint` más las suites de los ficheros tocados (memoria: solo lo tocado), y después el recorrido en el navegador de la página del canal.

## Estructura

```text
specs/095-plantilla-de-aviso/
├── spec.md · plan.md · research.md · data-model.md · quickstart.md
├── contracts/console-api-delta.md
└── tasks.md
```

## Complejidad que hay que justificar

| Añadido | Por qué | Alternativa más simple descartada |
|---|---|---|
| `useTemplateList` compartido | La alerta y la tabla tienen que decir lo mismo (2.4) sin pedir dos veces a Meta | Pedir el estado aparte al servidor: otra llamada a Meta y dos fuentes que pueden divergir |
