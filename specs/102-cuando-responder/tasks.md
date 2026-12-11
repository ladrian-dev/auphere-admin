---

description: "Tareas de la spec 102: el agente responde solo cuando toca"
---

# Tareas: el agente responde solo cuando toca

**Entrada**: `specs/102-cuando-responder/`, con spec (enmendada el 2026-12-10), research, plan, data-model, contracts y quickstart.

**Pruebas**: obligatorias (constitución §VII). Cada bloque de pruebas se escribe y se ve en rojo antes de implementar.

**Organización**: por historia de la spec.

| Historia | Qué cubre |
|---|---|
| H6 | Tipo y datos de cada mensaje. Es la base: va primero |
| H1 | Ediciones y borrados |
| H2 | Silencio ante un cierre |
| H3 | Lo ilegible |
| H4 | El cliente sigue escribiendo |
| H5 | Una persona al mando |

## Reglas de este repo *(constitución)*

- Cada tarea cita sus requisitos (`_Requisitos: N.m_`).
- Cada tarea entregada se anota así: `Entregado: commit/PR, fecha`.
- **Test primero**: la prueba se escribe, se ve en rojo y solo entonces se implementa. Un test que hace `skip` no cubre nada.
- **Aislamiento**: las garantías 1 y 8 tienen tres tareas en `tests/isolation/test_102_edit_delete_scope.py` (T020 a T022). Una prueba en rojo bloquea el merge.
- **Base propia para pytest**: `NEXUS_DATABASE_URL=…/nexus_test_102` y `NEXUS_REDIS_URL=redis://localhost:6379/14`. El worker se corre con `uv run --with lupa`.
- **Prerrequisito**: el commit del bug `ubicacion-sale-como-texto` (`.claude/commits/2026-12-10-bug-ubicacion.sh`) va antes de tocar `pipeline.py` y `outbound.py`. Sin él, los dos cambios no se pueden separar.

**Rutas abreviadas**: `api/` = `apps/api/src/nexus_api/`, `worker/` = `apps/worker/src/nexus_worker/` y `channels/` = `apps/channels/src/nexus_channels/`.

---

## Fase 1: Preparación

- [ ] **T001** Capturar en staging un borrado real de WhatsApp («eliminar para todos») con un teléfono de prueba (quickstart, paso 1).
  - Con la Fase 2 en staging, el borrado queda guardado como `unsupported` con su `details.raw` (el JSON que mandó Meta, sin pasar por los registros). Se lee de la fila (quickstart, paso 1).
  - Si llega con el id del original, guardarlo anonimizado como `apps/channels/tests/fixtures/meta_webhooks/message_revoke.json` y activar el vaciado en T018.
  - Si no llega, o llega sin id, apuntarlo aquí.
  - Necesita a Luis o un teléfono suyo. No bloquea las demás tareas.
  - _Requisitos: 2.1a, 2.5, 2.7_
- [x] **T002** Preparar el worktree.
  - `uv sync --extra dev` en `apps/api`.
  - Migrar la base `nexus_test_102` hasta `0253_retire_send_location`.
  - Comprobar que estas pruebas pasan antes de tocar nada: `test_outbound_routing`, `test_now_note`, `test_console_context`, `test_096_outbound_outcome` y `test_consumer_coalesce`.
  - _Requisitos: —_
  - Entregado: sin commit, 2026-12-11.

---

## Fase 2: H6, cada mensaje entra con su tipo y sus datos (P1, base)

**Objetivo**: guardar el tipo y los datos de todo lo que llega, sin cambiar lo que lee el modelo.

**Prueba independiente**: un ejemplo de webhook de cada tipo, de cada plataforma, da el `kind` y los `details` esperados. Ningún tipo documentado cae a `unsupported`.

### Pruebas (en rojo primero)

- [x] **T003** `apps/api/tests/integration/test_migration_0254_messages_kind.py`.
  - Comprueba las columnas, los dos CHECK y `discard_streak` con su default.
  - Comprueba que el downgrade las quita.
  - Comprueba que `MessageKind` y `NO_REPLY_REASONS` son iguales a los CHECK.
  - _Requisitos: 1.1, 9.1_
  - Entregado: sin commit, 2026-12-11.
- [x] **T004** [P] `apps/channels/tests/test_102_whatsapp_kinds.py`, con un ejemplo por tipo de WhatsApp:
  - texto, imagen, sticker, audio, vídeo y documento;
  - ubicación (lat, lon, name, address) y contactos (nombre y teléfonos);
  - respuesta de botón, de lista y de botón de plantilla;
  - pedido, reacción, `unsupported/edit` y `unsupported/<otro>`;
  - «ver una vez»: `unsupported` con subtipo `view_once`. Si el webhook no lo distingue, cae en `unsupported` con el tipo que traiga, y también cuenta como ilegible.
  - Cada ejemplo da el `kind` y los `details` de `data-model.md`. Lo no soportado guarda `raw` de 8 KB como mucho. Una ubicación con coordenadas fuera de rango da `unsupported`.
  - _Requisitos: 1.1, 1.2, 1.4_
  - Entregado: sin commit, 2026-12-11.
- [x] **T005** [P] `apps/channels/tests/test_102_meta_social_kinds.py`, con un ejemplo por tipo de Instagram y Messenger:
  - texto e imagen;
  - vídeo, audio, archivo, sticker y `animated_image`;
  - share, `ig_reel`, `story_mention` y respuesta a una historia;
  - `quick_reply`, postback, `message_edit` e `is_deleted`.
  - Un texto que llega con un adjunto desconocido ya no pierde el adjunto: queda como `shared` o `unsupported` con su texto.
  - Las formas salen de la documentación de Meta y se marcan para revisarlas en staging.
  - _Requisitos: 1.1, 1.4_
  - Entregado: sin commit, 2026-12-11.
- [x] **T006** `apps/api/tests/integration/channels/test_102_inbound_kind_persisted.py`. Del webhook al worker, la fila guarda `kind`, `details` y `context_message_id`, y el `content` para el modelo sigue igual que hoy. Ningún registro lleva `raw` ni los `details` (captura de registros en la propia prueba). Un `details` roto o un tipo desconocido no tiran el mensaje.
  - Además, `apps/api/tests/unit/test_102_render_content_golden.py`: la foto, tomada sobre `develop` antes de tocar los adaptadores, del texto que lee el modelo para cada ejemplo. El único cambio deliberado es la ubicación fuera de rango.
  - _Requisitos: 1.1, 1.3, 1.4_
  - Entregado: sin commit, 2026-12-11.
- [x] **T007** `apps/api/tests/integration/channels/test_102_erasure_clears_details.py`. `erase_customer_in_channel` y el borrado vacían `details`, `previous_content` y `edited_at`.
  - _Requisitos: 1.5_
  - Entregado: sin commit, 2026-12-11.
- [x] **T008** `apps/api/tests/integration/channels/test_102_no_fetch.py`. Guardar una ubicación, un enlace compartido o un contacto no hace ninguna petición de red: se comprueba con un cliente HTTP que falla si se le llama.
  - Está en verde desde el principio: hoy nada abre esas direcciones. Es una guarda para que no empiece a hacerlo.
  - _Requisitos: 1.6_
  - Entregado: sin commit, 2026-12-11.

### Implementación

- [x] **T009** Migración `apps/api/alembic/versions/0254_messages_kind_and_reasons.py` y modelos en `api/db/models/conversation.py`:
  - `MessageKind`, `NO_REPLY_REASONS`;
  - las columnas de `Message`;
  - `Conversation.discard_streak`.
  - _Requisitos: 1.1, 9.1_
  - Entregado: sin commit, 2026-12-11.
- [x] **T010** `channels/base.py`: `InboundMessageKind` ampliado e `InboundMessage.details`.
  - `channels/whatsapp_meta/webhook_adapter.py`: todos los tipos de T004. `unsupported` con `type=edit` pasa a `edit` sin origen. Cualquier otro subtipo queda `unsupported` con `details.subtype`: el borrado no se adivina hasta capturarlo (T001).
  - `channels/message_kinds.py`: la única conversión del tipo del cable al de la base (`interactive` → `interactive_reply`). Un tipo desconocido deja la columna vacía.
  - _Requisitos: 1.1–1.4, 2.1a_
  - Entregado: sin commit, 2026-12-11.
- [x] **T011** `channels/meta_social/webhook_adapter.py`: los tipos de T005, con `message_edit` como evento propio. La ruta no lo encola: una edición nunca abre turno (T018 la aplica).
  - _Requisitos: 1.1, 1.4_
  - Entregado: sin commit, 2026-12-11.
- [x] **T011a** Suscribir las ediciones. Hoy no llegan: ni Instagram ni Messenger están suscritos.
  - `INSTAGRAM_FIELDS` gana `message_edit` y `MESSENGER_FIELDS` gana `message_edits` (`channels/meta_social/graph.py`).
  - El chequeo de salud vuelve a suscribir las cuentas ya conectadas (`connect.py`).
  - **Luis**: suscribir los dos campos en el panel de la app de Meta. Instagram no deja suscribirse por API.
  - Sin esto, la decisión 6 no se cumple en ninguna plataforma y CE-002 no se puede comprobar.
  - Fuentes: [Instagram webhooks](https://developers.facebook.com/documentation/instagram-platform/webhooks/examples) y [Messenger webhooks](https://developers.facebook.com/documentation/business-messaging/messenger-platform/webhooks).
  - _Requisitos: 2.1, 2.7_
  - Entregado: sin commit, 2026-12-11.
  - Decisión: los dos campos se piden **encima** de los de siempre (`INSTAGRAM_OPTIONAL_FIELDS`, `MESSENGER_OPTIONAL_FIELDS`), como `feed`. Si Meta rechaza uno, la cuenta se conecta igual y el chequeo de salud nunca la da por enferma: una conexión que falla por las ediciones sería peor que no recibirlas. Prueba: `apps/api/tests/unit/test_102_edit_subscriptions.py`.
  - Pendiente de Luis: activar los dos campos en el panel de la app de Meta.
- [x] **T012** `api/api/webhooks/meta.py`, `meta_social.py`, `worker/streams/consumer.py` y `worker/runtime/dispatcher.py` (`InboundEvent` y `accept_inbound`): llevar `kind` y `details` por el stream y guardarlos.
  - Ruta de TikTok incluida: también publica el tipo.
  - _Requisitos: 1.1, 1.3_
  - Entregado: sin commit, 2026-12-11.
- [x] **T013** `api/services/meta_social_retention.py` y el borrado: vaciar las columnas nuevas.
  - _Requisitos: 1.5_
  - Entregado: sin commit, 2026-12-11.

**Punto de control**: T003 a T008 en verde. Hay que regenerar el esquema de la app solo si cambia alguna ruta: aquí no cambia ninguna.

---

## Fase 3: H1, ediciones y borrados no abren turno (P1)

**Objetivo**: en Instagram, una edición o un borrado se aplican sin turno. En WhatsApp, la edición se registra sin turno.

**Prueba independiente**: quickstart, paso 2 (CE-002).

### Pruebas (en rojo primero)

- [x] **T014** `apps/api/tests/integration/channels/test_102_edits.py`:
  1. edición de Instagram de un mensaje ya respondido: el original guarda el texto nuevo, `previous_content` y `edited_at`; no hay turno;
  2. edición de un mensaje que espera su turno: el turno lee el texto nuevo y responde una sola vez;
  3. varias ediciones: queda la última, y `previous_content` es la penúltima;
  4. edición de WhatsApp sin origen: fila `kind='edit'` con `no_reply_reason='edit'`, sin turno y sin cambiar ningún mensaje;
  5. edición con un id que no está en la conversación: se guarda como no soportada, sin turno.
  - _Requisitos: 2.1, 2.1a, 2.2, 2.4, 3.1_
  - Entregado: sin commit, 2026-12-11.
- [x] **T015** `apps/api/tests/integration/channels/test_102_deletes.py`:
  1. borrado de Instagram: vacía el contenido, los `details` y el archivo guardado, y pone `deleted_at`; no hay turno;
  2. borrado de un mensaje que espera su turno: sale del turno, y si era el único no hay turno;
  3. la Bandeja da por borrado un mensaje con `deleted_at` **o** con `unsent`;
  4. borrado de WhatsApp sin origen: fila `kind='delete'` sin turno.
  - _Requisitos: 2.5, 2.6, 2.7, 3.1_
  - Entregado: sin commit, 2026-12-11.
  - El borrado de Instagram y Messenger ya no se aplica en la API: viaja a la cola con quien lo manda (`delete:{mid}`) y lo aplica el worker (ver T018). `test_endpoint_webhook_meta_social.py` lo comprueba de punta a punta.
- [x] **T016** `apps/worker/tests/unit/test_102_untaken.py`. `_UNTAKEN_SQL` no toma filas con `deleted_at`, con `no_reply_reason` ni reacciones (salvo `details.opens_turn`).
  - _Requisitos: 2.6, 3.1_
  - Entregado: sin commit, 2026-12-11.
  - Va en `apps/api/tests/integration/test_102_untaken.py`: la consulta es SQL y las pruebas unitarias del worker no tienen base.
- [x] **T017** `apps/api/tests/integration/channels/test_102_inbox_event_on_edit.py`. Una edición o un borrado publican `conversation.updated` en `inbox:{tenant}`.
  - _Requisitos: 2.2, 2.5_
  - Entregado: sin commit, 2026-12-11.

- [x] **T022a** `tests/isolation/test_102_message_writes_scoped.py`. **Barrido** de `apps/{api,worker,mcp,channels}/src`.
  - Toda sentencia (SQL o ORM) que escribe en `messages` buscando por `provider_message_id` también filtra por `conversation_id`.
  - El barrido no enumera sitios: los encuentra.
  - Hoy falla en `_mark_unsent`.
  - _Requisitos: 2.8_
  - Entregado: sin commit, 2026-12-11.
  - Alcance: las escrituras que cambian **lo que dice** un mensaje (`content`, `details`, `deleted_at`, `media_*`…), las lecturas `FOR UPDATE` y los `DELETE`. Los acuses de estado de Meta (`meta.py`, `sent`/`delivered`/`read`) quedan fuera: cambian el estado de un saliente nuestro y su id no lo elige un cliente. Se vio en rojo en `meta_social.py` (`_mark_unsent`), que ya no existe.

### Implementación

- [x] **T018** Aplicar ediciones y borrados, en el worker para WhatsApp y en `meta_social.py` para Instagram:
  - buscar el original solo en la misma conversación, canal y cliente, y solo entre los entrantes;
  - escribir `previous_content`, `edited_at`, `deleted_at` y el vaciado;
  - publicar `conversation.updated`;
  - emitir `inbound.outcome` con `no_turn` y `has_target`.
  - El vaciado de WhatsApp con origen solo se enciende si T001 lo confirma.
  - _Requisitos: 2.1–2.8, 9.2_
  - Entregado: sin commit, 2026-12-11.
  - **Cambio de diseño (D9):** ediciones y borrados de las tres plataformas se aplican en un solo sitio, el worker (`runtime/message_changes.py`, llamado desde `accept_inbound`), y no en `meta_social.py`. La API no sabe de qué conversación es un mensaje (el borrado ni siquiera traía remitente), no puede guardar la fila del cambio, y el original puede estar aún en la cola. En el worker la conversación sale del canal y del remitente con la misma regla que un mensaje (`find_person`).
  - La fila del cambio se guarda siempre, sin contenido, con `no_reply_reason` y `details.has_target`: la entrega repetida se reconoce por su id. Un original que no aparece deja `kind='edit'`/`'delete'` con `has_target=false` (no `unsupported`): es lo que dice `data-model.md` y lo que la Bandeja debe enseñar.
  - Un cambio no es un mensaje nuevo: sin acuse de lectura, sin mover `last_inbound_at` ni `last_message_at`, sin reabrir. Alguien sin conversación no crea nada.
  - El archivo del mensaje borrado se borra del almacén tras el commit.
  - El vaciado de WhatsApp con origen queda listo en el mismo camino; el adaptador no produce borrados de WhatsApp hasta que T001 capture uno.
- [x] **T019** `worker/runtime/turns.py`: `_UNTAKEN_SQL` con `deleted_at IS NULL` y `no_reply_reason IS NULL`.
  - _Requisitos: 2.6, 3.1_
  - Entregado: sin commit, 2026-12-11.

### Aislamiento (garantías 1 y 8)

- [x] **T020** `tests/isolation/test_102_edit_delete_scope.py::test_another_customer_same_tenant`: una edición y un borrado con el id de un mensaje de **otro cliente del mismo negocio** no lo cambian.
  - _Requisitos: 2.8_
  - Entregado: sin commit, 2026-12-11.
- [x] **T021** `…::test_another_tenant`: con el id de un mensaje de **otro negocio**, no cambian nada. Se comprueba con RLS y también con el filtro de conversación.
  - _Requisitos: 2.8_
  - Entregado: sin commit, 2026-12-11.
- [x] **T022** `…::test_outbound_message`: con el id de un mensaje **saliente** de la misma conversación, no lo cambian.
  - _Requisitos: 2.8_
  - Entregado: sin commit, 2026-12-11.

---

## Fase 4: el modelo lee cada mensaje una vez y no mira stickers (P1)

### Pruebas (en rojo primero)

- [x] **T023** `apps/worker/tests/unit/test_102_history_once.py`. Con una ráfaga de 3 mensajes, el historial no contiene ninguno de los tres, y el límite del historial se mantiene en mensajes anteriores. `forced_escalation` cuenta lo mismo que antes para una conversación sin ráfaga.
  - _Requisitos: 7.1_
  - Entregado: sin commit, 2026-12-11.
  - Va con T024 en `apps/api/tests/integration/test_102_history.py`: `_load_recent_history` lee la base.
- [x] **T024** `apps/worker/tests/unit/test_102_history_skips_noise.py`. Las reacciones sin turno, las ediciones, los borrados y los no soportados no entran en el historial como marcas sueltas. Un mensaje editado se lee con el texto que quedó.
  - _Requisitos: 3.4_
  - Entregado: sin commit, 2026-12-11.
- [x] **T025** `apps/worker/tests/unit/test_102_sticker_no_vision.py`. Un sticker, solo o con texto, no llama a visión ni registra `media.sticker`. El modelo lo lee como `[sticker]`.
  - _Requisitos: 3.3_
  - Entregado: sin commit, 2026-12-11.

### Implementación

- [x] **T026** `worker/runtime/pipeline.py` (`_load_recent_history`): excluir `current_turn().message_ids`, ampliar la lectura y quitar las marcas de T024.
  - _Requisitos: 3.4, 7.1_
  - Entregado: sin commit, 2026-12-11.
  - Los ids del turno salen del turno en curso (`turns.current_turn()`); se filtran en la consulta, así el límite cuenta mensajes anteriores.
- [x] **T027** `worker/runtime/dispatcher.py` (`_process_media`): saltar los stickers.
  - _Requisitos: 3.3_
  - Entregado: sin commit, 2026-12-11.
  - El modelo lee `[sticker]` en lugar de `[media:sticker]`.

---

## Fase 5: H5 y H4, al guardar la respuesta (P1 y P2)

**Prueba independiente**: quickstart, pasos 3 y 4 (CE-003 y CE-004).

### Pruebas (en rojo primero)

- [x] **T028** `apps/worker/tests/unit/test_102_turn_ref.py`.
  - `TurnRef` lleva `first_message_id` y `claimed_at`, y `state["inbound_message_id"]` es el primer mensaje.
  - Un turno retomado tras un descarte tiene un `turn_id` **distinto** del id del primer mensaje.
  - El camino normal sigue usando ese id.
  - _Requisitos: 5.1, 5.4_
  - Entregado: sin commit, 2026-12-11.
  - `first_message_id` es una propiedad (`message_ids[0]`), no un campo nuevo.
- [x] **T029** `apps/api/tests/integration/test_102_takeover_mid_turn.py`:
  1. tomar el control durante el turno: la respuesta no se guarda, los mensajes quedan con `no_reply_reason='human_takeover'` y sale `pipeline.run.done outcome=gated_mid_turn`;
  2. la pausa del agente, del canal y del cliente dan lo mismo;
  3. **la escalada del propio turno no cuenta**: su respuesta se guarda;
  4. la comprobación no reanuda una toma vencida.
  - _Requisitos: 6.1_
  - Entregado: sin commit, 2026-12-11.
  - **Hallazgo que corrige R6:** con Bandeja, el escalado del propio agente sí apaga `agent_active` (`inbox_lifecycle` y `reception._to_a_person`, con `operator_id='agent'`). La comprobación ignora las tomas del propio agente (D8, enmienda).
- [x] **T030** `apps/api/tests/integration/channels/test_102_takeover_before_send.py`.
  - Una respuesta del agente pendiente, con la conversación ya tomada, queda `failed` con `human_takeover` y `outbound.outcome=human_takeover`.
  - Con el agente, el canal o el cliente en pausa: `failed` con `paused`.
  - Los mensajes de una persona, del sistema o de una plantilla salen.
  - Se añade el caso a `CONTRACT_OUTCOMES`.
  - _Requisitos: 6.2_
  - Entregado: sin commit, 2026-12-11.
  - También en `test_096_outbound_outcome.py` (18 resultados) y en el contrato 096 §2.
- [x] **T031** `apps/api/tests/integration/test_102_discard.py`:
  1. llega un mensaje durante el turno y no hubo efecto: no se guarda nada, `discard_streak` sube a 1, `{turn}:turn` queda `discarded` con `reason=new_message` y el turno siguiente responde a los dos mensajes con un id nuevo;
  2. la edición o el borrado de un mensaje del turno descartan igual;
  3. con una reserva, un cobro, un envío de archivo, la escalada o un recordatorio hechos en el turno, **no** se descarta;
  4. un componente interactivo del propio turno no impide descartar;
  5. con dos descartes seguidos, el tercero sale;
  6. el contador vuelve a 0 al guardar una respuesta;
  7. nada del borrador llega al cliente.
  - _Requisitos: 5.1, 5.2, 5.3, 5.5_
  - Entregado: sin commit, 2026-12-11.
  - Un fallo de escritura (estado no `ok`) no cuenta como efecto; un `llm_failed` sí (la conversación ya pasa a una persona).
- [x] **T032** `apps/worker/tests/unit/test_102_discard_billing.py`. El turno descartado publica su uso con su propio `turn_id` y se cobra. El retomado lleva otra clave `channel:{turn}` y también se cobra.
  - _Requisitos: 5.4_
  - Entregado: sin commit, 2026-12-11.
- [x] **T033** `apps/worker/tests/unit/test_102_discard_reschedules.py`. Al descartar, el turno siguiente se programa en la cola aunque el mensaje nuevo ya tuviera su entrada.
  - _Requisitos: 5.1_
  - Entregado: sin commit, 2026-12-11.
  - También el camino en línea (sin ventana).

### Implementación

- [x] **T034** `worker/runtime/turns.py`:
  - `TurnRef.first_message_id` y `claimed_at`;
  - id nuevo al retomar un turno descartado;
  - `finish_turn` respeta `discarded`;
  - una función para descartar: soltar los mensajes, subir el contador, marcar el turno y reprogramar.
  - `worker/runtime/dispatcher.py`: `inbound_message_id`.
  - _Requisitos: 5.1, 5.4_
  - Entregado: sin commit, 2026-12-11.
  - La reprogramación la hace el consumidor (`_execute_due_turn` y el camino en línea), que es quien tiene la cola; `turns.discard` suelta, cuenta y marca en la transacción del guardado.
- [x] **T035** `worker/runtime/pipeline.py` (`checkpoint`), en la sesión abierta y antes de la guarda del enlace de cobro:
  1. una lectura pura de la toma y de las pausas;
  2. la comprobación de lo nuevo (D5);
  3. la decisión de qué herramientas cuentan como efecto (`side_effects`, no `read_only` y fuera `response.send_interactive`).
  - Al guardar una respuesta o al callar, el contador vuelve a 0.
  - _Requisitos: 5.1–5.3, 5.5, 6.1_
  - Entregado: sin commit, 2026-12-11.
  - `turns.hold_at_checkpoint`, con el candado `turn:{conv}` en la misma transacción; `turn_hold` en el estado (y `new_state` lo limpia).
- [x] **T036** `worker/streams/outbound.py` (`_send_one`): leer la toma y las pausas en el select y aplicarlas solo a `actor_kind='agent'`, con `human_takeover` o `paused`. Añadir los dos a `_POLICY_OUTCOMES`.
  - _Requisitos: 6.2_
  - Entregado: sin commit, 2026-12-11.
  - La toma y las pausas van en el mismo select; `turns.hold_reason` es la regla única para el guardado y el envío.

---

## Fase 6: H2, callar ante un cierre (P1)

**Prueba independiente**: CE-001 (evaluación) y quickstart, paso 5.

### Pruebas (en rojo primero)

- [x] **T037** `apps/worker/tests/unit/test_102_classify_silent.py`:
  - en la ruta de etiquetas, el esquema pasa a `{label, silent}` solo si el modo no es `off`; con `off`, la petición es idéntica a la de hoy;
  - en la ruta tipada, `ClassifyResult.silent` tiene `False` por defecto;
  - un fallo o un proveedor sin salida forzada dan `silent=False`;
  - los topes de tokens dejan sitio al campo.
  - _Requisitos: 4.4, 4.5_
  - Entregado: sin commit, 2026-12-11.
  - Con `off`, o sin hechos del turno, la petición es la de hoy byte a byte (prompt, esquema y tope de 64). En una cadena mixta, el prompt se elige modelo a modelo: el que no tiene salida forzada recibe la petición de hoy, sin la regla del cierre. Un `silent` que no sea exactamente `true` es `false`, con la etiqueta intacta. En la ruta tipada, `silent` solo se cree si el despliegue que contestó tiene salida estricta; si no, ni se cuenta como pedido.
- [x] **T038** `apps/worker/tests/unit/test_102_silence_route.py`:
  - con `on` y `silent=True` sin veto, el turno termina sin respuesta y sin disculpa, los mensajes quedan con `no_reply_reason='closing'` y sale `pipeline.run.done outcome=silent`;
  - con `shadow`, responde por la misma ruta y con las mismas herramientas que con `off`, y emite `turn.silence_decision applied=false`;
  - los vetos funcionan: un archivo legible o un `?` anulan el silencio;
  - con una persona al mando no se decide nada;
  - `new_state` limpia `response`, `turn_failure`, `interactive_payload` e `intent`.
  - _Requisitos: 4.1–4.3, 4.5a, 4.8_
  - Entregado: sin commit, 2026-12-11.
  - Lo que necesita base (los motivos, el registro del turno, el contador, `pipeline.run.done` y la persona al mando) va en `apps/api/tests/integration/test_102_silence_route.py`, como en T016 y T023.
  - `turn.silence_decision` sale en cada turno en que se pidió `silent` (modo `shadow` u `on` y un modelo al que se le puede pedir), también con `silent=false`: así la observación mide los dos lados. `vetoed` es `silent` y un veto; `veto` dice cuál (por orden: `unreadable`, `media`, `question`). Una escalada nunca calla.
  - El Playground, las pruebas del agente y el aviso al dueño no llevan hechos del turno: nunca se les pide `silent` y nunca callan.
- [x] **T039** `apps/api/tests/integration/test_102_silence_switch.py`:
  - `GET/PUT /admin/platform/agent-silence` con token de operador;
  - un modo inválido da 422;
  - el cambio queda en la auditoría;
  - el worker ve el valor nuevo en menos de 300 s, o al momento con `invalidate()`;
  - sin la clave, el modo es `off`.
  - _Requisitos: 4.6_
  - Entregado: sin commit, 2026-12-11.
  - Sin `X-Operator-Id` la ruta da 400, como las demás de operador.
- [x] **T040** `apps/api/tests/integration/channels/test_102_reaction_opens_turn.py`:
  - con `on`, un 👍 al último mensaje del agente abre turno: responde si ese mensaje preguntó algo y calla si no;
  - con `off` o `shadow` no abre turno, como hoy;
  - un 👍 a un mensaje anterior nunca abre turno;
  - toda reacción que no abre turno queda con `no_reply_reason='reaction'`.
  - _Requisitos: 3.2_
  - Entregado: sin commit, 2026-12-11.
  - Límite conocido (D12 no lo trata): con `on`, si al clasificador de ese agente no se le puede pedir `silent` (modelo sin salida forzada, despliegue sin salida estricta) o la llamada falla, la reacción que abrió turno recibe respuesta (4.4). En `shadow` tampoco queda registro para esos agentes.
  - «El último mensaje del agente» es la última respuesta entera: cualquier fila saliente del agente con el mismo `turn_id` que la última (texto y componente). Retirar una reacción nunca abre turno. Una entrega repetida decide por la fila guardada (`details.opens_turn`), no por el modo de ese momento. El modelo lee la reacción como `[reaction:👍]`, sin el id del mensaje.
- [x] **T041** `apps/worker/tests/evals/silence/`:
  - un conjunto de 40 cierres o más y 60 casos o más que piden respuesta, en varios sectores, en español y en inglés, con el último mensaje del agente como contexto;
  - el informe tiene el formato de `api/services/evals/companion/report.py`;
  - umbrales: 90 % o más de silencio en los cierres y 0 silencios indebidos, después de los vetos;
  - se corre con `-m evals --live` en las dos rutas, para cada modelo que clasifica en producción (se leen del panel antes de correrla);
  - el marcador `evals` y la opción `--live` se registran en el `conftest` del worker. Sin `--live`, la evaluación se salta **sin contar como prueba**, así `ci` nunca llama a un modelo real. Es la misma pauta que `apps/api/tests/evals/companion`.
  - _Requisitos: 4.7, CE-001_
  - Entregado: sin commit, 2026-12-11.
  - 106 casos (44 cierres y 62 que piden respuesta, 68 en español y 38 en inglés, 25 sectores). Sin `--live` las pruebas `evals` se quitan de la recogida (`deselected`); las de la forma del conjunto y las cuentas del informe corren siempre. El informe (`report.py`) mide los dos números, como R1. La ruta tipada va directa al modelo con el mismo prompt y el mismo esquema estricto: mide eso, no la elección del despliegue del catálogo. Los modelos, con `NEXUS_SILENCE_EVAL_MODELS`; por defecto, la cadena del worker.

### Implementación

- [x] **T042** `worker/runtime/model_resolver.py`, `llm.py` y `pipeline.py`:
  - `silent` en las dos rutas del clasificador, con el prompt que define un cierre y «ante la duda, no»;
  - los vetos;
  - el nodo `silent` del grafo;
  - el salto de la disculpa.
  - `worker/runtime/state.py`: el reinicio del estado.
  - _Requisitos: 4.1–4.5a, 4.8_
  - Entregado: sin commit, 2026-12-11.
  - `llm.classify_turn` (la ruta de etiquetas con `silent`; `classify` delega en ella) y tope de 96 cuando se pide. `ClassifyResult.silent` fuera del esquema de hoy y `ClassifySilenceResult` con todas las propiedades obligatorias. `SILENCE_RULE` va detrás de los prompts de hoy, sin tocarlos. El despachador calcula los hechos del turno y lee el modo una vez (`turn_content`); el nodo `silent` va de `classify` a `checkpoint`, que deja los motivos en los mensajes del turno y termina con `turn_hold={"outcome": "silent"}` después de comprobar la toma (fase 5). El registro del turno queda en `done` con su motivo, el contador de descartes vuelve a 0 y el consumidor no reprograma nada. El resumen del operador se guarda para el turno siguiente. Una derivación de Recepción siempre responde.
  - «Archivo legible» (veto `media`) incluye cualquier dato nuevo que no es texto: ubicación, contacto, respuesta a un botón, pedido, publicación o historia. Un sticker y una reacción no.
  - `tests/unit/test_router_policy.py` cambia una comprobación: las obligatorias se comparan con las propiedades del esquema, no con los campos del modelo, porque `silent` es un campo y está fuera del esquema de hoy.
- [x] **T043** `api/services/agent_silence.py` (modo y caché), `api/api/admin/platform_settings.py` (la ruta) y el vocabulario de auditoría, si hace falta. En el panel, el control en `agent-models-section.tsx` y `lib/backend-models.ts`, con su prueba de Vitest.
  - _Requisitos: 4.6_
  - Entregado: sin commit, 2026-12-11.
  - API: `services/agent_silence.py` y `GET/PUT /admin/platform/agent-silence` (operador, auditoría `admin.platform.agent_silence_mode` con `tenant_id` nulo). La frase de auditoría va en la migración `0255_agent_silence_audit_words` (corrige lo que se dijo al principio: toda acción escrita necesita su frase, lo exige `test_every_action_the_code_writes_has_a_sentence`). Panel: la tarjeta «Callar ante un cierre» va en **Modelos**, debajo del modelo por defecto (`models/agent-silence.tsx`), no en `agent-models-section.tsx`: el modo es de toda la plataforma, no de un agente. Encender pide confirmación con el aviso de 4.7.
- [x] **T044** `worker/runtime/dispatcher.py`: la reacción que abre turno (`details.opens_turn`), solo con el modo `on`. Las demás quedan con `no_reply_reason='reaction'`.
  - _Requisitos: 3.2_
  - Entregado: sin commit, 2026-12-11.
- [ ] **T045** Correr T041 en local con `--live` y apuntar las cifras aquí. Si no llega al umbral, el modo se queda en `shadow` en producción (4.7).
  - _Requisitos: 4.7_
  - Pendiente (2026-12-11): no hay credenciales de modelo en este entorno (ni `ANTHROPIC_API_KEY`, ni `OPENAI_API_KEY`, ni `LITELLM_PROXY_API_BASE`), así que no se corrió y no hay cifras. Comando: `cd apps/api && uv run --with lupa pytest ../worker/tests/evals/silence -m evals --live -s`. Por defecto usa la cadena del código (`anthropic/claude-haiku-5-5` y `openai/gpt-5.6-sol`); con los modelos que el panel diga, `NEXUS_SILENCE_EVAL_MODELS`. Hasta tener las cifras, producción no pasa de `shadow`.

---

## Fase 7: H3, lo ilegible recibe un solo aviso (P2)

### Pruebas (en rojo primero)

- [x] **T046** `apps/worker/tests/unit/test_102_unreadable.py`:
  1. con un turno que solo trae ilegible (no soportado, «ver una vez» o una descarga fallida), la nota de sistema pide avisar y no suponer, y la fila saliente guarda `details.notice='unreadable'`;
  2. si se repite tras ese aviso sin nada legible entre medias, el agente calla con `unreadable_repeat`;
  3. con un turno mixto, la nota pide responder a lo legible y mencionar lo otro.
  - _Requisitos: 8.1–8.3_
  - Entregado: sin commit, 2026-12-11.
  - Lo que lee la base (la marca en la fila, el aviso anterior, el silencio por repetición) va en `apps/api/tests/integration/test_102_unreadable.py`.

### Implementación

- [x] **T047** `worker/runtime/dispatcher.py` y `pipeline.py`: la clasificación de lo ilegible, la nota, la marca en la fila saliente (`persistence/messages.py`) y el silencio por repetición.
  - _Requisitos: 8.1–8.3_
  - Entregado: sin commit, 2026-12-11.
  - Ilegible: lo no soportado (también «ver una vez») y un archivo sin descargar o sin lectura (sin nota o con `[media-processing-error]`); el pie de un archivo se lee aunque el archivo no. La nota es un mensaje de sistema propio, detrás de la directiva del turno y antes de la regla de idioma; no va en el addendum, que cuenta como efecto y nunca dejaría descartar. La marca se pone en `checkpoint` sobre las filas que devuelve `persist_outbound_message`, sin tocar `persistence/messages.py`. «Repetición»: la última respuesta del agente lleva `details.notice='unreadable'` y desde entonces no llegó nada legible fuera del turno. Va en cualquier modo: el Requisito 8 no está detrás del interruptor del silencio.

---

## Fase 8: motivos, eventos y cierre

- [x] **T048** Contratos:
  - `specs/096-logs-limpios/contracts/events.md` con los valores y la sección `turn.silence_decision` de `contracts/events.md`;
  - el barrido de campos (`test_096_closing_events.py`) en verde;
  - `test_096_outbound_outcome.py` con el caso `human_takeover`.
  - _Requisitos: 9.2_
  - Entregado: sin commit, 2026-12-11.
  - `inbound.outcome` (`has_target`, `no_turn` `edit`/`delete`), `pipeline.run.done` (`silent`, `discarded` con `streak`, `gated_mid_turn`), `outbound.outcome` (`human_takeover`, `paused`, con prueba en `test_096_outbound_outcome.py`) y los eventos `turn.discarded` y `turn.silence_decision`, en el contrato de la 096. El barrido de campos, en verde. `turn.silence_decision` sale también con `silent=false` (enmienda en el contrato de la 102).
- [x] **T049** Enmendar `specs/047-la-fabrica-de-agentes/spec.md`: los requisitos 1.2, 1.4 y 2.3, que remiten a la 102.
  - _Requisitos: —_
  - Entregado: sin commit, 2026-12-11.
  - Criterios 1.2, 1.4 y 2.3 enmendados en su sitio, más una línea en la lista de enmiendas de la 047.
- [x] **T050** Documentación, en el mismo commit que el código que describe:
  - `docs/consola-lite.md`: la cola de turnos, el descarte y la Bandeja;
  - `docs/agentes.md`: el clasificador y el silencio;
  - `docs/modelos-y-router.md`: `ClassifyResult` y la etiqueta;
  - `docs/canales.md`: ediciones y borrados por plataforma;
  - `docs/logs.md`: los eventos.
  - _Requisitos: —_
  - Entregado: sin commit, 2026-12-11.
  - consola-lite (la cola de turnos: descarte, toma a mitad, envío, silencio), agentes §13, modelos-y-router (la decisión de callar), canales (ediciones y borrados) y logs (eventos de la 102), cada uno en el commit de su código.
- [x] **T051** Verificar:
  - `./scripts/verify.sh lint`, `py` y `js` (por el panel);
  - el aislamiento completo;
  - las cuatro puertas de UI sobre el control del modo en el panel: estados, a11y, responsive y tokens;
  - `/cso` sobre el contenido de fuera nuevo (webhooks y `raw`).
  - _Requisitos: —_
  - Entregado: sin commit, 2026-12-11.
  - Todo en verde sobre d0dc8d28 (base propia nexus_test_102). lint: verde. py: API 13606 (con el aislamiento completo), worker 1556, canales 242, mcp 450 y renderer 189. js: consola 3329, panel 1208, @nexus/ui, companion-ui y desktop, y los dos next build. mobile: 1150 pruebas en 80 suites. Las 798 saltadas de la API son a propósito: el contrato OpenAPI salta las rutas que no son de partners, y release necesita NEXUS_RELEASE_API_URL. Puertas del control del modo: dos 🔴 arreglados (39a9aefd y el desbordamiento de la burbuja, e44dedfa). /cso: ni CRITICAL, ni HIGH, ni MEDIUM; los tres LOW nuevos, arreglados en 3ae0ecd6; para Luis queda el SSRF por redirección (LOW, ya existía).
  - `/cso` acotado (2026-12-11) a lo que cambió después de la primera revisión: los permisos de `3ae0ecd6`, el borrado que comprueba la clave, `_lost_story` y `useHeaders` de la app. Ni CRITICAL, ni HIGH, ni MEDIUM, ni LOW; 53 pruebas en verde en `nexus_test_102b`. Quedan tres INFO:
    - la historia lleva en `details.url` el enlace firmado de Meta hasta la consola y la app, como pide el contrato de la 103. Es del propio negocio;
    - `X-Operator-Id` dice quién es el operador, no lo demuestra (ADR-034). Ya era así antes;
    - un comentario de la app decía que no se escribe nada en disco. Está corregido: «Abrir» guarda el archivo, nunca el token, en la caché para la hoja de compartir.
  - **SSRF por redirección, arreglado (2026-12-11, aprobado por Luis).**
    - Las descargas de Instagram y Messenger comprueban el host en cada salto, como mucho tres, y descargan por `PublicTransport`.
    - WhatsApp no sigue un 3xx ni lo guarda, y solo pide URL `https`.
    - Pruebas en rojo primero: `apps/channels/tests/test_103_attachment_redirects.py` (18) y `apps/api/tests/unit/test_103_download_transport.py` (3, con el barrido que encontró el cron `meta_social_cron.py`).
    - Detalle en D13 del plan.
- [ ] **T052** Staging: los pasos 1 a 6 del quickstart, con CE-002, CE-003 y CE-004 anotados.
  - El modo `on` en producción lo decide Luis con las cifras de T045 y de la observación.
  - CE-005 y CE-006 se miden después de pasar a producción.
  - _Requisitos: CE-002–CE-006_

## Dependencias

- **Bloqueo inicial**: la Fase 2 bloquea todo lo demás.
- **Fases 3 y 4**: pueden ir en paralelo, porque no comparten ficheros salvo `pipeline.py`, que se toca en tramos distintos.
- **Fase 5**: necesita T019. T034 va antes que T035.
- **Fase 6**: necesita la Fase 5 (el contador vuelve a 0 al callar, y el nodo pasa por `checkpoint`).
- **Fase 7**: necesita el nodo `silent` (T042).
- **T001**: no bloquea nada. Solo activa el vaciado de WhatsApp con origen.
