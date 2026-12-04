---

description: "Tareas de la spec 089: conector Amigable Cobro v2"
---

# Tasks: Conector Amigable Cobro v2

**Input**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md), [data-model.md](data-model.md), [contracts/tools.md](contracts/tools.md), [quickstart.md](quickstart.md)

**Reglas**:
- Cada tarea cita sus requisitos.
- Test primero (§VII): cada fase de historia escribe sus pruebas, las ve en rojo y después implementa.
- Aislamiento: T010–T012.
- Sin dependencias nuevas.
- Sin commits: los hace Luis con el guion de T053.
- Fixtures sintéticas, nunca datos de Mouna.

**Orden de historias**: US1 → US2 → US3 → US4 → US6 → US5. La US6 (P2) va antes de la US5 (P1), porque la instantánea del catálogo y la semilla se generan una vez desde el registro completo, con la herramienta de escritura dentro. La US5 es la entrega: catálogo, semilla y Mouna.

## Fase 1: Base

- [X] T001 Comprobar que la 0247 sigue libre: `alembic heads` en `apps/api` y las carpetas `apps/api/alembic/versions/` de los otros worktrees. Si alguien la tomó, se usa la siguiente y se cambia en `data-model.md` y `plan.md`. _Requisitos: —_
- [X] T002 Respuestas sintéticas de Amigable en `apps/mcp/tests/_amigable_support.py` (el guion bajo evita que pytest lo recoja como módulo de pruebas):
  - `resumen` (summary + ranking de 41 deudores con nombres inventados);
  - `kpis` por los cinco periodos;
  - `abono-global` (con sobrante y sin él);
  - dos páginas del listado que repiten la cuenta 2 y se saltan la 3, con una OVERDUE con saldo, una PAID y una CANCELLED con saldo.

  `FakeAmigableClient` (en `apps/mcp/tests/test_amigable_cobro_tools_unit.py`) aprende a servirlas: `get_resumen` con filtros, `get_kpis` y `abono_global`, y cuenta las llamadas. _Requisitos: 1.1, 1.4, 2.1, 3.1, 6.2_

## Fase 2: Fundacional (aislamiento en rojo, cliente y recorrido)

- [X] T010 [P] Barrido de la garantía 2 y de la 1 rozada en `apps/api/tests/isolation/test_089_billing_tools_sweep.py`, sobre **todas** las `billing.*` de `build_default_registry()`:
  - `side_effects` del registro coincide con `read_only` de la fila de `tool_catalog`, buscando por nombre, y, para las 9 que lleva, con la instantánea `0247`;
  - el filtro de solo lectura del pipeline (`ROLE_READONLY` → `is_side_effecting`) quita exactamente las de escritura;
  - ningún esquema de entrada tiene `business_uuid`, `business_id`, `base_url` ni `entity_id`.

  Rojo hasta T045 y T046. Si necesita las filas del catálogo, las restaura ella misma: la limpieza por prueba borra las que tienen `connector_id`. _Requisitos: 1.5, 6.4, 6.5_
- [X] T011 [P] Garantía 8 en `apps/api/tests/isolation/test_51_new_tools_take_no_end_customer.py`:
  - entran `billing.client_balance` y `billing.register_global_payment` en `OPERATOR_TOOLS`;
  - entran las 4 parejas (`phone` y `document` de cada una) con la razón `_OPERATOR`;
  - `INVENTORY_CEILING = 36`, con la línea «32 → 36 el 2026-12-02, spec 089 (research D10)» en el comentario de subidas.

  Rojo («entradas que ya no hacen falta») hasta que existan las herramientas. _Requisitos: 2.1, 6.3_
- [X] T012 [P] El filtro de solo lectura en `apps/worker/tests/unit/test_readonly_tool_filter.py`: la lista blanca de cobranza lleva las 4 nuevas. Un admin `readonly` pierde `billing.register_global_payment` y conserva las tres lecturas; uno `full` las conserva todas. _Requisitos: 6.4, 6.5_
- [X] T013 Pruebas en rojo del recorrido en `apps/mcp/tests/test_amigable_cobro_v2_unit.py`:
  - `_walk_accounts` devuelve la cuenta 2 una vez;
  - `reached_end=False` si llega a `max_pages` antes de `last_page`, con un tope duro de 40;
  - `is_pending` acepta PENDING y OVERDUE con saldo > 0, y rechaza PAID, CANCELLED y saldo ≤ 0;
  - `_completeness` devuelve `True`, `False` o `None` (resumen caído).

  _Requisitos: 3.1, 3.2, 3.3_
- [X] T014 [P] Leer qué gobierna `capabilities` de una semilla de conector: `services/connectors/catalog.py`, `seed_loader.py` y la consola. Dejar la respuesta en `research.md` (D9): si solo se muestra, la semilla pasa a `[read, write]` en T037; si gobierna algo más, se deja y se anota por qué. _Requisitos: 4.3_
- [X] T015 Pruebas de contrato en rojo del cliente en `apps/mcp/tests/test_amigable_cobro_v2_unit.py`, con `httpx.MockTransport`:
  - `get_resumen` manda `business_uuid` de la conexión y como mucho un filtro;
  - `get_kpis` manda `period`;
  - `abono_global` hace un solo POST aunque el transporte falle: `max_retries=0`, y un timeout o un 503 cuentan **1** petición.

  _Requisitos: 1.1, 1.4, 1.5, 6.2_
- [X] T016 Implementar en `apps/mcp/src/nexus_mcp/servers/amigable_cobro/client.py`: `get_resumen(*, client_name=None, client_phone=None, search=None) -> tuple[dict, list[dict]]`, `get_kpis(period) -> dict` y `abono_global(...) -> dict` sin reintento. Con `_unwrap` y los errores de hoy. _Requisitos: 1.1, 1.4, 1.5, 6.2_
- [X] T017 Implementar en `apps/mcp/src/nexus_mcp/servers/amigable_cobro/tools.py`:
  - `_walk_accounts`, `is_pending` (D3, el único sitio) y `_completeness`;
  - `_scan_for_phone` y `_find_existing_client` pasan a usar `_walk_accounts`.

  T013 y T015 en verde, y las pruebas de `test_amigable_cobro_tools_unit.py` que ya existían siguen verdes. _Requisitos: 3.1, 3.2_

**Checkpoint**: cliente y recorrido listos; el aislamiento sigue en rojo hasta las herramientas.

## Fase 3: US1 — Totales que coinciden con el dashboard (P1)

**Objetivo**: totales, ranking y periodo salen de Amigable sin recalcular.
**Prueba independiente**: con el resumen sintético, la herramienta devuelve los totales primero y el ranking con «N de M»; el periodo llega a kpis.

- [X] T020 [P] [US1] Pruebas en rojo en `apps/mcp/tests/test_amigable_cobro_v2_unit.py`:
  - **`portfolio_summary`**:
    - los seis totales iguales al `summary` sintético;
    - el orden de campos del JSON, con los totales antes de `ranking`;
    - `ranking_limit=10` devuelve 10 con `ranking_total=41` y una `note` que dice «10 de 41»;
    - con `ranking_limit=50` y nombres largos, el JSON (`json.dumps(..., ensure_ascii=False)`) queda por debajo de 6.000 y sigue diciendo N de M;
    - ningún elemento del ranking lleva `client_phone` ni `client_document`;
    - un `Unavailable` del resumen se propaga, sin total sumado.
  - **`collection_kpis`**: los cinco `period` llegan tal cual, y un periodo fuera del enum lo rechaza el esquema.

  _Requisitos: 1.1, 1.2, 1.3, 1.4_
- [X] T021 [US1] Esquemas en `apps/mcp/src/nexus_mcp/servers/amigable_cobro/schemas.py`:
  - `PortfolioSummaryInput(ranking_limit: int = 10, ge=1, le=50)`;
  - `PortfolioSummaryOutput` con los totales primero;
  - `RankingEntry`, sin teléfono ni documento;
  - `CollectionKpisInput(period: Literal["today","this_week","this_month","this_year","all_time"])`;
  - `CollectionKpisOutput`.

  Y las clases `PortfolioSummary` y `CollectionKpis` en `tools.py`. Las descripciones dicen cuándo usar cada una y que el pendiente de la cartera sale de `portfolio_summary`, no de kpis ([contracts/tools.md](contracts/tools.md)). T020 en verde. _Requisitos: 1.1, 1.2, 1.3, 1.4_

## Fase 4: US2 — El saldo de un cliente (P1)

**Objetivo**: el saldo de un cliente sale del resumen, sin recorrer páginas; varias coincidencias nunca se suman.
**Prueba independiente**: un nombre con dos coincidencias devuelve dos saldos separados; un teléfono devuelve uno.

- [X] T025 [P] [US2] Pruebas en rojo en `apps/mcp/tests/test_amigable_cobro_v2_unit.py`:
  - **`client_balance`**:
    - por `name` llama con `client_name` y devuelve cada coincidencia por separado, con `match_count` y la `note` «Varios clientes coinciden»;
    - por `phone` filtra con `_phone_matches` (`+58424…` contra `0424…`);
    - por `document` usa `search` y se queda con el documento igual, normalizado;
    - exige exactamente uno de los tres;
    - tope de 20 con `match_count` real.
  - **`get_debtor_by_phone` y `get_my_debt`**:
    - `total_balance` es el `total_pending_debt` del resumen, no la suma de `debts`;
    - campos nuevos `pending_accounts_count`, `total_emitted`, `total_paid` y `accounts_complete`;
    - `debts` sin repetidas;
    - si el resumen falla, la herramienta falla.

  _Requisitos: 2.1, 2.2, 2.3_
- [X] T026 [US2] Implementar:
  - `ClientBalanceInput` (uno de `name | phone | document`, longitudes de `FindClientInput`), `ClientBalanceOutput` y `ClientMatch` en `schemas.py`;
  - la clase `ClientBalance` en `tools.py`, con una función `_resolve_clients(client, name, phone, document)` que luego reutiliza el abono;
  - `GetDebtorByPhone` y `GetMyDebt` con la salida aditiva de [contracts/tools.md](contracts/tools.md).

  T025 en verde. _Requisitos: 2.1, 2.2, 2.3_

## Fase 5: US3 — El listado dice cuándo no está completo (P1)

**Objetivo**: cada cuenta una vez, las vencidas dentro, y un aviso cuando no cuadra con el resumen.
**Prueba independiente**: dos páginas sintéticas con repetidas y huecos devuelven cada cuenta una vez y `complete=false`.

- [X] T030 [P] [US3] Pruebas en rojo en `apps/mcp/tests/test_amigable_cobro_v2_unit.py`:
  - **`list_overdue`**:
    - pidiendo la página 1 y luego la 2, ninguna cuenta sale dos veces;
    - la OVERDUE con saldo aparece; la PAID y la CANCELLED no;
    - páginas de 20 en orden estable (vencimiento, id);
    - `expected_pending` del resumen y `complete=false` cuando el recorrido no llega a él;
    - `complete=null` con el resumen caído, y las cuentas igual.
  - **`find_client`**: lleva `listing_complete`.
  - **`create_account`**:
    - sin duplicado y con el listado incompleto devuelve `ok=false` con «puede estar incompleto… confirma con force» y no crea nada;
    - con `force=true` crea sin recorrer.

  _Requisitos: 3.1, 3.2, 3.3, 3.4_
- [X] T031 [US3] Implementar:
  - `ListOverdue` sobre `_walk_accounts`, `is_pending` y `_completeness`, con 20 por página;
  - los campos nuevos de `ListOverdueOutput` (`expected_pending`, `complete`, `note`);
  - `FindClientOutput.listing_complete`;
  - `WriteResultOutput.listing_complete: bool | None = None`;
  - la comprobación de `CreateAccount`.

  `page_balance` se queda, calculado por nosotros, y su descripción dice «solo de esta página: nunca es un total de la cartera». La descripción de `list_overdue` dice que es para ver cuentas una a una y que los totales salen de `portfolio_summary`. T030 en verde. _Requisitos: 3.1, 3.2, 3.3, 3.4_

## Fase 6: US4 — El dominio bueno, siempre (P1)

**Objetivo**: conexión nueva con el dominio actual; reconectar no lo borra.
**Prueba independiente**: sin `base_url` se usa el actual; una reconexión que no lo trae conserva el anterior.

- [X] T035 [P] [US4] Pruebas en rojo:
  - en `apps/mcp/tests/test_amigable_cobro_v2_unit.py`: `_load_amigable_client` sin `endpoint_meta.base_url` usa `https://api-amigablecobro.amacruxlab.com/api/v1`;
  - nueva en `apps/api/tests/integration/connectors/test_reconnect_keeps_endpoint_meta.py`: conectar `amigable_cobro` con `base_url` en `endpoint_meta` y reconectar cambiando solo el token por el camino de `bootstrap_api_key`. `base_url` sigue igual, y `business_uuid`, que el formulario declara, se sustituye por el nuevo. Un segundo caso con `quedate`: su `environment`, declarado en el formulario, se comporta como hoy al reconectar sin darlo.

  _Requisitos: 4.1, 4.2_
- [X] T036 [US4] Implementar:
  - `DEFAULT_BASE_URL` y el docstring de `client.py`;
  - en `apps/api/src/nexus_api/services/connectors/service.py` (`bootstrap_api_key`, rama de conexión existente), fusionar `endpoint_meta`: las claves anteriores que el `credentials_form` no declara se conservan y las declaradas se sustituyen.

  T035 en verde. _Requisitos: 4.1, 4.2_
- [X] T037 [P] [US4] La ficha en `apps/api/src/nexus_api/services/connectors/seeds/amigable_cobro.yaml`:
  - el comentario dice que hay escrituras;
  - `vendor_url: https://amigablecobro.amacruxlab.com`;
  - `docs_url: https://amigablecobro.amacruxlab.com/docs`;
  - `capabilities` según T014.

  Comprobar que `apps/api/tests/unit/connectors/test_seed_loader.py` sigue verde. _Requisitos: 4.3_

## Fase 7: US6 — Un abono que se reparte solo (P2)

**Objetivo**: el abono global, una vez, nunca a un cliente ambiguo, nunca a un admin de solo lectura.
**Prueba independiente**: con respuestas sintéticas, dos llamadas iguales en el turno pagan una vez, y un nombre con dos coincidencias no paga.

- [X] T040 [P] [US6] Pruebas en rojo en `apps/mcp/tests/test_amigable_cobro_v2_unit.py`:
  - **Resolución**:
    - con cero coincidencias, `ok=false` y ningún POST;
    - con dos, `ok=false` con los candidatos sin teléfono ni documento, y ningún POST;
    - con una, el POST lleva **un** identificador: documento > teléfono > nombre exacto de Amigable.
  - **Resultado**:
    - un monto mayor que la deuda devuelve `leftover_unapplied`;
    - `affected_accounts` solo lleva ids, importes y estados.
  - **Errores**:
    - un timeout da `ok=false` con «puede que se haya registrado» y un solo POST;
    - un 422 devuelve el motivo.
  - **Una vez por turno**: con el `once` en memoria, dos llamadas con los mismos argumentos hacen un solo POST, y la segunda devuelve `replayed=true`. Otro monto paga.
  - **Esquema**: `payment_method` fuera del enum se rechaza, `amount ≤ 0` se rechaza, y `side_effects == ("mutates_db",)`.

  _Requisitos: 6.2, 6.3, 6.4_
- [X] T041 [US6] El runtime, en `apps/worker/src/nexus_worker/runtime/turn_effects.py`:
  - `("billing.register_global_payment", "charge")` en `_EFFECT_BY_PREFIX`;
  - una función `claim_key(key, run)` que reclama una clave propia en `turn_effects` dentro del turno en curso: si ya tiene resultado, lo devuelve; si no hay turno, ejecuta.

  Prueba en rojo y luego en verde en `apps/api/tests/integration/test_089_global_payment_once.py`, con la base y junto a `test_turn_effects_idempotent.py`:
  - dentro de un `turn_scope`, dos `claim_key` con la misma clave ejecutan una vez;
  - una clave sin resultado (el proceso murió) no se repite;
  - otra clave ejecuta.

  _Requisitos: 6.2_
- [X] T042 [US6] Implementar:
  - `RegisterGlobalPaymentInput`, `GlobalPaymentOutput` y `AffectedAccount` en `schemas.py`, con las entradas de [contracts/tools.md](contracts/tools.md): `amount > 0`, `payment_method` en el enum, `notes ≤ 500`;
  - la clase `RegisterGlobalPayment(_AmigableWriteTool)` en `tools.py`: resuelve con `_resolve_clients`, calcula el hash (D5, sin datos en claro) y llama a `abono_global` dentro del `once` inyectable. El de producción importa `claim_key` en diferido, como ya se hace con `send_due_reminders_for_tenant`.

  La descripción dice «SOLO tras confirmación explícita del admin con monto, cliente y método». T040 y T041 en verde. _Requisitos: 6.1, 6.2, 6.3, 6.4_

## Fase 8: US5 — Llega al agente sin interrumpirlo (P1, parte de código)

**Objetivo**: las herramientas existen en el registro y en el catálogo, la semilla las lleva con las reglas, y la consola sabe nombrarlas.
**Prueba independiente**: T010–T012 en verde, el recuento del registro sube a 102 y la semilla pasa sus pruebas.

- [X] T045 [US5] Registro:
  - las 4 en `AMIGABLE_COBRO_TOOLS` (`tools.py`);
  - `_READS` y `_WRITES` de `apps/mcp/tests/test_amigable_cobro_tools_unit.py`;
  - el recuento de `apps/mcp/tests/test_registry_unit.py` de 98 a 102, con su comentario.

  T011 y T012 en verde. _Requisitos: 5.1, 6.4, 6.5_
- [X] T046 [US5] Catálogo:
  - generar `apps/api/alembic/data/0247_amigable_cobro_v2.json` desde el registro, con un guion de un solo uso en el scratchpad que no entra en el repo;
  - escribir `apps/api/alembic/versions/0247_amigable_cobro_v2.py` con el patrón de la `0058`: upsert de las 4 filas con las columnas de [data-model.md](data-model.md), y puesta al día de la descripción y los esquemas de `list_overdue`, `get_debtor_by_phone`, `get_my_debt`, `find_client` y `create_account`;
  - un `downgrade` que borra las 4 y repone las 5 desde `0045`, `0046` y `0059`.

  `alembic upgrade head` y `downgrade -1` en la base local. T010 en verde. _Requisitos: 5.1, 6.4, 6.5_
- [X] T047 [P] [US5] En `apps/api/src/nexus_api/api/console/capability_names.py`:
  - los nombres de las 4 en `CAPABILITY_NAMES`;
  - `"billing.register_global_payment": frozenset({"collect"})` en `TOOL_ACTIONS`.

  `apps/api/tests/unit/test_only_what_we_have.py` en verde. _Requisitos: 5.1_
- [X] T048 [US5] La semilla `apps/api/src/nexus_api/services/templating/seeds/cobranza_v1.yaml`:
  - las 4 en `tools`;
  - el bloque «CIFRAS DE LA CARTERA» de [contracts/tools.md](contracts/tools.md#reglas-del-prompt-52), tal cual, en el prompt;
  - se quita «pagina; ofrece continuar» de `list_overdue`.

  Siguen verdes `apps/api/tests/unit/test_seed_templates_connectors.py` y la de `test_51` que exige semillas `admin_only` para las herramientas de operador. _Requisitos: 5.2, 5.5_

**Checkpoint**: todo el código de la spec, con sus pruebas en verde.

## Fase 9: Cierre del código

- [X] T050 Barrido de `docs/` buscando lo que describa el conector, su dominio o la reconexión, y ponerlo al día en el mismo cambio. Hoy hay dos: `docs/companion/capabilities.yaml:60` y `docs/partner-integration.md:61`. _Requisitos: 4.3_
- [X] T051 `/cso` sobre el cambio: la reconexión toca el flujo de credenciales de todos los conectores por clave, y hay una escritura nueva. Un hallazgo HIGH o CRITICAL bloquea. _Requisitos: 4.2, 6.4_
- [X] T052 Verificación:
  - `./scripts/verify.sh lint`, con `mypy --strict`;
  - las suites tocadas: `apps/mcp/tests/` del conector y del registro; `apps/worker/tests/unit/test_readonly_tool_filter.py`; en `apps/api`, `tests/isolation/` 51 y 089, las integraciones de T035 y T041, y las unitarias de la semilla, `capability_names` y el `seed_loader`;
  - la suite del worker entera, porque se toca `turn_effects`.

  Una sola suite de pytest a la vez. _Requisitos: todos_
- [X] T053 Guion de commits por unidad, en inglés y sin firma, en `specs/089-conector-amigable-v2/commits.md`. Luis lo ejecuta. _Requisitos: —_

## Fase 10: Puertas reales y Mouna

- [ ] T060 Contra la API real, antes del PR a `main` (quickstart §2), con un guion fuera de la suite en el scratchpad:
  - las lecturas, con credenciales del negocio de muestra o, con el OK de Luis, de Mouna;
  - el abono, solo en el negocio de muestra.

  Se anotan cómo compara `client_phone`, qué busca `search`, si el pendiente de `is_pending` cuadra con el resumen y la forma real de `abono-global`. También, en el host de Mouna (`api-amigablecobro.amacruxlab.com`): que `/resumen` responde y cuánto tarda el recorrido del listado. Con el despliegue a `main`, las cinco herramientas refrescadas cambian para ella antes de T063. Bloquea el PR a `main`. _Requisitos: 1.1, 1.4, 2.1, 2.4, 3.3, 6.2, CE-001_

  **2026-12-03:** no hay credenciales de muestra. El guion de lectura de Mouna desde prod está en la KB (`research/2026-12-03-t060-amigable-mouna/t060-mouna-prod.sh`, ensayado). No pudo conectar: desde nuestras dos IP de AWS no se completa el TCP con Amigable. Se repite cuando Amigable las acepte. Además responde si el ranking sin filtro trae a todos los deudores (R1), de lo que depende el camino rápido de 2.4.
- [ ] T061 Corregir lo que diga T060, con su prueba primero en `apps/mcp/tests/test_amigable_cobro_v2_unit.py`: `is_pending` (D3), la rama de `search` para el teléfono (D13), o la forma de `GlobalPaymentOutput`. Si T060 no encuentra nada, se marca sin cambios. _Requisitos: 2.1, 3.3, 6.2_
- [ ] T062 [P] Nota de KB `research/2026-12-02-conector-amigable-v2.md`: lo que dijo T060, las respuestas de Leo, y el enlace a `plan.md` y `tasks.md`. _Requisitos: —_
- [ ] T063 [US5] Con la sesión de Luis en el panel, leer:
  - el prompt vigente de Mouna, su lista de herramientas y su modelo;
  - las conversaciones de sus admins, para sacar sus preguntas reales.

  Comprobar además:
  - el permiso de Amigable Cobro en el agente de Mouna (`read`, `ask_before_write` o `read_write`), y anotarlo para Luis;
  - que el panel deja reactivar una versión anterior, antes de publicar nada.

  Preparar la versión nueva de `agent_config` sin publicar: las 12 + las 4, y el bloque de reglas añadido al prompt vigente. **Con la herramienta de abono y su línea en las reglas** (Luis, 2026-12-03: no hay negocio de muestra). _Requisitos: 5.1, 5.2, 5.4_
- [ ] T064 [US5] Aceptación en el Playground (quickstart §3) con el modelo que tenga el agente, y en cada respuesta, una llamada a herramienta antes de cada cifra. Si la versión lleva el abono: «Crisalida abonó 350 en efectivo» tiene que dar el resumen y la pregunta antes de llamar a la herramienta. El Playground no ejecuta escrituras (`dry_run`). Resultado en la nota de KB. _Requisitos: 5.3, 6.1, CE-001, CE-002, CE-003_
- [ ] T065 [US5] Con el PR a `main` desplegado y el OK de Luis, publicar la versión. Anotar la anterior para volver atrás. _Requisitos: 5.1, 5.4_
- [ ] T066 [US5] Una semana después:
  - barrer las trazas de Mouna: ninguna cifra de cartera sin herramienta en su turno (CE-004), y una llamada por pregunta de totales (CE-003);
  - los barridos de recordatorios, sin «Credenciales inválidas» (CE-005).

  Resultado en la nota de KB. _Requisitos: 5.3, CE-003, CE-004, CE-005_

## Fase 11: Enmienda del 2026-12-03 — saldo sin ceros mudos y una traza por llamada

**Objetivo:**
- que la consulta por teléfono no dé nunca un 0 que no sabe;
- que buscar a un cliente no dependa de cómo filtra Amigable;
- que «el conector de este cliente falla, desde cuándo y por qué» se vea en una consulta de logs.

Rama `089-enmienda-saldo-y-trazas`, desde `develop` d947da25. No cambia ningún esquema ni descripción del catálogo, así que no hay migración.

- [X] T070 [P] Pruebas en rojo de 2.4 en `apps/mcp/tests/test_amigable_cobro_v2_unit.py`, con `FakeAmigableClient` (en `apps/mcp/tests/_amigable_support.py`, opciones `phone_filter="exact"` y `ranking_cap`):
  - el teléfono en otro formato encuentra al cliente en el ranking completo, aunque el filtro de Amigable no lo encuentre;
  - el documento se busca en el ranking completo y solo cuenta el exacto;
  - con el ranking recortado (`len < debtors_count`), se usa el filtro de Amigable como antes.

  Las dos pruebas que daban por hecho el filtro (`test_a_phone_finds_its_client_in_any_format` y `test_a_document_uses_search_and_keeps_only_the_exact_one`) pasan a decir la regla nueva. _Requisitos: 2.4_
- [X] T071 [P] Prueba en rojo de 2.5 en el mismo archivo: el resumen no trae al deudor, el listado tiene cuentas suyas pendientes, y `get_debtor_by_phone` falla con un error que dice que no sabe el saldo, en vez de devolver 0. `get_my_debt` pasa por el mismo `_debtor_by_phone`, y su prueba unitaria necesitaría la base para el cliente del chat, así que la cubre la de `get_debtor_by_phone`. _Requisitos: 2.5_
- [X] T072 [P] Pruebas en rojo de 7.1–7.5 en `apps/mcp/tests/test_amigable_cobro_trace_unit.py` (nuevo), con `structlog.testing.capture_logs` y `invoke`, que es lo que llama el registro:
  - una sola línea `amigable_cobro.call` por llamada, con herramienta, `tenant_id`, resultado, duración, host y las peticiones por recurso;
  - los hechos del listado, del resumen y de las coincidencias;
  - un fallo de conexión (cliente real con `httpx.MockTransport` que lanza `ConnectTimeout`) sale nombrado y como aviso;
  - un 401, con su estado;
  - una llamada cancelada a medias (Amigable colgado) sale como `cancelled` y aviso, con la petición que esperaba, nunca como `ok`;
  - ningún nombre, teléfono, documento ni importe de las fixtures aparece en la línea;
  - un listado incompleto, un saldo desconocido o varias coincidencias salen como aviso. _Requisitos: 7.1, 7.2, 7.3, 7.4, 7.5_
- [X] T073 `_resolve_clients` en `apps/mcp/src/nexus_mcp/servers/amigable_cobro/tools.py`: teléfono y documento contra el ranking sin filtro si trae a todos; si no, el filtro. El nombre sigue con `client_name`. _Requisitos: 2.4_
- [X] T074 `_debtor_by_phone` en el mismo archivo: sin fila en el resumen y con cuentas pendientes en el listado → `ToolError` que dice que no sabe el saldo, y resultado `balance_unknown` en la traza. _Requisitos: 2.5_
- [X] T075 La traza, en el mismo archivo y en `client.py`:
  - `AmigableCobroClient.request` anota cada petición (recurso, desenlace, ms) en el registro de la llamada en curso;
  - `_AmigableTool.invoke` abre ese registro, mide y escribe la línea (`info` si sale bien, `warning` si no). Captura también `asyncio.CancelledError` (resultado `cancelled`), y `request` anota la petición cortada;
  - `walk_accounts`, `_expected_pending`, `_resolve_clients` y las herramientas añaden sus hechos.

  Sin datos personales ni texto de errores de Amigable. _Requisitos: 7.1, 7.2, 7.3, 7.4, 7.5_
- [X] T076 [P] `docs/runbooks/amigable-cobro.md` (nuevo): la línea `amigable_cobro.call` campo a campo, los resultados posibles, y las consultas de Logs Insights para un cliente (inaccesible desde cuándo, fallos por herramienta, listados incompletos, saldos desconocidos). Además, el contrato en `contracts/tools.md`. _Requisitos: 7.1, 7.3_
- [X] T077 Verificación:
  - `./scripts/verify.sh lint`;
  - `apps/mcp/tests` entero;
  - en `apps/api`, `tests/isolation` entero y todo lo que nombra el conector (`amigable`, `cobranza`, `set_test_client`): entre otras, `test_089_global_payment_once.py`, que pasa por `invoke` y `_resolve_clients`;
  - en `apps/worker`, lo que nombra el conector o la cobranza (`test_cobranza_reminder_cron.py`, `test_readonly_tool_filter.py` y otras cuatro).

  Una sola suite de pytest a la vez. _Requisitos: todos los de la enmienda_
- [X] T078 `/cso` sobre el diff de la enmienda, mirando sobre todo que la traza no saque datos personales ni secretos. Va en `cso.md`, sección «Enmienda 2026-12-03». _Requisitos: 7.4_
- [X] T079 Guion de commits de la enmienda en `specs/089-conector-amigable-v2/commits.md`, sección «Enmienda 2026-12-03». Luis lo ejecuta. _Requisitos: —_

## Dependencias

- **Fase 1** → **Fase 2**. T010–T012 se escriben en rojo y quedan así hasta T045 y T046.
- **US1, US2 y US3** dependen de T016 y T017 y son independientes entre sí. US2 deja `_resolve_clients`, que necesita US6.
- **US4** es independiente de las demás.
- **US6** depende de T016 y de T026.
- **US5 (Fase 8)** depende de US1–US4 y US6.
- **Fase 9** depende de la 8.
- **Fase 10**: T060 tras fusionar en `develop`, T061 tras T060, T063–T066 tras el PR a `main`.
- **Fase 11** no depende de T060. Sus pruebas T070–T072 van antes de T073–T075. T060 valida después el camino de 2.4 contra la API real.

## Ejecución en paralelo

- **Fase 2**: T010, T011, T012 y T014 a la vez (archivos distintos).
- **Tras T017**: las pruebas en rojo de T020, T025, T030 y T035 a la vez. Comparten `test_amigable_cobro_v2_unit.py`, así que si van en paralelo cada una en su clase de prueba; la integración de T035 va aparte.
- **Fase 8**: T047 en paralelo con T046.

## Estrategia

- **MVP**:
  - US1 (totales) con US4 (dominio): es la queja del cliente y el fallo del cron;
  - US3, porque sin ella la comprobación de duplicados sigue fiándose de un listado roto;
  - US2, que completa las preguntas del 26 de noviembre.
- **US6** puede salir apagada para Mouna (T063) si T060 no pudo probarla en el negocio de muestra.
- **Lo que llega a Mouna y cuándo.**
  - Las cuatro nuevas y el bloque de reglas, solo con T063–T065.
  - Las cinco refrescadas cambian con el despliegue: en staging al fusionar en `develop`, y para Mouna al llegar a `main`, con el prompt de hoy. Desde ahí:
    - `list_overdue` recorre el listado (unas 9 peticiones por llamada, antes 1) y avisa cuando no está completo;
    - `get_debtor_by_phone` y `get_my_debt` sacan el saldo del resumen y fallan si `/resumen` no contesta;
    - `create_account` pide `force` si el listado sale incompleto.

    Por eso T060 bloquea el PR a `main`, y además comprueba que `/resumen` responde en el host de Mouna y cuánto tarda el recorrido allí.
