"""Mover un cliente de partner — spec 088 (fase fundacional).

Dos cosas, las dos sin tablas nuevas:

- **Un solo partner por cliente** (requisitos 2.3 y 1.4). Un disparador
  ``BEFORE INSERT OR UPDATE OF partner_id, tenant_id ON partner_tenants``
  rechaza un vínculo de un cliente con un partner si ya tiene otro con un
  partner **distinto** (sin contar la fila que se actualiza), con
  ``unique_violation`` y ``CONSTRAINT = 'uq_partner_tenants_one_partner'``: quien
  llama lo distingue de ``uq_partner_tenants_partner_tenant`` (el mismo partner
  con otra referencia), que sigue igual.

  No es ``UNIQUE (tenant_id)``: hay clientes con dos vínculos de antes de esta
  migración, y el disparador no mira lo que ya existe (CE-005 los cuenta
  después; el traslado y la reparación dejan uno solo).

  Antes de mirar, toma ``pg_advisory_xact_lock(hashtextextended('partner_tenants:'
  || tenant_id, 0))``: dos altas a la vez del mismo cliente con dos partners no
  pasan las dos. La segunda espera a que la primera termine y, en READ COMMITTED
  (el nivel de la aplicación), su consulta ve la fila ya confirmada. Quien vaya a
  bloquear también el cliente (el traslado, T032) debe tomar este mismo bloqueo
  **antes** que ``tenants … FOR UPDATE``: un alta concurrente lo toma primero y
  después espera la fila del cliente, y el orden contrario acabaría en deadlock.

  Saltarlo exige ``session_replication_role = replica`` (superusuario): es como
  se siembra un duplicado heredado en las pruebas (D18) y como vacía la base el
  ``conftest``.

- **Con qué partner se registró un pago** (requisito 5.4).
  ``tenant_payments.partner_id uuid NULL REFERENCES partners(id) ON DELETE SET
  NULL``. El relleno (T098, LOW 3 de ``/cso``) pone el partner que recibió el
  abono: el de su asiento en ``usage_ledger`` (``idempotency_key =
  'tenant_payment:' || id``, ``manual_payments.credit_key``). Antes de esta
  spec, ``partner_of`` abonaba al vínculo que devolviera un ``LIMIT 1`` sin
  orden: en un cliente con dos vínculos pudo ser el más nuevo, y anular el pago
  descontaría a quien no lo recibió. Sin asiento (un pago sin abono), el
  vínculo más antiguo del cliente (``ORDER BY created_at, partner_id``); sin
  vínculo, ``NULL``. Un cliente con solo ``tenants.partner_id`` también queda en
  ``NULL``, como lo registró ``partner_of``, que solo mira los vínculos.

  ``usage_ledger`` tiene RLS forzada por ``app.partner_id`` (0094) y en Aurora
  el usuario de la migración es su dueño sin ``BYPASSRLS``: un ``UPDATE … FROM
  usage_ledger`` sin contexto vería cero asientos y todo caería al vínculo más
  antiguo. Ver ``PAYMENTS_FROM_THE_LEDGER``.

- **La frase de la auditoría del traslado.** ``tenant.partner_moved`` en
  ``console_audit_vocabulary`` (categoría ``clients``): sin frase, la fila se
  leería como código en la Auditoría del partner de destino.

``downgrade`` quita el disparador, la función, la columna y la frase.

Revision ID: 0248_client_partner_move
Revises: 0247_amigable_cobro_v2
Create Date: 2026-12-03
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0248_client_partner_move"
down_revision: str | Sequence[str] | None = "0247_amigable_cobro_v2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: The partner whose book holds the payment's credit, one partner at a time.
#: ``usage_ledger`` has ``FORCE ROW LEVEL SECURITY`` by ``app.partner_id``
#: (0094); in Aurora this migration runs as the table's owner without
#: BYPASSRLS, so the policy applies to it and, unnamed, it would read no entry.
#: Each partner is named in turn with ``set_config(..., true)``, local to the
#: migration's transaction, and the GUC is emptied at the end: the way 0158
#: backfilled the same table. Not ``NO FORCE ROW LEVEL SECURITY`` for the
#: backfill: that is an ACCESS EXCLUSIVE lock on the ledger, which every turn
#: writes, held until the whole Alembic transaction commits (``env.py`` runs
#: one), and it lifts the policy for the owner meanwhile. The credit entry has
#: no client (``add_purchased`` writes ``tenant_id NULL``): the key alone
#: names the payment, and ``uq_usage_ledger_idempotency`` makes it one lookup.
PAYMENTS_FROM_THE_LEDGER = """
DO $$
DECLARE p uuid;
BEGIN
  FOR p IN SELECT id FROM partners ORDER BY id LOOP
    PERFORM set_config('app.partner_id', p::text, true);
    UPDATE tenant_payments tp
       SET partner_id = l.partner_id
      FROM usage_ledger l
     WHERE l.partner_id = p
       AND l.idempotency_key = 'tenant_payment:' || tp.id::text
       AND tp.partner_id IS NULL;
  END LOOP;
  PERFORM set_config('app.partner_id', '', true);
END $$;
"""

#: A payment without a credit entry: the client's oldest link, the rule
#: ``partner_of`` and ``owner_of`` follow; no link, ``NULL``. ``partner_tenants``
#: has no RLS.
PAYMENTS_FROM_THE_OLDEST_LINK = """
UPDATE tenant_payments tp
   SET partner_id = (
       SELECT pt.partner_id
         FROM partner_tenants pt
        WHERE pt.tenant_id = tp.tenant_id
        ORDER BY pt.created_at, pt.partner_id
        LIMIT 1
   )
 WHERE tp.partner_id IS NULL
"""

#: In this order: the book first, the link for what it did not name.
PAYMENTS_BACKFILL: tuple[str, ...] = (PAYMENTS_FROM_THE_LEDGER, PAYMENTS_FROM_THE_OLDEST_LINK)


def upgrade() -> None:
    # Behind a long transaction, waiting for these locks would queue every
    # sign-up and charge behind this step. Give up instead, and let the
    # deploy retry (review of 2026-12-04). Reset at the end: a later
    # migration in the same transaction keeps the default.
    op.execute("SET LOCAL lock_timeout = '10s'")
    op.execute(
        """
        CREATE OR REPLACE FUNCTION partner_tenants_one_partner()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            PERFORM pg_advisory_xact_lock(
                hashtextextended('partner_tenants:' || NEW.tenant_id::text, 0)
            );
            IF EXISTS (
                SELECT 1
                  FROM partner_tenants pt
                 WHERE pt.tenant_id = NEW.tenant_id
                   AND pt.partner_id <> NEW.partner_id
                   AND (
                       TG_OP = 'INSERT'
                       OR (pt.partner_id, pt.external_client_ref)
                          IS DISTINCT FROM (OLD.partner_id, OLD.external_client_ref)
                   )
            ) THEN
                RAISE EXCEPTION USING
                    ERRCODE = 'unique_violation',
                    CONSTRAINT = 'uq_partner_tenants_one_partner',
                    MESSAGE = format(
                        'client %s is already linked to another partner', NEW.tenant_id
                    );
            END IF;
            RETURN NEW;
        END;
        $$;
        """
    )
    op.execute(
        "CREATE TRIGGER trg_partner_tenants_one_partner "
        "BEFORE INSERT OR UPDATE OF partner_id, tenant_id ON partner_tenants "
        "FOR EACH ROW EXECUTE FUNCTION partner_tenants_one_partner()"
    )

    op.execute(
        "ALTER TABLE tenant_payments ADD COLUMN partner_id uuid NULL "
        "CONSTRAINT fk_tenant_payments_partner REFERENCES partners (id) ON DELETE SET NULL"
    )
    for statement in PAYMENTS_BACKFILL:
        op.execute(statement)

    op.execute(
        "INSERT INTO console_audit_vocabulary "
        "(action, category, severity, summary_es, summary_en) "
        "VALUES ('tenant.partner_moved', 'clients', 'warning', "
        "'{actor} trasladó {client} a este partner', '{actor} moved {client} to this partner') "
        "ON CONFLICT (action) DO NOTHING"
    )
    op.execute("SET LOCAL lock_timeout TO DEFAULT")


def downgrade() -> None:
    op.execute("DELETE FROM console_audit_vocabulary WHERE action = 'tenant.partner_moved'")
    op.execute("ALTER TABLE tenant_payments DROP COLUMN IF EXISTS partner_id")
    op.execute("DROP TRIGGER IF EXISTS trg_partner_tenants_one_partner ON partner_tenants")
    op.execute("DROP FUNCTION IF EXISTS partner_tenants_one_partner()")
