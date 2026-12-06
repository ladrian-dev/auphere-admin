# Tareas: La plantilla de aviso, desde la página del canal

**Entrada**: [spec.md](spec.md) · [plan.md](plan.md) · [research.md](research.md) · [contracts/console-api-delta.md](contracts/console-api-delta.md)

**Pruebas**: las justas, como pidió Luis el 2026-12-06. Se reescriben las que afirmaban el envío por Auphere, y solo se añaden una de aislamiento, un caso unitario y una función pura de la consola. Cada una se ve en rojo antes del cambio, salvo la de aislamiento, que protege un comportamiento que ya existe.

Formato: `[ID] [P?] [Historia] Descripción` · `_Requisitos: N.m_`

---

## Fase 1 — El envío solo del número del cliente (Historia 2, P1)

- [x] T001 [US2] Reescribir en `apps/api/tests/integration/channels/test_escalation_recipients.py` las pruebas que esperaban Auphere:
  - con número de Auphere registrado y sin plantilla, el aviso no sale de Auphere, `notify_from` es `none` y queda `escalation_whatsapp_unavailable`;
  - el texto sin resumen es «lo verás en la Bandeja».

  Verla en rojo. _Requisitos: 1.2, 3.2_
- [x] T002 [US2] En `apps/api/tests/integration/channels/test_channel_config.py`, la prueba de la página con número de Auphere pasa a esperar `none`, no `auphere`. Verla en rojo. _Requisitos: 1.4_
- [x] T003 [US2] En `apps/api/tests/integration/channels/test_operator_alert_sender.py`:
  - el escalado sin plantilla por la ruta antigua (dueño y revisores) no sale de Auphere;
  - los demás avisos al dueño sí, como hoy; la prueba pasa a otro aviso, como `alert_cost_threshold_v1`.

  Verla en rojo. _Requisitos: 1.3_
- [x] T004 [P] Nueva prueba de aislamiento, `apps/api/tests/isolation/test_095_escalation_template_scope.py`. Con dos clientes y la plantilla aprobada solo en la cuenta de B:
  - el canal de A da `notify_from = none`, y el de B da `channel`;
  - el escalado de A no envía.

  _Requisitos: garantía 1_
- [x] T005 [US2] `apps/api/src/nexus_api/services/channel_config.py`:
  - `notify_from` devuelve `none` para `ESCALATION_TEMPLATE` sin plantilla, y los demás avisos conservan su ruta;
  - `notify_from_shown` y `whatsapp_notice_can_leave` se reducen a «aprobada en el canal»;
  - `escalation_template_missing` solo en WhatsApp, con `fix: "create_escalation_template"`;
  - `ESCALATION_VARIABLES` y el docstring al día.

  Y en `apps/api/src/nexus_api/api/console/channel_config.py`, `notify_from: Literal["channel", "none"]`. _Requisitos: 1.1, 1.2, 1.4, 2.5_
- [x] T006 [US2] `apps/worker/src/nexus_worker/streams/operator_alerts.py`:
  - `_send_routed` con `source == "none"` lanza `WhatsAppAlertUnavailable` sin llamar a Meta;
  - `_NO_SUMMARY = ["un cliente", "lo verás en la Bandeja"]`;
  - el `fix` del registro ya no menciona el número de Auphere para el escalado.

  T001–T004 en verde. _Requisitos: 1.2, 1.3, 3.2, 5.3_

## Fase 2 — La forma de la plantilla, también al crear (Historia 1, P1)

- [x] T007 [US1] Un caso en `apps/api/tests/unit/test_template_edit_rules.py`: crear `alert_escalation_v1` en español con `{{cliente}}` da `system_variables`, y con `{{1}}` y `{{2}}` pasa. Verlo en rojo. _Requisitos: 3.3_
- [x] T008 [US1] `apps/api/src/nexus_api/services/whatsapp_template_edit.py`:
  - `alert_escalation_v1` entra en `SYSTEM_TEMPLATES` como `exact` con `("1", "2")`;
  - `check_create(body)` responde `system_variables`, y para el aviso además `escalation_shape` si la cabecera lleva variable o un botón URL la lleva.

  Llamarla desde `submit_template` en `services/whatsapp_templates.py`. T007 en verde. _Requisitos: 1.5, 3.3, 4.3_

## Fase 3 — La alerta y crear la plantilla (Historia 1, P1)

- [x] T009 [P] [US1] `apps/console/src/components/builder/escalation-template.ts`, con `escalationTemplateState(list)` y `ESCALATION_DRAFT`. Va con `__tests__/escalation-template.test.ts`, que cubre:
  - `missing`, `pending`, `rejected` y `fits`;
  - `wrong_shape` por variables y por bloqueo de cabecera;
  - el idioma aprobado, con el español primero.

  _Requisitos: 2.3, 2.4, R4_
- [x] T010 [P] [US1] `packages/ui/src/components/template-editor.tsx`: prop `identityLocked`, que al crear enseña el nombre y el idioma fijos, como al editar. _Requisitos: 3.1_
- [x] T011 [US1] `apps/console/src/components/channels/template-composer.tsx`:
  - `TemplateComposer` acepta `identityLocked`, `categoryLocked`, `systemVariables`, `title` e `intro`;
  - traduce `system_variables` al editor y `escalation_shape` a una frase;
  - conserva el texto si falla.

  _Requisitos: 3.1, 3.3, 3.6_
- [x] T012 [US1] `apps/console/src/components/builder/channel-templates.tsx`: el hook `useTemplateList(refId, enabled)` y `ChannelTemplates` con la lista recibida. `channel-page.tsx` llama una vez al hook y comparte la lista. _Requisitos: 2.4_
- [x] T013 [US1] `apps/console/src/components/builder/escalation-notice.tsx` y su uso en `EscalationSection`. La alerta:
  - es en línea (`role="status"`), nombra la plantilla y dice su estado;
  - lleva «Crear la plantilla de aviso» o «Corregirla», y una sola por canal;
  - sin permiso, va sin botón y con su frase;
  - tras crear, recarga la lista.

  Si está lista: «Los avisos por WhatsApp saldrán de este número». Aprobada y sin confirmar por Meta: la frase de R3. Textos en `apps/console/src/i18n/lanes/builder-channels.ts`; fuera los de Auphere. _Requisitos: 2.1, 2.2, 2.3, 2.6, 2.7, 3.4, 3.5, 1.4_
- [x] T014 [US1] `apps/console/src/components/builder/channel-model.ts`: `fixLink("create_escalation_template")` lleva a la sección de escalado, con el texto «Ver la plantilla de aviso», que vale en cualquier estado. _Requisitos: 2.5_

## Fase 4 — La plantilla en la lista (Historia 3, P2)

- [x] T015 [US3] `apps/console/src/components/channels/templates-section.tsx`:
  - la marca «Aviso de escalado», con su frase, en la fila de `alert_escalation_v1`;
  - su confirmación de borrar dice que los avisos dejarán de salir.

  _Requisitos: 4.1, 4.2_

## Fase 5 — Instagram y Messenger (Historia 4, P2)

- [x] T016 [US4] `channel-page.tsx` y `channel-model.ts`, en Instagram y Messenger:
  - «Por dónde» solo ofrece correo y Bandeja, y `emptyRecipient` empieza en correo;
  - un destinatario por WhatsApp de antes lleva su nota y deja cambiar la vía;
  - la frase dice que los avisos llegan por correo y por la Bandeja.

  _Requisitos: 5.1, 5.2, 5.4_

## Fase 6 — Cierre

- [x] T017 Ajustar las pruebas de la consola que leían los textos de Auphere o el «por qué» de hoy: `channel-page.test.tsx`, `channel-meta-social-copy.test.tsx`, `channel-model.test.ts` y `channel-fixtures.ts`. Sin pruebas nuevas, más allá de un caso de la alerta y otro de la vía social. _Requisitos: 1.4, 2.1, 5.1_
- [x] T018 [P] `docs/canales.md` §2 y `apps/api/RUNBOOK.md`: solo del número del cliente, la plantilla se crea desde la página del canal, y el número de Auphere deja de ser una vía de escalado.
- [x] T019 `./scripts/verify.sh lint` y las suites de los ficheros tocados: las tres de integración, la de aislamiento, la unitaria y `vitest` de `components/builder` y `components/channels`. Además, el `typecheck` de la consola y de `@nexus/ui`.
- [x] T020 Recorrer la página del canal en el navegador con datos de prueba: alerta, crear, estados, lista, social. Captura como prueba.
- [x] T021 Guion de commits en `.claude/commits/` y nota de KB al día.

## Dependencias

- La fase 1 va antes que la 3: la consola lee `notify_from` sin `auphere`.
- La fase 2 va antes de T011, para traducir `system_variables` al crear.
- T009 y T010 se pueden hacer en paralelo con las fases 1 y 2.
- T015 y T016 son independientes entre sí.
