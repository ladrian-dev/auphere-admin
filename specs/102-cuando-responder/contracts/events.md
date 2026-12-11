# Contrato de eventos: cambios de la spec 102

Se escriben en los contratos que ya existen. Este fichero solo dice qué cambia. Ningún evento lleva texto del cliente, y todos llevan `tenant_id` explícito.

## En `specs/096-logs-limpios/contracts/events.md`

### §1 `inbound.outcome`, motivos de `no_turn`

Hoy son `opted_out` y `reaction`. Se añaden dos:

- `edit`: edición, con o sin original;
- `delete`: borrado.

Campo nuevo: `has_target` (bool), que dice si el original apareció en la conversación.

### §1 `pipeline.run.done`, valores de `outcome`

Hoy son `replied`, `llm_failed` y `handoff`. Se añaden:

- `silent`: el agente calló. El campo nuevo `reason` lleva `closing` o `unreadable_repeat`.
- `discarded`: borrador descartado. `reason` lleva `new_message`, `edit` o `delete`. También lleva `streak`, el contador después del descarte.
- `gated_mid_turn`: una persona o una pausa llegó durante el turno. `reason` lleva `human_takeover` o `paused`.

### §2 `outbound.outcome`

Se añaden dos resultados:

- `human_takeover`: una respuesta del agente pendiente con la conversación ya tomada;
- `paused`: lo mismo, con el agente, el canal o el cliente en pausa.

Los dos se registran como `info`, porque son reglas que se cumplen, y entran en `_POLICY_OUTCOMES`.

### Sección nueva: `turn.silence_decision`

Se emite una vez por turno en que se pidió `silent` al clasificador (modo `shadow` u `on` y un turno de canal), **también con `silent=false`**: así se mide la decisión entera, no solo los silencios. Ningún campo lleva texto del cliente.

*Enmienda del 2026-12-11 (implementación):* antes decía «cuando el clasificador devolvió `silent`»; se amplió para que la observación en `shadow` cuente los «no» y los vetos.

| Campo | Qué es |
|---|---|
| `tenant_id`, `agent_id`, `conversation_id`, `turn_id` | Los de siempre. |
| `mode` | `shadow` o `on`. |
| `silent` | Lo que pidió el clasificador. |
| `vetoed` | Un veto sin modelo lo anuló. |
| `veto` | `media`, `question`, `unreadable` o nulo. |
| `applied` | Se calló de verdad. Solo puede ser `true` con `on` y sin veto. |

## En `specs/047-la-fabrica-de-agentes/spec.md`

Esto es una enmienda de requisitos, no un evento. Se cambian tres requisitos:

- **1.2**: un mensaje que llega durante un turno puede descartar el borrador (102, Requisito 5).
- **1.4**: el turno puede terminar sin respuesta por el silencio (102, Requisito 4).
- **2.3**: la lista de motivos sin turno se amplía (102, Requisito 3).
