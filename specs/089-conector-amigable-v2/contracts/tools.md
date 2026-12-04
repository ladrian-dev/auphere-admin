# Contrato: herramientas `billing.*` (spec 089)

Lo que ve el modelo y lo que se pide a Amigable. Los nombres de campo son los del esquema Pydantic; el negocio (`business_uuid`) y el dominio salen siempre de la conexión del tenant del turno y no son argumento de ninguna herramienta (1.5).

## Herramientas nuevas

### `billing.portfolio_summary` — lectura

- **Petición**: `GET /cuentas-y-cobros/resumen?business_uuid=<de la conexión>`, sin filtros.
- **Entrada**: `ranking_limit: int = 10` (1–50).
- **Salida**, en este orden (D7):

| Campo | De dónde |
|---|---|
| `total_pending_debt`, `pending_accounts_count`, `debtors_count`, `total_emitted`, `total_collected`, `collection_rate` | `summary`, sin tocar |
| `ranking_returned`, `ranking_total` | cuántos se devuelven y cuántos da Amigable |
| `ranking[]`: `rank`, `client_name`, `total_pending_debt`, `total_emitted`, `total_paid`, `pending_accounts_count` | `debtors_ranking`, en su orden; **sin** teléfono ni documento (1.3) |
| `note` | «Ranking recortado: N de M deudores.» cuando recorta |

- **Requisitos**: 1.1, 1.2, 1.3, 1.5.

### `billing.collection_kpis` — lectura

- **Petición**: `GET /analytics/kpis?business_uuid=…&period=<period>`.
- **Entrada**: `period: Literal["today","this_week","this_month","this_year","all_time"]`, obligatorio.
- **Salida**: `period`, `total_emitted`, `total_collected`, `total_pending`, `collection_rate`, `active_accounts`, `paid_accounts`, tal cual. `total_pending` aquí es emitido − cobrado del periodo; la descripción dice que el pendiente de la cartera sale de `portfolio_summary`.
- **Requisitos**: 1.4, 1.5.

### `billing.client_balance` — lectura

- **Petición**: `GET /cuentas-y-cobros/resumen`:

| Entrada | Cómo se busca (enmienda 2.4, 2026-12-03) |
|---|---|
| `name` | Con el filtro `client_name` de Amigable (parcial). |
| `phone` | En el ranking sin filtro, con `_phone_matches`, si trae a todos los deudores (`len(ranking) >= debtors_count`). Si no, con `client_phone`, y el resultado se filtra igual. |
| `document` | En el ranking sin filtro, `client_document` igual una vez normalizado, si trae a todos. Si no, con `search`, y el resultado se filtra igual. |

  Exactamente uno de los tres es obligatorio. `billing.register_global_payment` busca al cliente igual.
- **Salida**:
  - `match_count`;
  - `matches[]`: `client_name`, `client_phone`, `client_document`, `total_pending_debt`, `total_emitted`, `total_paid`, `pending_accounts_count`. Como mucho 20, cada uno por separado y nunca sumados (2.2).
  - `note`: cuando hay más de una coincidencia, «Varios clientes coinciden: pregunta a cuál se refiere».
- **Requisitos**: 2.1, 2.2, 1.5.

### `billing.register_global_payment` — escritura (`mutates_db`)

- **Entrada**:
  - `name | phone | document`: uno obligatorio;
  - `amount: float > 0`;
  - `payment_method: Literal["CASH","TRANSFER","CARD","PAGO_MOVIL","OTHER"]`;
  - `payment_date: str | None` (ISO 8601, de 8 a 32 caracteres). Si falta, no se manda y Amigable usa la fecha de hoy; la clave de «una vez por turno» lleva la fecha vacía;
  - `notes: str | None` (≤ 500).
- **Paso 1**: resuelve con la misma consulta de `client_balance`.
  - Si no encuentra a nadie: `ok=false` y «No encontré a ese cliente con deuda pendiente».
  - Si encuentra más de uno: `ok=false` con los candidatos, sin teléfono ni documento, y «Varios clientes coinciden: pregunta a cuál» (6.3).
- **Paso 2**: reclama la clave del turno (D5). Si ya estaba, devuelve el resultado de entonces con `replayed=true`.
- **Paso 3**: `POST /cuentas-y-cobros/abono-global` con `business_uuid`, `amount`, `payment_date` (solo si vino), `payment_method`, `notes` y **un** identificador del deudor resuelto: `client_document`, si no `client_phone`, y si no el `client_name` exacto de Amigable. Va sin reintento HTTP.
- **Salida**:
  - `ok`, `message`;
  - `affected_accounts[]`: `id`, `amount_paid`, `new_status`;
  - `remaining_debt`, `leftover_unapplied`, `replayed`.
- **Errores**:
  - si se agota el tiempo o hay un 5xx: `ok=false`, «Puede que se haya registrado: compruébalo en Amigable antes de repetirlo»;
  - un 4xx: `ok=false` con el motivo que da Amigable.
- **Requisitos**: 6.2, 6.3, 6.4. El 6.1 (confirmación) lo cubren la descripción y las reglas del prompt.

## Herramientas que cambian (salida aditiva: nada se quita ni se renombra)

| Herramienta | Cambio | Requisitos |
|---|---|---|
| `billing.list_overdue` | Recorre el listado entero (`_walk_accounts`), quita repetidas, filtra con `is_pending` (OVERDUE incluidas) y pagina en 20 estables. `page` numera esas páginas. Campos nuevos: `expected_pending` (del resumen, o `null` si falló), `complete` (bool o `null`) y `note`. `only_with_balance=False` devuelve todas sin repetidas. | 3.1, 3.2, 3.3 |
| `billing.get_debtor_by_phone`, `billing.get_my_debt` | `found` y `total_balance` salen de la fila del resumen de ese teléfono, buscada como en `client_balance`. `debts` sale del recorrido sin repetidas. Campos nuevos: `pending_accounts_count`, `total_emitted`, `total_paid` y `accounts_complete`. Si el resumen falla, la herramienta falla. **Enmienda 2.5:** si el resumen no trae a ese teléfono y el listado tiene cuentas suyas pendientes, la herramienta falla con «no sé su saldo ahora» en vez de dar 0. El esquema de salida no cambia. | 2.3, 2.4, 2.5, 3.1 |
| `billing.find_client` | El recorrido sin repetidas. Campo nuevo `listing_complete`. | 3.1, 3.4 |
| `billing.create_account` (comprobación de duplicados) | El recorrido sin repetidas. `WriteResultOutput` gana `listing_complete` (`null` en las demás escrituras). Si no hay duplicado pero el listado está incompleto: `ok=false`, «No lo encontré, pero el listado de Amigable puede estar incompleto: pregunta si ya existe; para crearla igual, confirma con force». Con `force` no se comprueba nada, como hoy. | 3.1, 3.4 |
| `max_pages` de las de arriba | Se mantiene en la entrada por compatibilidad, con un tope de 40. | — |

## Traza por llamada (enmienda, requisito 7)

Cada `billing.*` que pasa por `invoke`, que es como la llama el registro, deja una línea `amigable_cobro.call`:

- `info` si sale bien, `warning` si no (también si el turno se cancela con la llamada a medias: resultado `cancelled`);
- con la herramienta, `tenant_id`, el resultado, la duración, el host, las peticiones por recurso, el fallo de red o el estado HTTP, y los hechos del recorrido y de la búsqueda;
- sin datos personales, importes ni el texto de Amigable.

Campo a campo y con las consultas, en `docs/runbooks/amigable-cobro.md`. No cambia ningún esquema ni descripción del catálogo, así que no hay migración.

## Reglas del prompt (5.2)

Se añaden tal cual al prompt de Mouna y a `cobranza_v1.yaml`:

```text
CIFRAS DE LA CARTERA (Amigable Cobro)
- Total pendiente, número de deudores, emitido, cobrado, tasa de cobro y
  quién debe más: solo de billing.portfolio_summary.
- El saldo de un cliente: solo de billing.client_balance. Si devuelve varios
  clientes, da cada saldo por separado y pregunta a cuál se refiere. Nunca
  los sumes.
- Emitido y cobrado de hoy, esta semana, este mes, este año o de siempre:
  solo de billing.collection_kpis. Si piden otro periodo (un mes pasado
  concreto), di qué periodos hay y no calcules nada.
- Nunca sumes páginas de billing.list_overdue ni cuentas sueltas para dar
  un total. El listado sirve para ver cuentas una a una.
- Ninguna cifra de la cartera sin haber llamado a una herramienta en este
  mismo turno. Si Amigable no responde, dilo y no des cifras de memoria.
- Si una herramienta avisa de que el listado puede estar incompleto, no des
  por hecho que un cliente no existe: pregunta antes de crear una cuenta.
- Abono que cubre varias cuentas: antes de billing.register_global_payment,
  resume monto, cliente y método y pide confirmación; regístralo solo tras
  un sí explícito.
```
