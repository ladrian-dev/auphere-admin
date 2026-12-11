# Investigación: spec 102, el agente responde solo cuando toca

Datos del código leídos en `develop` 4a3b8ef0 (worktree `102-cuando-responder`), 2026-12-10. Las rutas abrevian `apps/<x>/src/nexus_<x>/` como `<x>/`. Las líneas cambian con cada commit: sirven para encontrar el sitio, no como contrato.

## R1. Migraciones y la fila `messages`

- **Cabeza de Alembic**: `0252_center_calendar`. El arreglo de la ubicación añade `0253_retire_send_location`, así que la 102 empieza en `0254`. Convención de cada migración:
  - fichero `NNNN_slug.py`;
  - docstring con `Revision ID / Revises`;
  - `revision` igual al nombre del fichero;
  - prueba en `apps/api/tests/integration/test_migration_NNNN_*.py`.
- `messages` está particionada por rango de `created_at` (0063). El índice único de `provider_message_id` es `(provider_message_id, created_at)`, así que no impide duplicados entre particiones. La deduplicación real es `_PRIOR_INBOUND_SQL` (`worker/runtime/dispatcher.py:324`).
- **`ck_messages_media_kind`** (0019:160) admite `audio, image, document, video, sticker, location, contacts`. Su espejo en Python es `MediaKind` (`api/db/models/conversation.py:47`).
- **`skipped_reason`** (`String(40)`, 0136) no tiene CHECK. Hoy solo se escriben dos valores:
  - `not_admin`: `dispatcher.py:940`;
  - `opted_out`: `dispatcher.py:463`.
  - `reaction` nunca se guarda. Solo se registra como motivo `no_turn` (`dispatcher.py:282`), y las reacciones salen de la cola por `reaction_target_wamid IS NULL`.
- **`skipped_reason` hoy quiere decir «callado y oculto».** Si la 102 escribiera ahí sus motivos nuevos, esconderían mensajes. Cinco sitios lo leen:
  - `api/services/inbox_view.py:116` (`_not_silenced`): esconde de la Bandeja todo lo que lo tiene, salvo `opted_out`;
  - `api/services/console_home.py:225`: lo cuenta como «sin responder»;
  - `push_fanout.py:260`, `improvement/corrections.py:165` y `worker/runtime/turns.py:174`: filtran por `IS NULL`.
- **Columnas útiles de `messages`**:
  - `turn_id` (378);
  - `interactive_payload` (338). En los entrantes de IG/Messenger hace de marca de «anulado», `{"unsent": true}`, y la lee `inbox_view.py:900`;
  - `context_message_id` (329). Lleva también el prefijo `comment:`. En los entrantes, el webhook ya rellena la cita: `meta.py:611` y `whatsapp_meta/webhook_adapter.py:627`;
  - `reaction_emoji` y `reaction_target_wamid` (323);
  - `failure_code` (String(20)), `last_error`, `failed_at` y `attempts`;
  - `MessageStatus`: `pending, sent, delivered, read, failed`.
- **Listas cerradas existentes, como patrón**: `WAITING_REASONS` con `ck_conversations_waiting_reason`, redefinida en `0229_agenda_from_agent.py:67-90` (drop y re-add con `NOT VALID`), y `MESSAGE_ORIGINS`.

## R2. El clasificador

- **`ClassifyResult`** (`worker/runtime/model_resolver.py:823`) tiene `intent`, `needs_tools`, `risk`, `complexity`, `language` e `intents`. Es `extra="forbid"` y frozen. `CLASSIFY_SCHEMA` está en 843.
- **Hay dos caminos.**
  - **Etiquetas**, el de los agentes de hoy (`pipeline.py:1575-1606`):
    - llama a `llm.classify(labels=VALID_INTENTS)`, y con Anthropic/OpenAI fuerza el JSON `{"label": enum}` (`llm.py:536`);
    - el prompt es `_CLASSIFY_LABEL_PROMPT` (`pipeline.py:211`);
    - los significados de cada etiqueta están en `_INTENT_MEANINGS` (187);
    - límites de tokens: `CLASSIFY_ON_ANTHROPIC max_tokens=32` y `FORCED_LABEL_MAX_TOKENS=64` (`llm.py:513-520`).
  - **Tipado** (`_classify_routed`, `pipeline.py:1187`): solo con `model_policy` o un despliegue `classify` certificado. Usa `complete_structured(output=ClassifyResult)`.
- **Si falla, responde**: un fallo da `""`, que pasa a `fallback`, y el turno responde (ya cumple el requisito 4.4).
- **El clasificador ve el historial**: `classification_messages` (`pipeline.py:229`) lo pasa a líneas `[customer]`/`[assistant]`. Ve el último mensaje del agente.
- **Grafo**: `build_pipeline` (`pipeline.py:3872`), con la arista condicional `{intent: intent for VALID_INTENTS}`. Todos los manejadores van a `grade_outcome → ucm_formatter → checkpoint → END`. `checkpoint` ya no escribe filas si el texto está vacío y no hay componente (3708-3718).
- **Trampa: el estado pasa de un turno al siguiente.** `state.new_state` (`state.py:194`) no limpia `response`, `turn_failure`, `interactive_payload`, `intent` ni `route`, y el checkpointer de Postgres restaura el turno anterior. Un camino que se salte el manejador arrastraría la respuesta anterior a `_run_outcome` (`dispatcher.py:1504`).
- **La disculpa**: `_apology` (`pipeline.py:1436`). En 2594-2602 sustituye una respuesta vacía y marca `turn_failure=empty_response`.

## R3. La cola de turnos y `turn_effects`

- **`claim_turn`** (`worker/runtime/turns.py:225`):
  - toma `pg_advisory_xact_lock("turn:{conv}")`;
  - `_RUNNING_SQL` (142) busca un turno vivo. Con el arriendo vigente devuelve `busy`. Con el arriendo vencido reintenta con el mismo `turn_id` y los mismos mensajes;
  - si no hay turno vivo, `_UNTAKEN_SQL` (166) toma los entrantes con `turn_id IS NULL`, `reaction_target_wamid IS NULL` y `skipped_reason IS NULL`, de los últimos 15 minutos;
  - `_TAKE_SQL` (180) pone en `turn_id` **el id del primer mensaje** (286);
  - `_RECORD_SQL` (195) inserta `{turn}:turn`.
- `finish_turn` (315) escribe `done`, `gated` o `failed`. `release_for_retry` está en 328.
- `TurnRef` (87-108) no guarda cuándo se reclamó el turno.
- **Con `busy`, quien llama reprograma**: `dispatcher.py:1564` y `turns.reschedule` (451).
- **Qué filas escribe cada turno en `turn_effects`**:
  - `{turn}:turn`;
  - `{turn}:reply:{n}`, desde `claim_reply` (203), en la misma transacción que la fila saliente;
  - `{turn}:{tool}:{n}`, desde `tool_once` (108), para cada herramienta con `side_effects`;
  - `{turn}:{sufijo}`, desde `claim_key`.
- **Qué herramientas pasan por `tool_once`** (`pipeline.py:2508`, `scoped_registry.is_side_effecting`): reservas y booking, cobros, WooCommerce, todas las `notification.send_*`, `response.send_interactive`, la escalada, `consult_owner` y el traspaso a recepción. También `booking.check_availability`, `client.update_preferences` y `notification.schedule_reminder`.
- **Trampa: un turno retomado no puede reutilizar su id.** Si los mensajes de un turno descartado vuelven a `turn_id NULL` y se reclaman, el turno nuevo tendría el mismo id. Eso rompe tres cosas:
  - el INSERT de `_RECORD_SQL` choca con la clave única;
  - el cobro `channel:{turn}` se deduplica y el turno nuevo no se cobra;
  - chocan las claves de respuesta y de herramientas, y la exclusión del historial.

## R4. Guardar la respuesta (`checkpoint`)

- **`checkpoint`** (`pipeline.py:3640`) guarda dentro de `tenant_scoped_session` (3692). Por orden:
  - la guarda del enlace de cobro (3699);
  - el texto (3719);
  - el componente (3751);
  - `publish_inbox_event` (3769), que se lanza siempre.
- **Cuándo comprobar el descarte**: un punto para comprobarlo es justo después de 3693. Si en ese momento `_UNTAKEN_SQL` devuelve filas, llegaron después de reclamar el turno, porque la reclamación toma todo lo no tomado bajo el candado.
- **`persist_outbound_message`** (`worker/persistence/messages.py:282`):
  - `claim_reply` devuelve la fila previa en los reintentos (327-331);
  - también la usa el aviso de espera de la puerta (`dispatcher.py:980`, `actor_kind="system"`).
- **El turno actual** es el contextvar `turns.current_turn()`. Lo pone `run_turn → turn_scope` (`dispatcher.py:1191`).
- `state["inbound_message_id"] = ref.turn_id`, es decir, el primer mensaje (`dispatcher.py:1429`).

## R5. Cobro

- La admisión (`money_and_model_gate`, `dispatcher.py:671`) solo comprueba, no cobra.
- `usage_turn(turn_id)` envuelve todo `pipeline.ainvoke` (`dispatcher.py:1465`). Cada llamada al modelo se registra y se cobra (`worker/metering/collector.py`, `consumer.py:485`) con la clave `channel:{turn}`, y el cobro va por tokens.
- **Un turno que no guarda respuesta se cobra igual.**
  - Un silencio decidido al clasificar paga solo la clasificación.
  - Un borrador descartado se cobra como turno, siempre que la retoma tenga otro `turn_id` (R3).

## R6. Persona al mando y envío

- **`_load_turn`** (`dispatcher.py:726`):
  - vence la toma y **reanuda** sola (825-833);
  - pasa `agent_active` a `TurnFacts` (857);
  - `gate_for` (630) devuelve `human_takeover` (665).
  - Por eso no se puede volver a llamar al guardar: tiene efectos.
- **La toma** se hace en `api/services/conversation_control.py`: `pause` (52) y `resume` (76).
- **`_send_one`** (`worker/streams/outbound.py:715`):
  - su select (729-744) ya une `Conversation`;
  - patrón de fallo (761-768): `FAILED`, `failure_code` y `_write_outcome`;
  - `_POLICY_OUTCOMES` (125) va en `info`; el resto, en `warning`.
- `_dispatch_message` lo usan WhatsApp, Instagram y Messenger: un solo punto de envío.

## R7. Interruptores de plataforma sin desplegar

- Tabla `platform_settings` (0231): `key`, `value jsonb`, `updated_at`, `updated_by`. Sin RLS y sin modelo ORM.
- Ejemplos a copiar:
  - `api/metering/sale_policy.py:69-110`: caché `CACHE_TTL_S=300` con `invalidate()`;
  - `api/services/agent_respond_default.py`;
  - `api/api/admin/platform_settings.py`: `require_admin_token` + `require_operator`, con auditoría;
  - en el panel: `agent-models-section.tsx`.
- No hay otra tabla de interruptores ni parámetros SSM leídos en caliente.

## R8. Catálogo de eventos

- **Contratos**:
  - `specs/096-logs-limpios/contracts/events.md`: §1 `inbound.outcome` (motivos `no_turn`), `pipeline.run.done` y §2 `outbound.outcome`;
  - `specs/047-la-fabrica-de-agentes/contracts/events.md` §5.
- **Barridos**:
  - `tests/isolation/_event_sweep.py`;
  - `test_49_new_events_carry_tenant_and_agent.py`;
  - `test_096_closing_events.py`: campos, no valores;
  - `test_096_log_call_names.py`, `test_096_logs_carry_no_message_text.py` y `test_096_logs_carry_no_customer_id.py`;
  - `tests/integration/channels/test_096_outbound_outcome.py` (`CONTRACT_OUTCOMES`): exige un caso por resultado.
- **Reglas al emitir**: nombre literal, `tenant_id=` explícito, sin `text`, `content` ni `count`, y los recuentos en `*_count`.

## R9. Evaluaciones

- Las evaluaciones de agente (`api/services/evals/`) son por tenant y viven en la base.
- **La plantilla para la CE-001 es la del Companion**:
  - `api/services/evals/companion/`: `dataset.py`, `dataset/*.json` y `report.py`, con umbrales de falso positivo y de recall (35-39);
  - `pytest -m evals` en `apps/api/tests/evals/companion/`;
  - `scripts/companion_evals.py --live`.
- No existe ninguna evaluación de la calidad del clasificador.

## R10. Adaptadores de webhook

- **WhatsApp** (`channels/whatsapp_meta/webhook_adapter.py`): `edit` y `revoke` caen a `return None, {}` (810) y se marcan `UNSUPPORTED` (634). Después `meta.py:1083` escribe `[unsupported:edit]`.
  - El único ejemplo real del repo es `message_unsupported_error.json` (131051, `unsupported.type: "edit"`).
  - **Hay que capturar en staging una edición y un borrado reales antes de dar por buena su forma.**
  - Cada edición o borrado tiene su propio wamid.
- **Instagram y Messenger** (`channels/meta_social/webhook_adapter.py`):
  - `message_edit` cae a «other» (188) y se descarta (`api/api/webhooks/meta_social.py:106`);
  - `is_deleted` pasa a `SocialEvent("deleted")` y luego a `_mark_unsent` (`meta_social.py:150-184`), que corre en la API.
  - **Hueco de la garantía 8**: `_mark_unsent` busca solo por `provider_message_id` y entrante, bajo RLS. No comprueba la conversación ni que el autor del borrado sea el autor del mensaje.

## R11. Historial

- `_load_recent_history` (`pipeline.py:2882`) excluye solo `inbound_message_id`, el primer mensaje del turno. Por eso los mensajes 2 en adelante de la ráfaga entran dos veces.
- Pide `limit+1` filas, de la más nueva a la más vieja, y se salta el contenido vacío (2961).
- Depende de esto `forced_escalation` (`worker/runtime/console_context.py:301`), que cuenta los `role=="user"`.

## R12. Stickers

- `_process_media` (`dispatcher.py:1081`) manda los stickers a visión (`worker/multimodal/processor.py:140`).
- Lo mide `record_media_unit` (`media.sticker`, 1116).
- La descarga ocurre antes, en `accept_inbound` (353-365).

## R13. Borrado y retención (lo que la 102 debe vaciar)

- **`meta_social_retention.erase_customer_in_channel`** (`api/services/meta_social_retention.py:35-103`):
  - escribe `content = "[borrado]"`;
  - vacía `media_transcript`, `media_s3_key`, `media_filename` e `interactive_payload`, y deja `tool_calls = []`;
  - no toca `media_kind`, `media_mime`, `media_size_bytes`, `reaction_*`, `context_message_id` ni `template_payload`.
- **`_mark_unsent`** vacía el contenido y los `media_*`, y escribe `{"unsent": true}`.
- **Las columnas nuevas** (`details` y `previous_content`) tienen que vaciarse en las dos funciones.
- `services/account_deletion.py` solo manda un correo.

## R14. Documentos que cambian

- `docs/consola-lite.md`: la cola de turnos (695-727) y la Bandeja (201+ y 424).
- `docs/agentes.md`: quién clasifica (~487) y las herramientas por intención (661-808).
- `docs/modelos-y-router.md`: 272-371.
- `docs/canales.md`: §3 y §5.
- `docs/logs.md`: eventos de cierre (186-203).
- `docs/billing.md`: 67-88.
- Los contratos de eventos de la 047 y la 096.

## R15. Contratos de nombres del worker

- **Tarea nueva**: `test_bootstrap_split.py` y `test_096_turn_logs_carry_their_tenant.py`.
- **Clave nueva en `platform_settings`**: no cambia ningún contrato.
- **Acción de auditoría nueva**: vocabulario en `console_audit_vocabulary` (0231) y `test_console_audit_words.py`.
