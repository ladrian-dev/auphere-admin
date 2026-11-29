# Cómo se cobra, y qué hay que configurar para que funcione

**Spec**: `specs/005-membresias-y-cobro/` · **ADR**: `[[nexus/decisions/ADR-037-membresias-y-consumo-de-la-app]]`
**Estado**: las cinco historias implementadas (115 tareas). Claves aprovisionadas
en **staging** (2026-09-13); en **producción, no** — ver «Las cuatro claves» abajo.

---

> **Estado desde el 2026-10-18 (spec 034): las membresías están apagadas.** Los
> niveles Free/Pro/Team/Business son del **Teammate** y vuelven con él. Con
> `NEXUS_MEMBERSHIP_ENABLED` sin definir (el defecto, `false`): no hay topes de
> teammates ni de personas, el pool semanal se repone sin mirar la suscripción, los
> endpoints de planes, portal y cancelación responden 404 y los avisos de suscripción
> del proveedor se registran sin efecto. **Siguen vivos** la compra de crédito
> (`POST /console/billing/credit`) y los recibos. Y con o sin el interruptor, solo una
> sesión de Checkout `mode=payment` con `metadata.kind=credit` abona saldo. Lo que
> sigue describe la spec 005 tal como funciona con el interruptor encendido.

> **Desde la spec 033 (2026-10-18) el libro tiene tipos y cuadra.** Cada asiento de
> `usage_ledger` dice qué es (`debit`, `credit_admin`, `credit_stripe`, `expiry`,
> `opening_credit|opening_debit`, `allocation_legacy`) y el gasto es solo `debit`. Toda
> recarga — del panel de Auphere en US$ o por Stripe — es una transacción idempotente:
> saldo, asiento y auditoría juntos, con clave del formulario o de la sesión de
> Checkout. El panel concilia el saldo recargado con el libro
> (`GET /admin/partners/{id}/wallet/reconcile`); la migración 0158 dejó la diferencia
> histórica como asiento de apertura. Los turnos de los clientes se abren y se cobran
> con **saldo recargado**; el pool semanal es de Companion y teammates. El tope por
> cliente se repone **una vez por mes de calendario** y lo que ve un cliente como saldo
> nunca supera el recargado de su partner.

> **Desde el 2026-11-03 un partner nuevo nace con 0 US$, también en el pool**
> (`partners.weekly_pool_tokens` = 0, migración 0216). Los que ya existían conservan el
> suyo. El panel de Auphere llama «Saldo disponible» solo a lo recargado. Sin pool, el
> tope del Companion es el saldo recargado: no arranca hasta que el partner recarga. Quien
> conserva pool sigue parándose al agotarlo, aunque tenga saldo recargado.

## Pagos del partner fuera de Stripe (2026-10-20)

- **Quien paga es el partner**, no su cliente. Los pagos por transferencia, cripto u otro medio se anotan en el Admin, en **Partners → el partner → Facturas → «Pagos recibidos fuera de Stripe»**, eligiendo el cliente y el mes que cubren.
- **Anotar un pago suma su importe al saldo recargado del partner**, una vez, con un asiento `credit_manual` (clave `tenant_payment:<id>`) y auditoría `wallet.admin_purchased` a nombre del operador.
- **Anular un pago descuenta ese abono** (`credit_reversal`, auditoría `wallet.payment_reversed`). Si el partner ya gastó ese saldo, la anulación se rechaza: el saldo nunca queda en negativo por una corrección.
- No sube el tope de ningún cliente: el partner reparte el saldo desde su consola.
- Los pagos anotados antes de este cambio quedan como registro, sin abono (decisión del owner).
- Un cliente directo de Auphere (sin partner) se sigue anotando en su ficha y no abona nada.

## Consumo ilimitado de un cliente (2026-10-20)

Para que el agente de un cliente de partner **no se pare nunca por saldo**.
Solo lo cambia Auphere: Admin → cliente → **Facturación** → «Que el agente no
se pare» (pide confirmación y queda en la auditoría con el nombre del
operador; el partner la lee en frases).

- **Encendido** (`tenants.unlimited_consumption`, migración `0164`):
  `allow_channel_turn` deja pasar el turno sin mirar el saldo recargado del
  partner ni el tope del cliente, y `quota_state` deja de marcarlo «sin
  cupo», así que tampoco salen avisos.
- **El consumo lo asume Auphere.** El worker anota el turno como `absorbed`
  (`channel:{turno}:absorbed`) en vez de `debit`: se mide igual, pero no baja
  el saldo del partner ni el tope del cliente, no cuenta como gasto del
  partner y no entra en la conciliación. El Admin enseña cuánto ha asumido
  Auphere este mes y lo lista en el libro del partner sin signo.
- **El partner lo ve, sin poder tocarlo**: «Consumo ilimitado (lo gestiona
  Auphere)» en la ficha del cliente, en la lista de clientes y en Consumo.
- Un cliente directo de Auphere (sin partner) nunca se para por saldo: el
  endpoint responde 422 `no_partner`.

## La tarea, la decisión y la partida de cada consumo (spec 047, ola 1)

- **`usage_records` gana `task`, `route_decision_id` y `line`** (migración
  `0177`). El colector las lleva en cada evento y `persist_rows` las escribe.
- **`task`** es la tarea de la taxonomía del router
  (`contracts/router-and-catalog.md` §1; `collector.LLM_TASKS`, atada por una
  prueba a la del catálogo). Una llamada a un modelo sin tarea falla con
  `NEXUS_USAGE_REQUIRE_TASK=1` (las pruebas) y en producción se mide igual y
  queda como anomalía (`usage.task_missing`): perder la medición sería regalar
  el gasto. **`route_decision_id`** enlaza con `llm.route_decision`.
- **`line`** se deriva de `source` al escribir (`USAGE_LINE_BY_SOURCE`):
  `channel` → «Conversaciones»; el playground (`qa`), el constructor, las
  pruebas, la lectura de webs, la indexación y las sugerencias → «Construcción y
  pruebas» (`build`); el Companion → `companion`; las certificaciones que lanza
  Auphere → `platform`. Las filas de antes quedan en `NULL`.
- **Construcción y pruebas nunca sale de la bolsa del cliente**: el débito y el
  contador de presupuesto solo miran `channel`. Un trabajo nuevo de esa partida
  abre su buffer con `usage_turn(..., source=SOURCE_READER)` (o el suyo) y el id
  del trabajo como `turn_id`.
- **Un turno se cobra una vez aunque se reintente**: conserva su `turn_id` en
  cada intento, y el débito es `channel:{turno}` en el libro.

## Las bolsas de los clientes (spec 047, ola 7)

Con la consola nueva, el dinero de cada cliente es **su bolsa**: dinero apartado
de la cuenta del partner, en EUR (zona euro) o USD (el resto), según el país de su
ficha. Sustituye a `partner_allocations` (que era un tope de gasto, no dinero).

- **Cuándo cobra un partner de las bolsas** (`services/wallet/bags.bags_active`):
  tiene la consola nueva **y** confirmó «Repartir tu saldo en bolsas», o nunca
  tuvo asignaciones. Hasta entonces todo sigue como antes. Con bolsas, el alta de
  un cliente no siembra asignación (`seed_default_allocation` devuelve 0): nace
  con la bolsa vacía; el playground funciona y el canal no abre hasta que tenga
  saldo.
- **Unidades**: cien milésimas de la moneda (las de los créditos), enteros. El
  cambio es el de referencia del BCE (`fx_rates`, base EUR), redondeo al par.
- **Cada traspaso** (asignar, bajar, mover, rellenar, migrar, cambiar de moneda)
  es una fila de `wallet_transfers` con su clave de idempotencia y el cambio y su
  fecha, un asiento en el libro de la cuenta (`usage_ledger`, `bag_assign` saca y
  `bag_return` devuelve; nunca del pool incluido) y su gemelo en
  `client_wallet_entries` (con el saldo de después y un `seq` que ordena los de
  una misma transacción).
- **El turno** se cobra de la bolsa (`wallet/turns.charge_turn`, desde
  `metering/consumer._debit_channel_wallet`), convertido al cambio del día; si
  cruza el cero, solo lo que quedaba (el resto lo absorbe Auphere). La misma
  `usage_ref` no cobra dos veces. La puerta del turno (`allow_channel_turn`) abre
  mientras la bolsa tenga saldo; con la bolsa a cero los agentes publicados se
  pausan «sin saldo» y vuelven solos al subir el saldo (solo esos).
- **El gasto del mes de un cliente** sale de su bolsa, nunca del libro de la
  cuenta, que no ve los turnos que paga la bolsa: `bags.bag_spend` (consola lite
  y Panel del cliente del partner) y `bags.spent_this_month` (la bolsa en la
  lista y la ficha del partner). `month_spent_micros` solo vuelve a cero con el
  primer movimiento del mes, así que hasta entonces el gasto del mes es cero, no
  el del mes pasado (bug `gasto-del-mes-a-cero-con-bolsas`).
- **El tope de cada agente** (`agents.monthly_cap_micros`, mes UTC, moneda de la
  bolsa): al 80 % avisa una vez al mes; al 100 % pausa ese agente (`agent_cap`)
  hasta el mes siguiente o hasta que se sube. Puede estar por encima de la bolsa.
- **Los avisos de la bolsa** (`wallet/alerts`): «Queda poco» (bajo el 20 % de la
  base del mes, una vez al mes, se apaga con la casilla del modal), «No llega a
  fin de mes» (al ritmo de 7 días, con al menos 3 días de consumo) y «Agotada»
  (una sola vez, hasta que recupere saldo; desde el 2026-11-11 sin correo, solo
  campana y teléfono: spec 047, criterio 44.9, `EMAIL_PAUSED_KINDS` en
  `services/console_notifications.py`). Se rearman al subir el saldo. Con
  bolsas, `client.out_of_quota`, los avisos de saldo de la lite de antes y `qa.cap_reached` no salen (T161): ni del
  turno saltado ni de la red de seguridad del cron (`evaluate_partner_wallet_alerts`).
- **Borrar un cliente** devuelve antes su bolsa a la cuenta; **archivarlo**
  ofrece devolverla (`bag_left` en la respuesta).
- **Solo Auphere cambia la moneda de la cuenta**
  (`PUT /admin/partners/{id}/account-currency`): convierte lo que queda y deja un
  traspaso `currency_change`. Limitación conocida: los débitos de la cuenta
  (Companion y teammates) siguen midiéndose en unidades de USD.

### Los crons del dinero (planificador)

| Cron | Cuándo | Qué |
|---|---|---|
| `fx-rates-cron` | cada 6 h | Descarga el cambio del BCE a `fx_rates` |
| `bag-refill-cron` | cada hora; actúa el día 1 UTC | Rellena las bolsas con relleno, primero las que antes se acaban; avisa de lo que faltó (`client.wallet.refill_short`); reanuda los agentes pausados por su tope |
| `bag-alerts-cron` | cada hora | Los avisos de cada bolsa |
| `ledger-reconciliation-cron` | cada día | El cuadre al céntimo: cada bolsa es la suma de sus asientos y su último asiento; lo que la cuenta sacó para bolsas es lo que dicen los traspasos. Una diferencia sale como `wallet.reconciliation_mismatch` (error) |

### Consumo por partidas

`GET /console/usage/summary`, `/daily`, `/detail` y `/export.csv` salen de una sola
función (`services/wallet/usage_lines.spend`), así que la misma cifra se lee igual
en Consumo, la lista de clientes, el Panel y la consola lite.

El selector de cliente de Consumo no depende de esa lectura: sale de
`GET /console/usage/clients` (spec 086, UI-5), con `usage:read` (facturación
incluida, que no tiene `clients:read`). Da `{ref, name}` de todos los clientes del
partner, ordenados por nombre; sin nombre guardado, la referencia. Son los mismos
clientes que el resumen (`partner_mappings`), así que no expone nada nuevo.

Las partidas:

| Partida | Quién la paga | De dónde sale |
|---|---|---|
| Conversaciones | la bolsa del cliente | `client_wallet_entries` `debit_turn` (y los débitos de cuenta con cliente de antes) |
| Pruebas a cargo del cliente | la bolsa del cliente | `client_wallet_entries` `debit_tests`: las pasadas completas pedidas después de la primera de cada agente (spec 047, requisito 68). La que sigue a un cambio que hizo Auphere por su cuenta no se cobra (68.14). No cuentan para el tope del agente ni para el ritmo de la bolsa |
| Mensajes de Meta | el negocio, a Meta | la estimación diaria de `messages.cost_usd` (`daily_cost_snapshots`); siempre «aprox.», nunca sale de la bolsa |
| Construcción y pruebas | Auphere, hasta el tope | lo medido con origen de construcción, a precio (coste × 2,2); el mes en curso es `partner_build_budget` |
| Companion y teammates | la cuenta | los débitos sin cliente |

**«Construcción y pruebas»** tiene un tope mensual en dinero por partner (50 en la
moneda de la cuenta por defecto; `PUT /admin/partners/{id}/build-budget`). Al 80 %
avisa; al 100 % el constructor, las pruebas y el playground responden `402
build_budget_exhausted` hasta el día 1 o hasta que Auphere lo sube; la edición a
mano sigue. «Pedir ampliación» queda en `build_budget_requests` (una al día).

## Tarjeta guardada, recarga automática y pospago (spec 041)

- **Tarjeta.** El partner guarda su tarjeta en la página de Stripe (Checkout `mode=setup`) desde Facturación. Auphere guarda solo ids, marca, últimos 4 y caducidad (`partner_billing`).
- **Cómo se cobra.** El partner elige entre tres modos:
  - **Manual**: compra saldo a mano, como siempre.
  - **Recarga automática**: si el saldo baja de un mínimo, se cobra una cantidad fija (mínimo US$5) y se abona.
  - **Pospago**: solo con la línea de crédito que concede Auphere desde el panel (`partner_wallets.credit_limit`). El saldo puede bajar hasta menos esa línea (CHECK en la base). El día 1, hora de Madrid, se cobra la deuda y el saldo vuelve a cero.
- **Cada cobro es una factura de Stripe** (`collection_method=charge_automatically`, pagada fuera de sesión).
  - El saldo sube una sola vez por factura, con `credit_stripe` y la clave `stripe_invoice:<id>`. Da igual que se abone al pagar o al llegar `invoice.paid`.
  - Los cobros quedan en `partner_charges`, con una clave única por intento.
- **Rechazos.** Tres seguidos paran los cobros automáticos hasta que el partner cambie la tarjeta. La factura de cada intento rechazado se anula en Stripe, y un rechazo cuenta una vez aunque llegue también `invoice.payment_failed`.
- **Facturas.** Cada cobro guarda el id de su factura de Stripe, también si se rechaza. «Ver factura» (consola y Admin) pide a Stripe la página de la factura en cada clic; un cobro anterior sin id se busca por `metadata.charge_id`.
- **3D Secure.** Si el banco pide confirmar (`authentication_required`), el cobro queda en `action_required` y no cuenta como rechazo.
  - Se guarda el enlace de la factura (`action_url`), se envía al correo de facturación (o al de contacto) y sale en Facturación con «Confirmar el pago».
  - Mientras espera no se abre otra recarga. `invoice.paid` lo liquida.
  - Si el aviso se pierde, cada pasada del cron pregunta a Stripe por los cobros en espera y liquida los ya pagados (`refresh_waiting_charges`), por el mismo camino y sin abonar dos veces.
- **Pospago sin cobrar.** Si el cobro del pospago falla o espera confirmación, la línea se congela en lo que ya se debe (`credit_frozen_at`).
  - La línea concedida queda en `granted_credit_limit` y vuelve al pagarse.
  - Se reintenta como mucho una vez al día (clave `postpaid:{partner}:{mes}:{día}`).
  - El Panel del Admin lo avisa como «línea de pospago congelada».
- **Correo de facturación.** Lo edita el propio partner en Facturación (permiso `billing:manage`, auditado como `console.billing.email_update`) o Auphere desde el Admin. Vacío, los avisos van al correo de contacto. Ahí llega el aviso de 3D Secure.
- **Sin claves de Stripe** no se cobra ni se registra nada.
- **Cron.** `partner-charges-cron` en el worker: recargas cada 5 minutos, pospago el día 1 y reintento diario si la línea está congelada.
- **Objetos de Stripe.** Desde stripe-python 13 no son `dict`: se leen con `billing.provider.field`, nunca con `.get` (así se perdieron en staging una compra de saldo y una recarga pagada, 2026-10-20).
- **Webhook.** Usa los eventos que ya estaban suscritos: `checkout.session.completed`, `invoice.paid` e `invoice.payment_failed`. Las facturas de estos cobros se procesan aunque las membresías estén apagadas.

## La membresía de un cliente y el cargo fijo mensual (spec 077)

Un cliente puede tener una **membresía mensual** (Facturación del cliente →
Membresía). Es opcional y convive con los cobros de siempre: el recibo del
partner y los pagos directos anotados a mano no cambian. Si el cliente tiene
membresía y no está activa, sus envíos por API y sus difusiones se cortan
(`docs/envio-directo.md`).

- **La paga el cliente, con tarjeta.** Una suscripción de Stripe con un cliente
  de Stripe **propio del tenant** (nunca el del partner). Los objetos llevan
  `metadata.kind = tenant_membership` y `tenant_id`, y **no** llevan
  `client_reference_id` (el webhook lo leería como partner).
  - El estado se copia siempre de la suscripción leída en Stripe. `past_due`, que
    Stripe pone al primer cobro fallido, corta los envíos.
  - Sus avisos no traen `partner_id`. `process_event.handle_entry` los resuelve
    antes del camino de los partners y **no tocan ningún saldo**
    (`test_no_external_debit` sigue en verde).
- **Sale del saldo del partner.** Un asiento `fixed_fee` del cubo comprado, con
  clave `fee:{motivo}:{tenant}:{inicio del periodo}`.
  - **No es `debit`.** No cuenta como consumo de conversaciones, ni como gasto de
    un agente, ni en la ganancia por consumo de la spec 039.
  - `reconcile_purchased` lo resta como una caducidad, así que la conciliación
    cuadra.
  - No toca el pool semanal ni el tope del cliente. Puede usar la línea de
    crédito.
  - Es la segunda resta del sistema tras `debit_wallet`: la hacen solo el worker
    (`service-memberships-cron`) y el operador, nunca un aviso externo.
  - El motivo va en la clave, así que una regla futura (un consumo mínimo
    mensual por agente que se cobre al partner) lo reutiliza sin cambiarlo.

## El reparto, en una frase

**El proveedor cobra; el libro decide.** Stripe mueve dinero y nos avisa. Quién
puede gastar y cuánto lo dice `partner_wallets`, que es nuestro. Esa separación
es ADR-037 D3 y es la que hace que una caída del proveedor no apague a ningún
agente — y que cambiar de cuenta de Stripe no toque el saldo de nadie.

## Las dos vías de dinero

| | Qué es | Dónde cae |
|---|---|---|
| **Suscripción** | El nivel: Free · Pro · Team · Business | `partner_subscriptions` + el pool semanal del partner |
| **Crédito** | Compra de una vez, a 10 $ por millón de unidades | `partner_wallets.purchased_remaining` |

Las dos por página alojada del proveedor. **Ningún dato de tarjeta entra aquí**,
ni en base de datos ni en logs, y hay un test de aislamiento que lo vigila.

## Qué vale una unidad de cuota

**Spec**: `specs/007-pesos-de-cuota-por-carril/` · **Contrato**:
[`quota-unit-v2.md`](../specs/007-pesos-de-cuota-por-carril/contracts/quota-unit-v2.md)

La unidad que come el tope se deriva de los tokens nativos con **un peso por
carril**, no con uno por modelo. Desde la spec 065 son **cuatro carriles**:

```
cuota = redondeo( entrada              x w_in
                + lectura_de_caché     x w_cache
                + escritura_en_caché   x w_write
                + salida               x w_out )

entrada = prompt - lectura - escritura   si w_write > 0
entrada = prompt - lectura               si w_write = 0 (sin tarifa de escritura)
```

Los pesos viven en `model_profiles` (columnas `quota_weight_*`) y se
derivan de la tarifa de **su propio carril**:

```
w_carril = objetivo x price_carril_per_mtok / 10
```

- **El objetivo es 2,2x** por defecto: margen del **54,5 %**, el mismo en los cuatro
  carriles de todos los modelos. Por eso **el margen no depende de la mezcla** de
  trabajo que haga el partner — que es la propiedad entera. Desde la spec 059 es un
  **ajuste de plataforma** (`platform_settings.sale_multiplier`, 0231;
  `metering/sale_policy.py`) que Auphere cambia en Modelos con un motivo; puede
  aplicar a la vez los pesos propuestos a todos los modelos con coste
  (`PUT /admin/models/sale-policy`). La constante `QUOTA_TARGET_MULTIPLIER` queda
  como su siembra.
- **Los pesos se editan en Modelos** (`PUT /admin/models/deployments/{id}/weights`):
  los tres a la vez, con motivo y auditoría (`deployment.weights_changed`), desde el
  turno siguiente y **sin avisar a los partners** (decisión de Luis, 2026-11-11). El
  panel propone los del objetivo y marca «Desfasado» o «Bajo el suelo». Spec 065: y
  `cache_write` en un modelo con tarifa de escritura (si no viene, se queda el
  guardado; si falta y hay tarifa, `partial_weights`; con peso y sin tarifa,
  `no_write_tariff`). «Aplicar a todos» propone también el cuarto, 0 sin tarifa.
- **1,50x es el suelo**: nunca por debajo, en ningún carril y en ningún modelo,
  **nunca en promedio**. Lo vigila
  `tests/integration/test_quota_floor.py`, que lee el **catálogo real de la
  base** y no una lista escrita en el test.

**Los tres o ninguno.** `NULL` en los tres significa «este modelo no se sirve por
el carril de cuota de LLM» —`openai/whisper-1` los tiene a NULL y sigue
funcionando por minutos—, y un modelo con dos pesos y uno nulo lo rechaza un
`CHECK` del esquema y `weights_for` en el código.

**Claude Opus 5.5 y Sonnet 5.5** (spec 065, migración 0238) entran en el catálogo con sus
precios y sus pesos, calculados como los demás (precio x multiplicador / 10): Opus 5.5
0,88 / 0,044 / 4,4 y Sonnet 5.5 0,44 / 0,022 / 2,2 (entrada, lectura, salida), más su peso
de escritura. Ninguna de sus llamadas sale sin pesos (`metering.unweighted_model`): lo fija
`apps/worker/tests/unit/test_metering_per_served_model.py`, que además comprueba que la
llamada de la reserva de otra familia se cobra con los pesos de su modelo.

**El cuarto carril, la escritura en caché** (spec 065, research §D14; migración
0239). Anthropic y GPT-5.6 facturan lo escrito en caché a 1,25 veces la entrada;
hasta la 065 se cobraba dentro de la entrada, a 1x, y ese carril se vendía por debajo
del multiplicador (Sonnet 4.6: 0,66 x 10 / 3,75 = 1,76x). Ahora:

- `quota_weight_cache_write` = tarifa de escritura x multiplicador / 10, como los
  otros (Sonnet 4.6 0,825; Sol 1,10; Terra 0,55; Luna 0,055; Haiku 5.5 0,0275). Lo
  escrito sale de la entrada y va por su carril.
- **Sin tarifa de escritura** (`gpt-4o`) el peso es 0 y se cobra como antes: lo
  escrito, si lo hubiera, sigue dentro de la entrada. Un modelo dado de alta en el
  panel nace con el peso nulo, que sin tarifa vale lo mismo que 0.
- **Con tarifa y sin peso** el medidor no lo cobra a 0: `weights_for` lo rechaza
  (`metering.unweighted_model`), el turno queda medido y sin débito, como un modelo
  sin pesos. La resolución vive en un solo sitio, `pricing.lane_weights_from`.
- GPT-5.6 informa de lo escrito en `usage.prompt_tokens_details.cache_write_tokens`,
  que LiteLLM deja pasar tal cual (1.83.0 y 1.83.14); el colector lo apunta como
  `llm.cache_write` (`collector.usage_fields`). En las dos familias `prompt_tokens`
  ya trae las dos cachés dentro, así que la resta no cuenta nada dos veces
  (`apps/worker/tests/unit/test_cache_write_on_the_wire.py`).
- La subida de precio no se anunció a los partners (Luis, 2026-11-20).

**Los tramos de precio.** Una llamada cuyo prompt pasa el umbral de
`model_prices.surcharge` del precio vigente (Haiku 5.5: x5 por encima de 100.000
tokens, la petición entera) se cobra con los cuatro pesos multiplicados por el
factor del tramo. Se decide **por llamada** y estrictamente por encima del umbral
(`LaneWeights.for_prompt`, en el consumidor). `cost_usd`, lo que creemos que nos
factura el proveedor, aplica el mismo recargo con el mismo criterio
(`pricing.tier_factor`, desde `consumer._apply_costs`; enmienda del 2026-11-20,
requisito 5.9), así que el margen de una llamada larga cuadra con la factura. **El
copiloto también, desde el 2026-11-26** (bug `copiloto-sin-tramos`, en
`.specify/bugs/`):

- El grafo emite cada llamada del turno en `cost.updated` (`calls`, solo recuentos).
- `_turn_quota_units` y `_turn_cost_usd` cobran cada una con su tramo.
- Sin llamadas, con un run de antes, se cobra con los totales sin tramo, como hasta
  entonces.

El mismo arreglo cerró otro fallo: al empezar cada turno solo se ponían a cero la
entrada y la salida. La caché, los pasos y las llamadas llegaban del checkpoint del
hilo y se sumaban turno a turno, así que cada turno cobraba también la caché de los
anteriores. Ahora la entrada los pone a cero. Las
reprecificaciones con SQL (0072, 0076, 0114 y `reprice_cached_input_inc70.py`) son de
antes de los tramos y no lo aplican.

**Activar un despliegue exige el cuarto peso** si su precio vigente factura la
escritura en caché (`unweighted_cache_write`, en `router_catalog.activation_problems`;
requisito 5.10). Sin esa guarda, sus turnos se medirían sin cobrarse. El panel lo
enseña en la fila con los demás motivos que faltan.

**Si alguien cambia una tarifa y olvida el peso**, `weight_drift` lo detecta al
cargar el catálogo, contra el objetivo vigente, y lo registra con el modelo y el
carril, distinguiendo la divergencia que sigue sobre el suelo de la que lo cruza.
Modelos lo enseña en la fila. No bloquea el arranque:
una divergencia no puede tumbar la plataforma, pero tampoco puede ser invisible.

> **Un cambio de pesos no revalora nada.** La unidad no cambia de definición,
> cambia su tasa de conversión desde los tokens nativos. Un millón de unidades
> sigue siendo un millón; lo que cambia es cuánto trabajo compra. Por eso el
> despliegue es reversible por revert.

## Lo que se publica de cada nivel, y lo que no

La pantalla de planes enseña **los topes** —cuántos agentes, cuántas personas—
y un **múltiplo de consumo** («4× el de Pro»). **Nunca el tamaño del pool.**

Las cifras son provisionales (ADR-037) y van a ajustarse. Publicarlas
convertiría cada ajuste de capacidad en un recorte o un regalo visible, que es
justo lo que la Spec A R7.3 prohíbe en la pantalla de consumo y que no deja de
ser cierto en la de planes. Ninguno de los seis referentes del mercado publica
el número de tokens de su plan.

El múltiplo **se calcula** desde `weekly_pool_tokens`. No se guarda a propósito:
una columna habría que acordarse de actualizarla, y el día que se olvide la
pantalla mentiría.

---

## Configuración de la cuenta del proveedor

**Esto no es opcional y no se puede automatizar.** Tres de las cuatro cosas de
abajo no se exponen por API; la aplicación avisa al arrancar y alguien tiene
que mirarlas.

| Ajuste | Por qué, y qué pasa si falta |
|---|---|
| Tras agotar reintentos, la suscripción va a **`unpaid`** | Stripe lo pone **solo si el panel lo dice** (verificado 2026-09-12). Con el valor de fábrica un impago salta de `past_due` a `canceled` y **el escalón intermedio de la escalera no ocurre nunca** |
| **Smart Retries** encendido | Es la escalera de reintentos. Sin ella no hay reintentos que agotar |
| **Días de aviso de renovación** | Dispara `invoice.upcoming`, que es con lo que se avisa **antes** de degradar |
| El **endpoint de webhook** registrado, con los eventos de `contracts/webhook.md` | Sin él no llega nada |

### El script: catálogo, webhook y portal

Lo ejecuta **una persona con las claves**, una vez por entorno:

| Entorno | Modo de Stripe | Webhook | Consola |
|---|---|---|---|
| **staging** | test (`sk_test_`) | `api.staging.auphere.com/webhook/billing` | `console.staging.auphere.com` |
| **prod** | live (`sk_live_`) | `api.auphere.com/webhook/billing` | `console.auphere.com` |

```bash
BILLING_API_KEY=sk_test_... uv run --project apps/api python scripts/sync_billing_catalog.py --env staging --dry-run
```

```bash
BILLING_API_KEY=sk_test_... uv run --project apps/api python scripts/sync_billing_catalog.py --env staging --apply
```

Para producción, lo mismo con `--env prod` y la clave `sk_live_`. Pide escribir
«prod» antes de aplicar.

> **La guardia que importa.** `--env` es obligatorio y el script **se niega a
> correr si la clave y el entorno no se corresponden**. El cruce caro es una
> clave *live* contra staging: apuntaría el webhook de producción al entorno de
> pruebas, los cobros reales aterrizarían allí y se aplicarían contra una base
> de datos que no es la de los clientes. Dinero cobrado que no acredita a
> nadie, y sin ningún error a la vista.

Crea tres cosas, todas idempotentes:

1. **Los precios**, reconocidos por `metadata.tier_code` y no por su nombre
   visible — que es texto comercial y cambia.
2. **El webhook**, idempotente por URL, con exactamente los eventos que la API
   maneja. La lista está sincronizada con `HANDLED_EVENTS` por un test que
   falla si divergen, y **`invoice.created` no está** (ver la mina de abajo).
3. **El portal del cliente**: tarjeta, facturas y baja a fin de período.
   Cambiar de plan está **deshabilitado** a propósito — sería una segunda vía
   que salta nuestros topes, y el `409` que impide bajar por debajo del uso
   vive en nuestra API.

Al terminar imprime los `UPDATE` de `stripe_price_id`, el
`NEXUS_BILLING_WEBHOOK_SECRET` **en tu terminal y en ningún otro sitio**
(Stripe solo lo revela al crear el endpoint), y la lista de lo que queda a
mano.

> **Los `stripe_price_id` son por entorno.** Modo test y modo live son
> catálogos distintos dentro de la misma cuenta: los ids de staging no sirven
> en producción. Cada uno va a la base de datos de su entorno.

Vive fuera de `apps/` a propósito: un comando de la API lo dejaría a un `POST`
de crear precios en producción.

---

## Las dos averías silenciosas

Las dos dejan de facturar **sin ningún síntoma**. Conviene conocerlas.

### 1 · No responder a `invoice.created` congela la facturación 72 horas

> Si Stripe no recibe una respuesta correcta a `invoice.created`, retrasa la
> finalización de **todas** las facturas con cobro automático hasta 72 horas.

De **todos** los partners, no solo del evento. Y el castigo es de la cuenta
entera: *«includes handling all webhook endpoints configured for your
account»*. Por eso **no estamos suscritos a ese evento** —no lo necesitamos, el
dinero llega con `invoice.paid`— y hay un test que comprueba que sigue fuera.

Si la cuenta tuviera otra integración con un endpoint roto, nos afectaría
igual. Merece mirarlo al arrancar con una cuenta que no es solo nuestra.

### 2 · Una factura que no finaliza es cobertura sin cobro

> *Subscriptions remain active if invoices can't be finalized, which means that
> users may still be able to access your product while you're not able to
> collect payments.*

La suscripción sigue activa, el partner trabaja con normalidad, y no se cobra
nada. Estamos suscritos a `invoice.finalization_failed` y el manejador
**alerta al operador sin degradar al partner** — no es culpa suya. La causa más
probable el día que se encienda Stripe Tax es
`automatic_tax.status = requires_location_inputs`.

---

## La escalera de impago, en una tabla

| Estado | ¿Repone el pool? | ¿Gasta crédito comprado? | Aviso |
|---|:--:|:--:|---|
| Al corriente | Sí | Sí | — |
| Pago fallido | **No** | Sí | `billing.payment_failed` |
| Impagada | **No** | Sí | `billing.unpaid` |
| Cancelada | **No** | Sí, 12 meses | `billing.canceled` |

**El único efecto de los cuatro estados es si el pool se repone.** Ni un
teammate se archiva, ni una tarea se cancela, ni una confirmación pendiente se
invalida, ni se borra una conversación. Un impago es un problema de
facturación; el trabajo de alguien no se toca por eso.

El primer escalón **no degrada nada** a propósito: abre la ventana entre el
aviso y el efecto que R5.6 pide.

### La caducidad del crédito

`purchased_expires_at` es **`NULL` mientras la cuenta vive**. Esa es la
invariante «el crédito comprado no caduca mientras la cuenta viva» escrita de
forma que no se puede violar por accidente: no hay fecha que comparar.

Al cancelar se pone a doce meses; al volver, a `NULL` otra vez, sin que nadie
reponga nada a mano. El cron `expire-credit-cron` corre a diario y **deja
asiento en `usage_ledger`** con la clave `credit_expired:<partner>:<fecha>` —
que además es lo que impide que un tick repetido descuente dos veces.

> Esto **resta** saldo, que es lo que D3 prohíbe a los avisos externos. No lo
> contradice: lo decide una regla nuestra, con fecha nuestra, y deja apunte. La
> diferencia es quién decide.

---

## Cambiar de plan: quién hace qué

| | Quién lo hace | Cómo |
|---|---|---|
| **Prorratear el dinero al subir** | **Stripe** | `proration_behavior='create_prorations'` sobre la suscripción viva |
| **Programar la bajada** | **Stripe** | *Subscription Schedule* con `proration_behavior='none'` |
| **Completar el pool de la semana** | Nosotros | Es nuestro libro; el proveedor no sabe qué es |

Calcular los días de un ciclo por nuestra cuenta sería reimplementar —peor—
algo que el proveedor ya hace, y que además tiene que **coincidir con lo que el
partner lee en su factura**. Dos respuestas a la misma pregunta es como empieza
una disputa de facturación.

**Subir es inmediato y no abre página de pago**: quien ya paga no tiene que
volver a introducir su tarjeta para subir de plan. **Bajar espera a fin de
período** y no reclama el pool en curso — esa semana ya está pagada.

Al completar el pool se suma **la diferencia de tamaño**, no el tamaño nuevo:
reiniciar regalaría lo ya consumido, y no tocarlo cobraría el nivel nuevo sin
darlo.

---

## Cambiar de cuenta de Stripe

La cuenta es de **Andrés Matos**, socio de Auphere, mientras se completa el
registro fiscal de la empresa. Se cobra de verdad con ella y se migrará.

**Stripe no traspasa clientes ni suscripciones entre cuentas: se recrean**, y
cada partner vuelve a introducir su tarjeta. Lo que **no** se pierde es el
saldo, porque el libro es nuestro.

El procedimiento entero está en
[`specs/005-membresias-y-cobro/runbook-migracion-cuenta.md`](../specs/005-membresias-y-cobro/runbook-migracion-cuenta.md).
Lo que más importa de él: **no canceles las suscripciones en Stripe hasta que
la cuenta nueva haya cobrado un ciclo completo.** Nuestro estado se revierte con
un `UPDATE`; el de Stripe, no.

---

## Los dos documentos

| | Qué es | Quién lo emite |
|---|---|---|
| **Factura** | El **documento fiscal** | El proveedor |
| **Recibo** | Lo que el proveedor no sabe: desglose por cliente y la conversión de las comisiones desde CLP | Nosotros |

El recibo dejó de decir «total a pagar» y de llevar vencimiento. Dejarlo en los
dos pide pagar dos veces — y aunque nadie pague dos veces, obliga a averiguar
cuál de los dos era el bueno.

Se llega a las facturas desde la consola, por el portal del proveedor. No se
construye una pantalla de facturas propia: traería datos de pago a nuestra
infraestructura y duplicaría un documento que ya existe, con el riesgo de que
las dos versiones dejen de coincidir.

---

## Las cuatro claves, y por qué el orden importa

Nada de esto funciona en un entorno desplegado hasta que existan cuatro claves.
Están en `nexus/staging/app`; en `nexus/prod/app` no:

| Clave | staging | producción |
|---|---|---|
| `NEXUS_CONSOLE_BASE_URL` | `https://console.staging.auphere.com` | `https://console.auphere.com` |
| `NEXUS_BILLING_API_KEY` | `sk_test_…` | `sk_live_…` |
| `NEXUS_BILLING_PUBLIC_KEY` | `pk_test_…` | `pk_live_…` |
| `NEXUS_BILLING_WEBHOOK_SECRET` | `whsec_…` de test | `whsec_…` de live |

Las tres de `BILLING` van juntas o no van: `billing_enabled` es todo o nada, así
que con dos de tres las rutas de cobro responden `503 billing_unavailable` y el
despliegue miente sin dar un solo error.

`NEXUS_CONSOLE_BASE_URL` es a donde el proveedor devuelve al partner después de
pagar. Sin ella el cobro se completa —el webhook es servidor a servidor— y el
acuse aterriza en un `localhost`. En producción el guard de `config.py` se niega
a arrancar antes de dejar que eso pase; **en staging solo avisa.**

El orden no se negocia —**secreto primero, Terraform después**— porque una
definición de tarea que pide una clave ausente del secreto no arranca. La
secuencia completa, con los dos entornos y la app de escritorio, está en
[`go-live-consola-y-teammates.md`](go-live-consola-y-teammates.md).

---

## Precondición de despliegue: el tratamiento fiscal

Se puede construir y probar todo esto sin resolverlo. **Lo que no se puede es
cobrarle a alguien.** ADR-022 apagó los impuestos para un canal de dos agencias
con inversión del sujeto pasivo; una membresía de 20 $ vendible a cualquiera es
otro problema — B2C posible, IVA europeo y ventanilla única, IVA chileno.

Es asesoría, no ingeniería, y bloquea el primer cobro real.
