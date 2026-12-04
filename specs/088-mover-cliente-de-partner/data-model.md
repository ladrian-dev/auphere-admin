# Modelo de datos: Mover un cliente de partner

**Spec**: [spec.md](spec.md) · **Plan**: [plan.md](plan.md) · **Investigación**: [research.md](research.md)

Sin tablas nuevas. Una migración, `0248_client_partner_move`, y un servicio que es el único que escribe la pertenencia de un cliente.

## 1. Migración 0248

### 1.1 Un solo partner por cliente (2.3, 1.4)

Función y disparador `BEFORE INSERT OR UPDATE OF partner_id, tenant_id ON partner_tenants`:
- toma `pg_advisory_xact_lock` sobre el cliente, para que dos altas a la vez no pasen las dos;
- si ya existe un vínculo del mismo cliente con **otro** partner (sin contar la fila que se está actualizando), lanza `unique_violation` con `CONSTRAINT = 'uq_partner_tenants_one_partner'`.

No mira lo que ya existe: un cliente que hoy tenga dos vínculos no rompe la migración (CE-005 los cuenta después). El traslado y la reparación dejan uno solo.

`downgrade`: quita el disparador y la función.

### 1.2 Con qué partner se registró un pago (5.4)

`tenant_payments.partner_id uuid NULL REFERENCES partners(id) ON DELETE SET NULL`.
- **Se escribe al registrar** con el partner que recibe el abono (`manual_payments.partner_of`), o `NULL` si el cliente es directo.
- **Relleno** (T098): el partner que recibió el abono, el de su asiento en `usage_ledger` (`idempotency_key = 'tenant_payment:' || id`). Antes de esta spec, `partner_of` abonaba a un vínculo cualquiera (`LIMIT 1` sin orden), que en un cliente con dos vínculos pudo ser el más nuevo. Sin asiento, el vínculo más antiguo (`ORDER BY created_at, partner_id`); sin vínculo, `NULL`. El libro tiene RLS forzada por `app.partner_id`: el relleno lo lee partner a partner con el GUC, como la 0158, para que funcione con el usuario de Aurora.
- **Lectura**: la anulación y el reintento del abono se rechazan si el pago se registró con un partner que ya no es el del cliente. La lista de pagos de un partner pasa a ser la de los pagos registrados con él.

`downgrade`: quita la columna.

## 2. Lo que escribe el traslado

Una transacción, en el orden de [research.md](research.md) D3: los bloqueos, la vista previa recalculada, lo de plataforma con el rol de la conexión y el cliente declarado (`declare_tenant`), y la bolsa al final, porque `lower()` baja al rol de la aplicación. Los bloqueos van al principio, siempre en el mismo orden:
1. el cliente (`tenants … FOR UPDATE`);
2. sus vínculos (`partner_tenants … FOR UPDATE`);
3. los partners de origen y destino (`partners … FOR UPDATE`, ordenados por id);
4. la bolsa (`client_wallets … FOR UPDATE`), si existe.

| Tabla | Cambio | Requisito |
|---|---|---|
| `partner_tenants` | Primero se borran los vínculos que sobran. Queda uno: el del destino si ya existía, o el del origen. Ese pasa a `(destino, referencia)` y `created_at` al momento del traslado. Si no había ninguno, se crea. | 2.3, 2.4, 3.5 |
| `tenants` | `partner_id` = destino. Nada más: ni `slug`, ni `status`, ni `unlimited_consumption`. | 2.3, 3.6 |
| `client_access`, `client_memberships`, `client_invitations`, `client_phones` | `partner_id` = destino en todas las filas del cliente. `client_access` sigue como estaba (encendido y con sus módulos). | 3.2 |
| `client_memberships` (activas), `client_invitations` (pendientes) | `status = 'revoked'`; las filas se quedan. Una línea `client_member.revoked` por cada una en `audit_log`, firmada por el operador. Desde I23 (Luis, 2026-12-03): «Todas fuera, se reinvitan». | 3.2, 3.3 (enmendados) |
| `client_phones` (vivos) | `revoked_at = now()`, `revoked_reason = 'member_removed'`, sin destino de avisos. | 3.2 (enmendado) |
| `console_auth.principal_sessions` (de esas personas) | Se borran (`end_all_sessions`), salvo las de quien además es miembro activo de un partner. | 3.2 (enmendado) |
| `console_notifications` (`audience='client'`, partner de origen y referencia vieja) | `partner_id` y `external_client_ref` del destino. Las de `audience='partner'` se quedan con el origen. | 3.3, 4.3 |
| `console_notifications` (avisos de saldo del cliente) | `dedupe_key = NULL` en los de bolsa y saldo de este cliente, de cualquier audiencia. La fila queda; la clave se libera para que el destino pueda avisar ese mismo día. | 8.2 |
| `api_keys` (`tenant_id` = cliente, vivas: sin caducar y sin revocar o con la gracia de rotación corriendo) | `revoked_at = now()`, `grace_expires_at = NULL`, y una fila `tenant_key.revoke` por clave. | 4.4 |
| `device_client_links` (de máquinas del origen, vivos) | `removed_at = now()`. | 4.5 |
| `channel_signup_links` (del cliente, vivos: sin consumir, sin caducar, sin revocar) | `revoked_at = now()`. | 4.6 |
| `console_notifications` (`audience='partner'` del origen con la referencia vieja y `handled_at IS NULL`) | `handled_at = now()`. La fila queda en el origen. | 4.3, 4.6 |
| `embed_audit_log` | `client.moved_out` en el origen y `client.moved_in` en el destino, con la referencia y el operador. | 1.6 |
| `client_wallets` y su libro | Sin bolsa, nada (el destino la crea al asignar). Con saldo: `lower()` con el partner **de la bolsa** y la clave `move:{tenant}:{id del traslado}` (traspaso, asiento `bag_return` en su libro y asiento en la bolsa). Después la bolsa pasa al destino con saldo cero, sin objetivo de recarga y con los avisos rearmados; `month_base_micros` y `month_spent_micros` a cero. | 3.4, 4.1, 8.2 |
| `audit_log` (del cliente) | `tenant.partner_moved`: operador, origen, destino, referencias, lo cerrado y lo reparado. | 1.6 |

Lo que **no** se toca: `partner_allocations` (4.2), `usage_ledger`, `wallet_transfers`, recibos, tickets y Companion del origen (4.3), y todas las tablas del cliente sin partner (3.1).

## 3. Entidades

### Pertenencia (`OwnershipState`, calculada)

| Campo | De dónde |
|---|---|
| `tenant_partner_id` | `tenants.partner_id` |
| `links` | `[(partner_id, ref, created_at)]` de `partner_tenants`, ordenados por `created_at` |
| `owner` | el partner del vínculo más antiguo; si no hay vínculos, `tenant_partner_id` |
| `issues` | `links_disagree` (vínculos o registros con partners distintos), `no_link` (partner sin vínculo) |

Un cliente con solo el vínculo no tiene `issues` (2.4).

### Vista previa (`MovePreview`, calculada)

- Origen, destino y referencia propuesta.
- Lo que viaja (recuentos): conversaciones, contactos, agentes, canales y conectores.
- Lo que se cierra: claves, máquinas, enlaces de alta, personas, invitaciones pendientes, teléfonos de la app y saldo que vuelve.
- Si el agente seguirá respondiendo.
- Lo que el destino no permite.
- Lo que se repara.
- Los rechazos.
- `preview_hash`: la huella de lo que decide el traslado.

La huella cubre origen, destino, referencia, ids de claves, máquinas, enlaces de alta, personas activas e invitaciones pendientes (I23), reparaciones y rechazos. No cubre ni los recuentos ni el saldo, que cambian con cada turno: la pantalla dice «lo que quede al confirmar».

### Rechazos

| Código | Cuándo | Requisito |
|---|---|---|
| `workflow_packs` | Un partner que no es el destino tiene paquetes de flujos sobre el cliente | 7.1 |
| `destination_legacy_billing` | El destino no cobra de bolsas (`bags_active` falso) | 7.2 |
| `ref_taken` | La referencia está ocupada en el destino | 7.3 |
| `destination_full` | El destino está en su tope de clientes | 7.3 |
| `membership_from_partner_wallet` | Membresía viva con `payer='partner_wallet'` y estado distinto de `canceled` | 7.4 |
| `destination_inactive` | `partners.status` del destino no es `active` | 7.5 |
| `client_archived` | `tenants.status = 'archived'` | 7.5 |
| `same_partner` | El destino ya es el dueño | — (se repara por Facturación) |
| `no_partner` | El cliente no tiene partner: es una asignación, no un traslado | — (1.2) |

La asignación (1.2) solo aplica `ref_taken`, `destination_full`, `destination_inactive` y `client_archived`.
