# Investigación técnica: Conector Amigable Cobro v2

**Spec**: [spec.md](spec.md) · **Plan**: [plan.md](plan.md) · **KB**: `[[research/2026-12-02-conector-amigable-v2]]`

El porqué (la causa de los totales, el uso del agente en prod y las decisiones de Luis) vive en la nota de KB. Aquí van solo las decisiones de cómo.

## Lo que hay hoy (leído el 2026-12-02 sobre `develop` 92fce6e0)

- **Conector**: `apps/mcp/src/nexus_mcp/servers/amigable_cobro/` (`client.py`, `schemas.py`, `tools.py`). Tiene 12 herramientas `billing.*`: 5 de lectura y 7 de escritura (`side_effects=("mutates_db",)`).
- **Recorridos del listado**: `_scan_for_phone` (lo usan `get_debtor_by_phone` y `get_my_debt`) no quita repetidas. `_find_existing_client` (lo usan `create_account` y `find_client`) sí las quita. Los dos paran en `max_pages`, 10 por defecto, sin decir si se quedaron cortos. `list_overdue` es una página de Amigable tal cual.
- **Pendiente**: `only_with_balance` filtra `balance > 0` y no mira el estado, así que una CANCELLED con saldo cuenta como pendiente. No hay una definición única.
- **Dominio**: `DEFAULT_BASE_URL` apunta a `cobro-api.amigable.app`. `bootstrap_api_key` (`services/connectors/service.py`) sustituye `credentials_ref` entero al reconectar y borra `endpoint_meta.base_url`.
- **Reintentos HTTP**: `BaseHTTPClient.request` reintenta dos veces tras un fallo de transporte o un 5xx, también en POST. Una escritura cuya respuesta se pierde puede registrarse dos veces.
- **Efectos por turno**: `_dispatch_tool` pasa toda herramienta con efecto por `turn_effects.tool_once`. La clave es `{turno}:{herramienta}:{n}`, así que un turno reintentado no repite el efecto. Dos llamadas iguales dentro del mismo turno llevan claves distintas.
- **Admins de solo lectura**: `pipeline.py` (~2043) quita del turno toda herramienta con `is_side_effecting`. La prueba es unitaria (`apps/worker/tests/unit/test_readonly_tool_filter.py`) y enumera la lista blanca de cobranza a mano.
- **Filtro por intención**: `billing.*` se ofrece en `book`, `queue`, `info` y `fallback`, no en `escalate` (`_with_connector_tools`). Las herramientas nuevas lo heredan sin tocar nada.
- **Recorte**: el runtime corta en 8.000 caracteres el JSON del sobre (`json.dumps(..., ensure_ascii=False)`) y añade «…[truncated]» al final.
- **Garantía 8**: `test_51` barre el registro entero buscando argumentos que nombran a una persona. El inventario está a tope: 32 de 32.
- **Catálogo**: la última migración es la `0246_support_tickets_v2`, y ningún worktree ha tomado la 0247. El patrón es upsert desde una instantánea JSON (`0058`, `0059`).

## Decisiones

### D1 — Cuatro herramientas nuevas, con nombres de operador

| Herramienta | Recurso de Amigable | Efecto | Requisitos |
|---|---|---|---|
| `billing.portfolio_summary` | `GET /cuentas-y-cobros/resumen` sin filtros | lectura | 1.1, 1.2, 1.3, 1.5 |
| `billing.collection_kpis` | `GET /analytics/kpis?period=` | lectura | 1.4, 1.5 |
| `billing.client_balance` | `GET /cuentas-y-cobros/resumen?client_name\|client_phone\|search` | lectura | 2.1, 2.2, 1.5 |
| `billing.register_global_payment` | `POST /cuentas-y-cobros/abono-global` | escritura | 6.* |

- **Argumentos de búsqueda**: `name`, `phone` y `document`, como `find_client`.
- **Negocio**: ninguna lleva `business_uuid`, `business_id` ni `base_url`. El negocio sale de la conexión, como hoy (1.5).
- **Contrato**: [contracts/tools.md](contracts/tools.md).
- **Alternativa descartada**: ampliar `find_client`. Mezclaría cuentas sueltas con saldos agregados en la misma salida.

### D2 — Un único recorrido del listado, sin repetidas

Un solo `_walk_accounts(client, max_pages)` sustituye a los tres bucles. Devuelve:
- las cuentas por id, sin repetidas;
- las páginas leídas y `last_page`;
- si llegó al final (`reached_end`).

El tope duro es 40 páginas (1.200 cuentas). Si lo alcanza, `reached_end=False`.

`list_overdue` deja de pasar una página de Amigable tal cual:
1. recorre el listado entero;
2. quita repetidas y filtra con D3;
3. ordena de forma estable (vencimiento, luego id);
4. devuelve **su propia** página de 20 cuentas.

Su `page` pasa a numerar esas páginas estables. Así, aunque el agente pida varias páginas, cada cuenta sale una vez (escenario 3.1). Cada llamada recorre de nuevo el listado: unas 9 peticiones para Mouna.

**Alternativa descartada**: guardar en memoria del proceso una instantánea por tenant. Daría páginas más rápidas, pero abre una caché compartida entre tenants que habría que probar en aislamiento. Con las reglas nuevas del prompt, el agente ya no recorre el listado para dar totales.

### D3 — «Pendiente» se define en una sola función

`is_pending(record)`: el estado no es PAID ni CANCELLED **y** el saldo es mayor que 0. Las OVERDUE entran (3.2).

La usan:
- `list_overdue`;
- la comparación con el resumen (3.3);
- el detalle de `client_balance`.

Leo tiene que confirmar qué cuenta su resumen como pendiente. Si cuenta distinto, se cambia aquí y en ningún otro sitio.

**Riesgo anotado**: si no coincide con el resumen, todo recorrido avisará de «puede estar incompleto». Entonces `create_account` pedirá confirmación siempre (3.4). Es seguro, pero molesto. Por eso la comprobación contra la API real (T060) bloquea el despliegue a Mouna.

### D4 — Lo que dicen las herramientas por teléfono (2.3)

`get_debtor_by_phone` y `get_my_debt` toman de `client_balance` (el resumen filtrado por teléfono):
- `found`;
- `total_balance`.

El resumen da saldos, no cuentas, así que el detalle (`debts`, con vencimientos) sigue saliendo de `_walk_accounts`. Ahora sin repetidas, y con un campo nuevo, `accounts_complete`: compara las cuentas pendientes encontradas con `pending_accounts_count` del resumen.

**Salida aditiva**: se añaden `pending_accounts_count`, `total_emitted`, `total_paid` y `accounts_complete`. No se quita ni se renombra nada. Estas dos herramientas cambian en el despliegue para todo agente que las tenga, no con la versión nueva de Mouna.

**Si el resumen falla**: la herramienta falla. No devuelve un total sumado del listado (caso límite 2).

**Interpretación del 2.3, a confirmar con Luis**: el saldo sale del resumen, pero los vencimientos de cada cuenta todavía obligan a recorrer el listado.

### D5 — El abono global, una sola vez (6.2)

Tres capas:

1. **Reintento del turno.** Ya lo cubre `tool_once` (`turn_effects`). `billing.register_global_payment` entra en `_EFFECT_BY_PREFIX` como `charge`, como `register_payment`.
2. **Dos llamadas iguales en el mismo turno.**
   - Clave: `{turno}:billing.register_global_payment:{hash(cliente resuelto, monto, método, fecha)}`, que la herramienta reclama en `turn_effects` antes del POST.
   - Si ya estaba: devuelve el resultado anterior con `replayed=true` y no vuelve a pagar.
   - Fuera de un turno de canal (Playground, crons) no hay turno: la escritura no corre en el Playground (`dry_run`).
   - Un segundo abono idéntico de verdad llega en otro turno, con su propia confirmación, y sí se registra.
3. **Sin reintento HTTP en el POST.**
   - El abono se llama con `max_retries=0`.
   - Si se agota el tiempo o hay un 5xx, la herramienta responde «puede que se haya registrado; compruébalo en Amigable antes de repetirlo» y no lo repite.
   - Un 4xx dice qué rechazó Amigable y se puede volver a intentar.

**Fuera de alcance, para Luis**: las escrituras que ya existen (`register_payment`, `add_charge`…) sí se reintentan dos veces en un fallo de transporte o un 5xx. Es el mismo riesgo de cobro doble, pero la spec no lo cubre.

**Alternativa descartada**: una tabla nueva de recibos. `turn_effects` ya es durable, está en la RLS y lo usa el runtime.

### D6 — El abono nunca a un cliente ambiguo (6.3)

1. La herramienta resuelve el cliente con `client_balance` y exige **exactamente una** coincidencia.
   - Con cero, no registra nada y dice que no lo encontró.
   - Con más de una, no registra nada y devuelve los candidatos para que el agente pregunte.
2. El POST lleva el identificador más preciso del deudor resuelto: documento, si no teléfono, y si no el nombre exacto que devolvió Amigable. Nunca el nombre parcial que escribió el administrador.

### D7 — El resultado cabe en el tope por diseño (1.2)

Presupuesto de 6.000 caracteres para la salida, medido con el mismo `json.dumps(..., ensure_ascii=False)` del runtime. El sobre añade unos 100.

- **`portfolio_summary`**: los totales van primero (el modelo de salida declara su orden). El ranking se recorta al tope que pida el agente (10 por defecto, 50 como máximo) **y** al presupuesto. Siempre lleva `ranking_returned` y `ranking_total`.
- **`client_balance`**: tope de 20 coincidencias, con `match_count` total.
- **`list_overdue`**: 20 cuentas por página.

### D8 — Reconectar conserva el dominio (4.2)

`bootstrap_api_key`, al actualizar una conexión que ya existe, conserva de `endpoint_meta` las claves que el `credentials_form` del conector **no declara**, como `base_url`. Las que el formulario declara se sustituyen por las nuevas, como hoy.

Vale para todos los conectores por clave. Ninguno declara una clave sin rellenarla, así que no cambia nada de lo que el operador escribe. Lleva `/cso` (T051).

**Alternativa descartada**: añadir `base_url` al formulario. Es el campo con lista de permitidos que la spec deja fuera para Autofit.

### D9 — El dominio por defecto (4.1)

- `DEFAULT_BASE_URL = "https://api-amigablecobro.amacruxlab.com/api/v1"`, también en el docstring.
- La ficha (`seeds/amigable_cobro.yaml`):
  - `vendor_url` pasa a `https://amigablecobro.amacruxlab.com`;
  - `docs_url` pasa a `https://amigablecobro.amacruxlab.com/docs`;
  - el comentario dice que hay escrituras (4.3).

El cron de recordatorios usa `_load_amigable_client`, así que hereda el cambio.

**`capabilities` de la ficha (T014, leído el 2026-12-03).** Solo se muestra: la
columna `connectors.capabilities` llega a la vista del catálogo y al panel de
operador, que la enseña como etiquetas y la usa en el buscador. Nada la lee para
permitir o negar una herramienta. La ficha pasa a `[read, write]`.
`auto_enable_destructive: false` sí gobierna algo —al conectar no se activan
solas las escrituras— y se deja como está; solo cambia su comentario, que decía
que no había escrituras.

### D10 — Garantía 8: el inventario sube 4, razonado

`client_balance` y `register_global_payment` buscan a un deudor del negocio por `phone` o `document`, como `find_client`. Son herramientas de operador:
- las ponen semillas `admin_only`, que solo contestan al personal;
- un admin de solo lectura no recibe la de escritura.

En `test_51`:
- entran las 4 parejas con la razón `_OPERATOR`;
- entran las dos herramientas en `OPERATOR_TOOLS`;
- el techo sube de 32 a 36, con el comentario de la subida.

`name` no está en el eje, como en `find_client`.

**Alternativa descartada**: un único argumento `query`. Saldría del barrido por el nombre, no porque no busque a una persona.

### D11 — Garantía 2: un barrido, no una lista

Prueba nueva en `apps/api/tests/isolation/`. Para **todas** las herramientas `billing.*` del registro, comprueba que:
- `side_effects` del registro coincide con `read_only` de la fila del catálogo;
- el filtro de solo lectura del pipeline quita exactamente las de escritura;
- ninguna herramienta nueva tiene en su esquema `business_uuid`, `business_id` ni `base_url` (1.5).

### D12 — El despliegue a Mouna

Se hace en el panel, con la sesión de Luis: una versión nueva de `agent_config` del tenant de Mouna que:
- añade las 4 herramientas;
- conserva las 12;
- suma al prompt las reglas del 5.2.

Se acepta en el Playground antes de publicar (5.3). Volver atrás es reactivar la versión anterior desde el panel (5.4); las conversaciones no dependen de la versión.

La semilla `cobranza_v1.yaml` recibe lo mismo (5.5). El texto de las reglas está en [contracts/tools.md](contracts/tools.md#reglas-del-prompt-52).

### D13 — Lo que se comprueba contra la API real antes de `main`

Las docs públicas no bastan para:
- cómo compara `client_phone` (exacto o por los últimos dígitos);
- qué busca `search` (si entra el documento);
- qué cuenta el resumen como pendiente;
- la forma real de la respuesta de `abono-global`.

T060 lo comprueba antes de abrir el PR a `main`:
- las lecturas, contra el negocio de muestra o, con el OK de Luis, contra Mouna;
- el abono, solo en el negocio de muestra.

Si `client_phone` es exacto, `client_balance` reintenta con `search` y filtra con `_phone_matches`. Esa rama se escribe solo si T060 la pide.

## Preguntas para Leo y Elias (las de la KB, más una)

1. ¿Qué cuenta `/resumen` como pendiente?
2. ¿Puede el listado desempatar por id?
3. ¿Se crean cuentas sin teléfono, o con el vencimiento el mismo día de su creación?
4. ¿Hay credenciales del negocio de muestra?
5. Las docs públicas llevan datos reales de Mouna.
6. **Nueva**: ¿acepta `abono-global` una clave de idempotencia, y cómo compara `client_phone` y `search`?

## Licencias

Sin dependencias nuevas.
