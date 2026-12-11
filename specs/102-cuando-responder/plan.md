# Plan de implementación: el agente responde solo cuando toca

**Rama**: `102-cuando-responder` | **Fecha**: 2026-12-10 | **Spec**: [spec.md](spec.md)

**Entrada**: `specs/102-cuando-responder/spec.md` (enmendada el 2026-12-10). Datos del código: [research.md](research.md).

## Resumen

Seis piezas en el camino de un mensaje entrante, del webhook al envío:

1. **Cada mensaje se guarda con su tipo y sus datos.**
   - Columnas nuevas en `messages`: `kind`, `details`, `edited_at`, `previous_content`, `deleted_at` y `no_reply_reason`.
   - El modelo sigue leyendo el texto de siempre.
2. **Ediciones, borrados y reacciones no abren turno.**
   - Se buscan solo dentro de la misma conversación (garantía 8). Esto arregla de paso el vaciado actual de Instagram, que no lo comprobaba.
   - En WhatsApp una edición llega sin original: no abre turno y no cambia nada.
3. **El modelo lee cada mensaje una vez.** El historial excluye todos los mensajes del turno. Ningún sticker pasa por visión.
4. **Antes de guardar la respuesta, el turno vuelve a mirar dos cosas.**
   - Si una persona tomó la conversación, no guarda la respuesta.
   - Si llegó algo nuevo y el turno no hizo nada con efecto, descarta el borrador, como mucho dos veces seguidas. El turno siguiente es uno nuevo, con su propio id y su propio cobro.
   - Además, el despachador no envía una respuesta del agente si la conversación está tomada.
5. **Callar ante un cierre.**
   - Va en la misma llamada de clasificación: un booleano al lado de la intención.
   - Unos vetos sin modelo impiden los silencios indebidos.
   - Un interruptor de plataforma tiene tres modos: apagado, observación y encendido.
   - La evaluación CE-001 decide si se enciende.
6. **Lo ilegible recibe un aviso, y no dos seguidos.**

Todo deja un motivo que se puede leer y un evento del catálogo de la 096.

## Contexto técnico

- **Lenguajes:** Python 3.11 en API, worker, channels y MCP (con `uv`). TypeScript con Next.js 16 en el panel de admin, solo para el interruptor.
- **Dependencias:** las de siempre. **No entra ninguna dependencia nueva.**
- **Almacenamiento:** PostgreSQL, migración `0254_messages_kind_and_reasons`, detrás de la `0253` del bug de la ubicación.
  - `messages` está particionada. Añadir columnas que aceptan nulo es solo metadato. Los CHECK validan sobre columnas nuevas, todas nulas, como `ck_messages_origin` en la 0176.
  - El interruptor va en `platform_settings` (0231), sin migración.
- **Pruebas:**
  - pytest de API, aislamiento y worker. El worker va con `--with lupa`, sobre una base propia (`NEXUS_DATABASE_URL`).
  - Ejemplos de webhook de cada tipo en `apps/channels/tests/fixtures/`.
  - Un conjunto de evaluación con marcador `evals`, que se corre a mano con `--live` contra los modelos reales.
- **Plataforma:**
  - la API (webhooks) y el worker (`runner` y `egress`), en AWS ECS;
  - el panel, en Vercel.
- **Rendimiento:**
  - la comprobación al guardar es una consulta indexada (`ix_messages_untaken`) y una lectura de la conversación, en la sesión que ya está abierta;
  - la clasificación gana unos 10 tokens de salida.
- **Restricciones:**
  - nada de lo que manda el cliente se abre ni se sigue (1.6);
  - el contenido no soportado, acotado a 8 KB, nunca va a los registros (1.4);
  - las comprobaciones de la persona al mando solo leen: no reanudan ni cobran (6.1).

## Decisiones de diseño

- **D1. Motivo sin respuesta en una columna nueva (`no_reply_reason`), no en `skipped_reason`.**
  - `skipped_reason` hoy quiere decir «nunca entró en un turno», y cinco lectores ocultan o descuentan lo que lo lleva (research R1). Un `cierre` en esa columna desaparecería de la Bandeja.
  - Las dos conviven: la 103 enseña las dos, cada una con su texto.
- **D2. Callar es un booleano junto a la intención, no una etiqueta más.**
  - Con una etiqueta `closing` se perdería la intención real. En observación o con un veto, el turno iría a otro manejador y con otras herramientas.
  - El booleano mantiene la ruta idéntica a hoy. Va en las dos rutas del clasificador:
    - en la de etiquetas forzadas, el esquema JSON pasa de `{label}` a `{label, silent}`;
    - en la tipada, `ClassifyResult.silent`.
  - Los proveedores sin salida forzada nunca callan.
- **D3. Vetos sin modelo** (5a), antes de aplicar el booleano:
  - un archivo legible que no es sticker;
  - un texto con `?` o `¿`;
  - una persona al mando;
  - contenido ilegible (va por el Requisito 8).
- **D4. Interruptor `agent_silence_mode`** en `platform_settings`: `off` | `shadow` | `on`.
  - Caché de 300 s en el proceso, como `sale_policy`.
  - Ruta `GET/PUT /admin/platform/agent-silence`, con `require_admin_token` + `require_operator` y auditoría.
  - Control en el panel, junto al de `agent-respond-default`.
  - Por defecto `off`. Con `off`, la etiqueta forzada no pide el booleano: el prompt queda igual que hoy.
- **D5. Descartar se decide en `checkpoint`**, en la sesión abierta, antes de la guarda del enlace de cobro. Se descarta cuando se cumplen las tres condiciones:
  - **Hay algo nuevo.** Sirve cualquiera de estos casos:
    - un entrante sin tomar que abriría turno;
    - un mensaje del turno con `edited_at > claimed_at`;
    - un mensaje del turno con `deleted_at` puesto.
  - **No hubo ningún efecto.** Ninguna herramienta con `side_effects` y no `read_only` acabó en `ok`, sin contar `response.send_interactive`, y no hubo traspaso (`turn_failure.kind == "handoff"`).
  - **El contador lo permite**: `conversations.discard_streak < 2`.
- **D6. El turno retomado lleva un id nuevo.** `_TAKE_SQL` sigue usando el id del primer mensaje en el camino normal. Si ya existe `{id}:turn` con estado `discarded`, usa `uuid4()`.
  - `TurnRef` gana `first_message_id` y `claimed_at`, y `state["inbound_message_id"]` pasa a `first_message_id`.
  - Así no chocan ni `_RECORD_SQL`, ni el cobro `channel:{turn}`, ni las claves de respuesta (research R3). Se prueba el cobro en los dos caminos.
- **D7. Al descartar se programa el turno siguiente** de forma explícita (`turns.reschedule` a ahora más la espera de agrupación), aunque el mensaje nuevo ya tuviera su entrada.
- **D8. La persona al mando se comprueba con una lectura pura**, sin `_load_turn`, que reanuda tomas vencidas y está junto a la puerta del dinero. Se miran:
  - `conversations.agent_active`;
  - `takeover_until > now()`;
  - las pausas del agente, del canal, del cliente y del tenant que ya mira `gate_for`, por las mismas columnas.

  Al enviar se hace la misma lectura pura de la toma y las pausas, en el select que ya existe, y solo en filas `actor_kind='agent'`.
  - El motivo es `human_takeover` cuando hay una toma y `paused` cuando hay una pausa.
  - **Enmienda del 2026-12-11 (implementación):** la escalada propia del turno **sí** apaga `agent_active` cuando el cliente tiene Bandeja (`inbox_lifecycle` y `reception._to_a_person`, con `takeover_context.operator_id = 'agent'`); R6 decía lo contrario. La lectura ignora las tomas del propio agente, al guardar y al enviar, para que su aviso al cliente salga. Lo fijan `test_102_takeover_mid_turn.py` y `test_102_takeover_before_send.py`. La regla vive en un solo sitio: `turns.hold_reason`.
- **D9. Ediciones y borrados, por plataforma.**
  - **WhatsApp:**
    - `unsupported.type=edit` se guarda como `kind='edit'` sin origen, `no_reply_reason='edit'`, contenido vacío y sin turno;
    - si algún día llega el formato con `original_message_id`, se aplica como en Instagram.
    - El borrado: lo primero es capturar uno real (T001); mientras tanto, el mismo tratamiento sin origen.
  - **Instagram y Messenger:**
    - `message_edit {mid, text}` se aplica sobre el original;
    - `is_deleted` vacía el original y pone `deleted_at`. Se lee `deleted_at` **o** `unsent`, así no hace falta rellenar las filas antiguas y se cubren las escritas por código viejo durante el despliegue.
    - Las dos operaciones exigen que el original sea un entrante del **mismo cliente, en el mismo canal y en la misma conversación**.
  - **Enmienda del 2026-12-11 (implementación):** las tres plataformas aplican ediciones y borrados en un solo sitio, el worker (`runtime/message_changes.py`, desde `accept_inbound`). La API los encola como un entrante más (`edit:{mid}:{n}` y `delete:{mid}`), con quien los manda, y `_mark_unsent` desaparece. Motivo: la API no sabe de qué conversación es un mensaje (el borrado de Instagram ni traía remitente) ni guarda filas, y el original puede estar todavía en la cola.
- **D10. Los descartes no dejan motivo en los mensajes.** El turno siguiente les responde. El descarte vive en `turn_effects` (`{turn}:turn` con estado `discarded` y su motivo), en `discard_streak` y en el evento `pipeline.run.done` con `outcome=discarded`.
- **D11. Ilegible.**
  - El turno que solo tiene ilegible lleva una nota de sistema, y su fila saliente guarda `details = {"notice": "unreadable"}`.
  - Si el turno siguiente vuelve a ser solo ilegible y el último mensaje del agente es ese aviso, sin nada legible entre medias, calla con `unreadable_repeat`. No interviene el modelo.
  - Cuenta como ilegible:
    - `kind='unsupported'`;
    - un archivo cuya descarga falló (`media_kind` sin `media_s3_key`);
    - un «ver una vez».
- **D12. La reacción al último mensaje del agente abre turno solo con el modo `on`.**
  - Se marca al entrar (`details.opens_turn = true`).
  - Las demás reacciones conservan su exclusión de siempre (`reaction_target_wamid IS NULL` en `_UNTAKEN_SQL`) y ganan `no_reply_reason='reaction'`.
- **D13. Lo que cambió tras el `/cso` (2026-12-11, `3ae0ecd6`).** El informe está en las notas de la sesión principal (`2026-12-11-cso-102-103.md`). Ningún hallazgo fue CRITICAL, HIGH ni MEDIUM; estos son los tres LOW nuevos y cómo se resolvieron:
  - **Un borrado no quita un archivo compartido.**
    - La fila borrada pierde siempre su `media_s3_key`.
    - El objeto solo se quita del almacén si ninguna otra fila del negocio usa esa clave. La consulta va dentro de la RLS del negocio.
    - La copia «[comprobante]» que una revisión de pago reenvía al revisor comparte la clave, así que la prueba se conserva.
    - Queda una carrera muy estrecha y aceptada: una revisión que se abre a la vez que el borrado puede copiar la clave después de la comprobación.
    - No hay índice sobre `media_s3_key`. Los borrados son raros.
  - **Los interruptores de plataforma comprueban el operador en la API**, no solo en el panel. Los dos `PUT` (`agent-silence` y confirmar `agent-respond-default`) piden un operador habilitado con el permiso `platform`.
    - Un operador deshabilitado recibe `400`, como en todas las rutas del panel (spec 052, R6.3).
    - Un operador sin el permiso recibe `403`.
    - La vista previa del modelo por defecto (`confirm` en falso) pide solo `read`, igual que el panel (spec 079).
    - Las tarjetas del panel no se desactivan para quien no tiene `platform`: las frenan la Server Action y la API.
  - **Una copia de historia, un compartido o un sticker no cuentan como comprobante de pago.** `_recent_receipts` se salta esos `kind`. El filtro va en Python, porque `kind` puede ser nulo.
  - **El SSRF por redirección en las descargas de Meta** (LOW, ya existía; esta rama lo ampliaba a las historias) se arregla antes de `main`. Lo aprobó Luis el 2026-12-11.
    - **Instagram y Messenger.** `MetaSocialClient.download_attachment` (adjuntos, historias y foto de perfil):
      - ya no sigue las redirecciones por su cuenta: lo hace a mano, como mucho tres (`ATTACHMENT_MAX_REDIRECTS`);
      - cada salto pasa `attachment_url_allowed`: `https`, un host de Meta, sin usuario y en el puerto por defecto;
      - el cliente de descargas no lee proxies del entorno.
    - **Por debajo**, el cliente solo se construye en `meta_social_service.new_client`, para la API y para el arranque y el cron del worker. Descarga por `PublicTransport`: solo direcciones públicas, en los puertos 80 y 443. Un barrido impide construirlo en otro sitio.
    - **WhatsApp.** `MetaClient.download_media` ya no seguía redirecciones, pero guardaba el cuerpo de un 3xx como archivo. Ahora:
      - un 3xx es un error;
      - una URL que no es `https` no se pide, para que el token no viaje en claro;
      - no se añadió una lista de hosts: la URL la da Graph tras una llamada autenticada, y restringirla podría cortar todos los medios de WhatsApp si Meta cambia de host.
    - **TikTok.** La imagen entrante se pide a su API, sin redirecciones. `_fetch_link` es saliente y trae un enlace prefirmado propio. No cambia.

## Comprobación de la constitución

*Puerta antes de la Fase 0, vuelta a comprobar después del diseño: verde.*

| # | Principio | ¿Cumple? | Prueba o justificación |
|---|---|---|---|
| I | Aislamiento entre tenants. `tenant_id` del contexto, nunca del llamante | ☑ | Ediciones y borrados buscan el original con RLS **y** con conversación, canal y cliente iguales. Se cierra el hueco de `_mark_unsent` (research R10). Pruebas: `tests/isolation/test_102_edit_delete_scope.py`. El interruptor es de plataforma, sin tenant, y solo lo cambia el operador. |
| II | Corte por superficie de confianza | ☑ | Superficie `0`. Los webhooks y el worker ya existen. La ruta de admin nueva va detrás del token de operador, como las demás de `platform_settings`. |
| III | Lo leído es dato, nunca instrucción | ☑ | El texto editado y los datos estructurados son contenido del cliente, igual que hoy. El contenido no soportado se guarda acotado y nunca se interpreta. Nada se abre ni se sigue (1.6). |
| IV | Acción consecuente con persona y auditoría | ☑ | Cambiar el modo del silencio deja una entrada en `AuditLog` con el operador. Callar o descartar no son acciones sobre terceros: dejan motivo y evento. |
| V | Estados honestos; la ausencia se diseña | ☑ | Cada mensaje sin respuesta lleva su motivo, y la 103 lo enseña. En la consola no hay interruptor del silencio (spec, casos límite). |
| VI | Por API, nunca navegando la consola | ☑ | El interruptor se cambia por la ruta de admin. |
| VII | Test primero, sin `skip` | ☑ | Cada criterio EARS tiene su prueba en `tasks.md`, en rojo antes. La evaluación CE-001 es la prueba del Requisito 4.7. |
| VIII | Licencias | ☑ | Ninguna dependencia nueva. |
| IX | La KB es dueña del porqué | ☑ | `[[research/2026-12-10-responder-cuando-toca]]`. |

### Las tres puertas que comprueba `/speckit-tasks`

| Puerta | Respuesta | Tarea que la cubre |
|---|---|---|
| **Aislamiento** | **Garantía 1 + 8**, con tres casos y un barrido:<br>1. una edición o un borrado con el id de un mensaje de otro cliente del mismo negocio no lo cambia;<br>2. tampoco con el id de un mensaje de otro negocio;<br>3. tampoco con el id de un mensaje saliente.<br>4. **Barrido** (principio I): toda escritura en `messages` que busca por `provider_message_id` filtra también por `conversation_id`.<br>**Garantía 6**: los eventos nuevos llevan el tenant, sin texto. | `tests/isolation/test_102_edit_delete_scope.py`, un caso por punto (T020–T022), y el barrido `test_102_message_writes_scoped.py` (T022a). El barrido de eventos de la 096 (`test_096_closing_events.py`) y el de la 047. |
| **Licencias** | Ninguna dependencia nueva. | No aplica. |
| **Medidor** | Se mantiene el cobro por tokens. Un silencio paga solo la clasificación, un descarte se cobra como turno (5.4) y un sticker deja de pagar visión. | Prueba de cobro del turno descartado y del retomado (D6). Prueba de que un sticker no registra `media.sticker`. |

## Estructura

### Documentación

```text
specs/102-cuando-responder/
├── spec.md · research.md · plan.md · data-model.md · quickstart.md
├── contracts/events.md        # cambios a los contratos de la 096 y la 047
├── checklists/requirements.md
└── tasks.md
```

### Código

```text
apps/api/
├── alembic/versions/0254_messages_kind_and_reasons.py      # columnas, CHECK, discard_streak
├── src/nexus_api/db/models/conversation.py                 # Message.kind/details/…, Conversation.discard_streak, MessageKind, NO_REPLY_REASONS
├── src/nexus_api/api/webhooks/meta.py                      # kind/details al stream; edición sin origen
├── src/nexus_api/api/webhooks/meta_social.py               # message_edit; _mark_unsent con alcance y deleted_at
├── src/nexus_api/services/meta_social_retention.py         # vaciar details y previous_content
├── src/nexus_api/services/agent_silence.py                 # NUEVO: modo del silencio (platform_settings, caché)
├── src/nexus_api/api/admin/platform_settings.py            # GET/PUT /admin/platform/agent-silence
└── tests/{unit,integration,isolation}/…102…                 # NUEVAS
apps/channels/src/nexus_channels/
├── base.py                                                 # InboundMessageKind ampliado, InboundMessage.details/target
├── whatsapp_meta/webhook_adapter.py                        # todos los tipos con sus datos; edit/revoke
└── meta_social/webhook_adapter.py                          # share, story, message_edit
apps/worker/src/nexus_worker/
├── streams/consumer.py · runtime/dispatcher.py             # kind/details al guardar; reacción que abre turno; stickers sin visión; ilegible
├── runtime/turns.py                                        # _UNTAKEN_SQL, id nuevo al retomar, claimed_at, first_message_id
├── runtime/pipeline.py                                     # booleano silent, vetos, nodo silent, comprobación al guardar, historial
├── runtime/model_resolver.py · runtime/llm.py              # ClassifyResult.silent; esquema {label, silent}; topes de tokens
├── runtime/state.py                                        # new_state limpia response/turn_failure/…
├── persistence/messages.py                                 # details del aviso de ilegible
└── streams/outbound.py                                     # no enviar respuestas del agente con la conversación tomada
apps/worker/tests/evals/silence/                            # NUEVO: dataset + informe (CE-001)
apps/admin/src/…/agent-models-section.tsx · lib/backend-models.ts   # control del modo
docs/consola-lite.md · docs/agentes.md · docs/modelos-y-router.md · docs/canales.md · docs/logs.md
specs/047-la-fabrica-de-agentes/spec.md                     # enmienda 1.2, 1.4, 2.3
specs/096-logs-limpios/contracts/events.md                  # valores nuevos
```

## Orden de entrega

1. **Captura (T001).** Un borrado real de WhatsApp en staging. No bloquea nada: el diseño ya cubre «sin origen».
2. **Base:** la migración, el modelo, los tipos y los datos de cada mensaje (Requisito 1, Historia 6), con sus ejemplos.
3. **Sin turno:** ediciones, borrados y reacciones (Requisitos 2 y 3.1), con las pruebas de aislamiento en rojo primero.
4. **Lectura:** el historial sin duplicados (Requisito 7) y los stickers sin visión (3.3).
5. **Al guardar:**
   - la persona al mando (Requisito 6) y el envío;
   - el descarte (Requisito 5), con el id nuevo y el cobro.
6. **Silencio** (Requisito 4):
   - el booleano, los vetos y el nodo;
   - el interruptor con su ruta y su control;
   - la evaluación;
   - la reacción que abre turno (3.2).
7. **Ilegible** (Requisito 8).
8. **Cierre:**
   - los eventos y los contratos (Requisito 9);
   - la enmienda de la 047 y los documentos;
   - `verify.sh` completo;
   - el panel (`verify.sh js`) y las puertas de UI sobre el control del modo;
   - `/cso`, porque entra contenido de fuera nuevo.
9. **Staging:**
   - CE-002, CE-003 y CE-004;
   - una semana en `shadow` para medir antes de `on`, si Luis lo quiere así (el modo lo cambia el operador);
   - CE-001 con los modelos de producción.

## Seguimiento de la complejidad

| Complejidad | Por qué hace falta | Alternativa más simple descartada |
|---|---|---|
| Columna `no_reply_reason` además de `skipped_reason` | Las dos significan cosas distintas: oculto y sin turno, frente a tomado y sin respuesta. Mezclarlas esconde cierres en la Bandeja. | Ampliar `skipped_reason` y cambiar sus cinco lectores: más riesgo y el mismo número de columnas leídas. |
| Id nuevo para el turno retomado | Sin él, el turno retomado choca en `turn_effects` y no se cobra. | Reutilizar el id: rompe el cobro y la idempotencia. |
| Modo `shadow` | Medir con tráfico real sin dejar a nadie sin respuesta. | Solo apagado o encendido: la primera vez que se encienda sería a ciegas. |
