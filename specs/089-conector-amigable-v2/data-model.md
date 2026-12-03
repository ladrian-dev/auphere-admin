# Modelo de datos: Conector Amigable Cobro v2

**Sin tablas ni columnas nuevas.** Lo que cambia son filas y la forma de un JSON que ya existe.

## Filas de `tool_catalog` (migración `0247_amigable_cobro_v2`)

Upsert desde `apps/api/alembic/data/0247_amigable_cobro_v2.json`, con el patrón de la `0058` (`ON CONFLICT (name) DO UPDATE`, `connector_id` de `amigable_cobro`).

| `name` | `side_effects` | `read_only` | `destructive` | `capability_tags` |
|---|---|---|---|---|
| `billing.portfolio_summary` | `[]` | true | false | `billing, collections, read` |
| `billing.collection_kpis` | `[]` | true | false | `billing, collections, read` |
| `billing.client_balance` | `[]` | true | false | `billing, collections, read` |
| `billing.register_global_payment` | `["mutates_db"]` | false | true | `billing, collections, write` |

`destructive` solo se muestra (la etiqueta «Cambia datos» del panel y la consola; el runtime no lo lee): el abono va `true`, como las escrituras de la `0046`. Corregido en la implementación el 2026-12-03; el plan decía `false`.

**Se ponen al día** la descripción y los esquemas de `list_overdue`, `get_debtor_by_phone`, `get_my_debt`, `find_client` y `create_account`: los campos nuevos de salida y lo que dice cada una. Lo demás de esas filas no se toca.

**La instantánea se genera desde el registro, no a mano**: así el JSON y lo que ve el modelo no divergen. La prueba de D11 lo comprueba.

**`downgrade`**:
- borra las 4 filas nuevas;
- devuelve las 5 puestas al día a su instantánea anterior (`0045`, `0046` y `0059`).

## `tenant_connectors.credentials_ref` (forma sin cambios)

```json
{"tenant_credentials_id": "<uuid>", "endpoint_meta": {"business_uuid": "<uuid>", "base_url": "<opcional>"}}
```

Lo que cambia es la regla al reconectar (D8): `endpoint_meta` nuevo = lo que trae el formulario + las claves anteriores que el `credentials_form` del conector no declara.

## `turn_effects` (filas, tabla sin cambios)

| Clave | Cuándo | Efecto |
|---|---|---|
| `{turno}:billing.register_global_payment:{n}` | toda llamada, por `tool_once` | `charge` |
| `{turno}:billing.register_global_payment:{hash}` | la reclama la herramienta antes del POST (D5) | `charge` |

`hash` = sha256 de `{documento|teléfono|nombre resuelto, monto con 2 decimales, método, fecha}`, recortado a 32. **No lleva el nombre, el teléfono ni el documento en claro**: solo el hash. El resultado guardado lleva:
- los ids de las cuentas;
- los importes y los estados;
- `remaining_debt` y `leftover_unapplied`.

Nada que identifique al deudor.

## `agent_configs` de Mouna (operación, no código)

Una versión nueva, desde el panel:
- `tools` = las 12 actuales + las 4 nuevas;
- `system_prompt_rendered` = el vigente + el bloque de [contracts/tools.md](contracts/tools.md#reglas-del-prompt-52).

La anterior queda en el historial para volver atrás (5.4).

## Semillas

- **`services/templating/seeds/cobranza_v1.yaml`**: las 4 herramientas en `tools` y el bloque de reglas en el prompt. Se quita la instrucción de `list_overdue` «pagina; ofrece continuar», que empuja a sumar páginas.
- **`services/connectors/seeds/amigable_cobro.yaml`**:
  - el comentario dice que hay escrituras;
  - `vendor_url` y `docs_url` pasan a los de `amacruxlab.com`;
  - `capabilities: [read, write]`, si T014 confirma que ese campo solo se muestra. Si gobierna algo más, se deja como está y se anota.
