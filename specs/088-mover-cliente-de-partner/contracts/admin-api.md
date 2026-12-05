# Contrato: API del panel para la pertenencia de un cliente

Todas las rutas van bajo `/admin`, con el token de administración. Las que escriben exigen además `X-Operator-Id` (el operador de la sesión del panel). Las que cambian la pertenencia (§1, §2, la asignación y la reparación de §3, y §4) exigen que ese operador esté habilitado y tenga el permiso `money` (spec 079): si no, `403 forbidden` (1.5, D17). El panel, además, no enseña el campo sin ese permiso. Los errores llevan `detail.code`, que es lo que el panel traduce.

## 1. Vista previa del traslado — nueva

`GET /admin/tenants/{tenant_id}/partner-move?to={partner_id}[&ref={ref}]`

No escribe nada (1.1). `ref` es la referencia que el operador escribe cuando la propuesta está ocupada (3.5); sin ella se propone la del origen.

`200`:

```json
{
  "tenant_id": "uuid",
  "tenant_name": "Amigable Cobro",
  "from_partner": {"id": "uuid", "name": "Amacrux - DEMO"},
  "to_partner": {"id": "uuid", "name": "amacrux"},
  "ref": "mouna",
  "ref_proposed": "mouna",
  "travels": {
    "conversations": 0, "contacts": 0, "agents": 0, "channels": 0, "connectors": 0
  },
  "closes": {
    "api_keys": 0,
    "machines": 0,
    "signup_links": 0,
    "people": 0,
    "invitations": 0,
    "phones": 0,
    "bag_balance_micros": 0,
    "bag_currency": "USD"
  },
  "keeps_answering": {"answers": true, "reason": "unlimited"},
  "not_allowed": {
    "connectors": ["slug"],
    "models": [{"agent_name": "Cobros", "model_id": "luna"}],
    "channel_betas": ["instagram"]
  },
  "repairs": ["links_disagree"],
  "receipt_by_destination": true,
  "blockers": [{"code": "workflow_packs"}],
  "can_confirm": false,
  "preview_hash": "sha256-hex"
}
```

- `keeps_answering.reason`: `unlimited` (sí, por el consumo ilimitado) o `needs_balance` (no hasta que el destino asigne saldo) (6.1).
- `not_allowed` no bloquea (6.2).
- `blockers` usa los códigos de [data-model.md](../data-model.md) §3; con alguno, `can_confirm` es `false` (6.4).
- `bag_balance_micros` es el saldo de ahora; vuelve lo que quede al confirmar.
- `closes.people`, `closes.invitations` y `closes.phones` (I23, Luis 2026-12-03: «Todas fuera, se reinvitan»): las personas activas del cliente, sus invitaciones pendientes y sus teléfonos vivos. Todas pierden el acceso, y el destino las vuelve a invitar por `POST /console/clients/{ref}/client-members`. Por eso `travels` ya no las cuenta (cambio del contrato del 2026-12-03, antes de fusionar).
- `preview_hash` cubre los ids de las personas y de las invitaciones, no los teléfonos (D6).

Errores: `404 unknown_client`, `404 unknown_partner`, `409 no_partner` (el cliente no tiene partner: se asigna por Facturación), `409 same_partner`, `422 invalid_ref`.

## 2. Confirmar el traslado — nueva

`POST /admin/tenants/{tenant_id}/partner-move`

```json
{"to_partner_id": "uuid", "external_client_ref": "mouna", "preview_hash": "sha256-hex"}
```

Recalcula la vista previa dentro de la transacción del traslado. Aplica todo o nada (2.1, 2.2).

`200`:

```json
{
  "tenant_id": "uuid",
  "from_partner_id": "uuid",
  "to_partner_id": "uuid",
  "ref": "mouna",
  "closed": {
    "api_keys": 1, "machines": 0, "signup_links": 0,
    "people": 2, "invitations": 1, "phones": 1,
    "bag_returned_micros": 0, "bag_currency": "USD"
  },
  "repaired": [],
  "moved_at": "2026-12-03T18:00:00Z"
}
```

- `closed.people`, `closed.invitations` y `closed.phones`: lo que el traslado cerró de las personas del cliente (I23). Va igual en `tenant.partner_moved`. Las membresías e invitaciones quedan en `revoked`, los teléfonos cerrados con `member_removed` y las sesiones web de esas personas cerradas, salvo la de quien además es miembro activo de un partner.

Errores:
- `409 move_blocked` con `blockers` (7.x): no cambió nada;
- `409 preview_stale`: algo de lo que decide el traslado cambió desde la vista previa; el panel la vuelve a pedir y la enseña;
- `400` sin operador, `403 forbidden` sin `money`, `404 unknown_client`, `404 unknown_partner`, `409 no_partner`, `409 same_partner`, `422 invalid_ref`.

## 3. Facturación — cambia

`PUT /admin/tenants/{tenant_id}/billing`

Cuerpo de siempre (`partner_id`, `billing_plan_id`, `price_override_cents`, `billing_effective_from`), con un campo nuevo opcional: `external_client_ref`, la referencia al asignar.

Qué pasa con `partner_id`:

| El cliente… | `partner_id` enviado | Resultado |
|---|---|---|
| no tiene partner | un partner | **Asignación** (1.2): vínculo con la referencia dada o la propuesta y `tenants.partner_id`. Rechazos posibles: `ref_taken`, `destination_full`, `destination_inactive`, `client_archived`. |
| no tiene partner | `null` | Nada cambia. |
| tiene partner | el mismo | Si está incoherente, **reparación** (2.5); si no, nada. Si la reparación borra el vínculo de otro partner, cierra lo que ese partner podía seguir usando, como el traslado: revoca los enlaces de alta vivos del cliente (todos: la tabla no lleva partner) y cierra los enlaces vivos de las máquinas de ese partner. No revoca claves de API. |
| tiene partner | `null` | `409 partner_required` (1.3). |
| tiene partner | otro | `409 move_requires_preview` (1.1): el traslado va por §1 y §2. |
| — | un id que no existe | `422 unknown_partner` (como hoy). |

La respuesta suma tres campos a la de siempre:
- `external_client_ref`: la referencia en su partner, o `null`;
- `repaired`: lo reparado en esta llamada, o `[]`;
- `closed`: `{"machines": 0, "signup_links": 0}`, lo que la reparación de esta llamada cerró de los partners cuyo vínculo borró. Ceros si no borró ninguno (una reparación `no_link`, o una que solo corrige `tenants.partner_id`). Lo mismo va en el evento `tenant.repaired`.

## 4. Vincular desde la ficha del partner — cambia

`POST /admin/partners/{partner_id}/tenants`

Si el cliente ya pertenece a otro partner: `409 use_move` (1.4). Si no tiene partner, hace la misma asignación que §3, que escribe también `tenants.partner_id`.

## 5. Consumo ilimitado — cambia

`GET` y `PUT /admin/tenants/{tenant_id}/consumption` suman un campo: `would_stop: bool | null`.

`would_stop` responde a «si se apaga ahora, ¿la puerta del turno dejaría de abrir?». Es la misma regla que la puerta, sin el ilimitado (8.1). Vale `null` si no se pudo leer; el panel avisa también en ese caso.

## 6. Pagos — cambia

- `POST /admin/tenants/{id}/payments/{payment_id}/void` y `POST /admin/partners/{pid}/payments/{payment_id}/void`: `409 payment_partner_changed` cuando el pago se registró con un partner que ya no es el del cliente (5.4).
- `POST /admin/partners/{pid}/payments/{payment_id}/credit`: `409 payment_partner_changed` en el mismo caso.
- `GET /admin/partners/{pid}/payments`: los pagos registrados con ese partner, más los de antes de esta spec de sus clientes de hoy.
- `TenantPaymentOut` y `PartnerPaymentOut` suman `partner_id`.
