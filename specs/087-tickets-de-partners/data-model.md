# Modelo de datos: tickets de partners (spec 087)

Una migración nueva sobre `tickets` y `ticket_events` (0099 y 0101 de F4). Todas las tablas con
`ENABLE` + `FORCE ROW LEVEL SECURITY`, `GRANT` a `nexus_app`, y la política de administración
`<tabla>_admin_unscoped` (`current_setting('app.is_admin', true) = 'true'`).

`GUC` abrevia `(NULLIF(current_setting('app.partner_id', true), ''))::uuid`.

## `tickets` (se amplía)

| Columna | Tipo | Regla |
|---|---|---|
| `partner_id` | uuid NULL | **Pasa a opcional.** NULL = interno |
| `kind` | text NOT NULL | `bug` · `idea` · `question` · `task` |
| `title` | text NOT NULL | 1–120 caracteres |
| `body` | text NOT NULL | 1–5000 caracteres |
| `source` | text NOT NULL | `console` · `companion` · `panel` |
| `impact` | text NULL | `blocking` · `not_blocking`; solo si `kind = 'bug'` (CHECK) |
| `priority` | text NOT NULL DEFAULT `normal` | `low` · `normal` · `high` · `urgent` |
| `status` | text NOT NULL | unión de R5; el CHECK de F4 se sustituye |
| `assignee_operator_id` | uuid NULL | FK a `operator_auth.principals(id)` ON DELETE SET NULL |
| `labels` | text[] NOT NULL DEFAULT `{}` | cada una 1–32 caracteres, como mucho 10 |
| `due_on` | date NULL | |
| `context` | jsonb NOT NULL DEFAULT `{}` | claves cerradas (R10) |
| `partner_visible` | boolean NOT NULL DEFAULT true | CHECK: `partner_id IS NOT NULL OR NOT partner_visible` |
| `related_ticket_id` | uuid NULL | FK a `tickets(id)` ON DELETE SET NULL |
| `shipped_url` | text NULL | solo si `status = 'shipped'`; `https://` |
| `opened_by_name` | text NULL | nombre visible de quien abrió, en el momento de abrir |
| `response_due_at` | timestamptz NULL | R6 |
| `first_response_at` | timestamptz NULL | R6 |
| `status_changed_at` | timestamptz NOT NULL DEFAULT now() | base de los plazos de 3 y 7 días |
| `waiting_reminded_at` | timestamptz NULL | una vez por espera (5.3) |
| `closed_at` | timestamptz NULL | al llegar a un final; base de los 90 días |
| `attachments_purged_at` | timestamptz NULL | R12 |
| `last_activity_at` | timestamptz NOT NULL DEFAULT now() | orden de la lista del partner |
| `category`, `need`, `checked`, `alternative`, `bridge` | (F4) | se conservan para el Companion; `category` y `need` pasan a NULL |

Se conservan `ticket_ref` (único, `AU-n` de `console_support_ticket_seq`), `topic`, `sla`,
`client_ref`, `opened_by`, `opened_at`, `updated_at`.

**Política del partner** (sustituye `tickets_partner_isolation`):

```sql
USING (partner_id = GUC AND partner_visible)
WITH CHECK (partner_id = GUC AND partner_visible)
```

Un ticket con `partner_id` NULL nunca la cumple (12.4).

**Migración de las filas de F4** (11.3): `kind` ← `help`→`question`, `capability`→`idea`;
`title` ← primera línea de `need` (120); `body` ← `need`; `source` ← `companion`;
`status` ← `open`→`new`, `pending`→`in_progress`, `closed`→`closed`; `closed_at` ←
`updated_at` si `closed`; `status_changed_at` y `last_activity_at` ← `updated_at`;
`partner_visible` ← true. Las de F4 solo pudieron abrirse por el Companion: el único POST era el
suyo.

Índices: `(partner_id, last_activity_at DESC) WHERE partner_visible`, `(status)`,
`(assignee_operator_id) WHERE status NOT IN (finales)`, `(response_due_at) WHERE response_due_at IS NOT NULL`,
`(closed_at) WHERE attachments_purged_at IS NULL`.

## `ticket_messages` (nueva) — lo que ve el partner

| Columna | Tipo | Regla |
|---|---|---|
| `id` | uuid PK | |
| `ticket_id` | uuid NOT NULL | FK a `tickets` ON DELETE CASCADE; UNIQUE `(id, ticket_id)` |
| `author_kind` | text NOT NULL | `partner` · `operator` · `system` |
| `author_actor` | text NOT NULL | `console:<email>`, `companion:<id>`, `operator:<email>`, `system` |
| `author_name` | text NOT NULL | lo que se pinta: «Marta Ruiz», «Laura de Auphere», «Equipo de Auphere» |
| `operator_id` | uuid NULL | solo para `operator` |
| `body` | text NOT NULL | 1–5000 |
| `created_at` | timestamptz NOT NULL DEFAULT now() | |

La descripción del ticket **no** se duplica aquí: vive en `tickets.body`, y sus adjuntos cuelgan
del ticket con `message_id` NULL (ver adjuntos). Las respuestas son filas de esta tabla.

**Política del partner:** `EXISTS (SELECT 1 FROM tickets t WHERE t.id = ticket_messages.ticket_id)`
en `USING` y `WITH CHECK` (R3).

## `ticket_internal_notes` (nueva) — solo del equipo

| Columna | Tipo |
|---|---|
| `id` | uuid PK |
| `ticket_id` | uuid NOT NULL, FK a `tickets` ON DELETE CASCADE |
| `operator_id` | uuid NULL |
| `author_actor` | text NOT NULL |
| `author_name` | text NOT NULL |
| `body` | text NOT NULL (1–5000) |
| `created_at` | timestamptz NOT NULL DEFAULT now() |

**Solo la política de administración.** Ninguna política de partner (R4, 12.3).

## `ticket_attachments` (nueva)

| Columna | Tipo | Regla |
|---|---|---|
| `id` | uuid PK | |
| `ticket_id` | uuid NOT NULL | FK a `tickets` ON DELETE CASCADE |
| `message_id` | uuid NULL | NULL = adjunto de la descripción; si no, FK `(message_id, ticket_id)` → `ticket_messages(id, ticket_id)` ON DELETE CASCADE |
| `storage_key` | text NOT NULL | `support/<partner_id|internal>/<uuid>.<ext>` |
| `content_type` | text NOT NULL | `image/png` · `image/jpeg` · `image/webp` |
| `size_bytes` | integer NOT NULL | ≤ 5 MB |
| `width`, `height` | integer NOT NULL | de la imagen ya re-codificada |
| `filename` | text NOT NULL | nombre saneado, 120 |
| `created_at` | timestamptz NOT NULL DEFAULT now() | |

**Política del partner:** como los mensajes, por `tickets`. Un adjunto de un mensaje cuelga
también de su ticket, así que basta con el padre.

Como mucho 5 por mensaje (o por descripción): se comprueba en el servicio con la cuenta dentro de
la misma transacción.

## `ticket_uploads` (nueva) — imágenes en espera (R2)

| Columna | Tipo | Regla |
|---|---|---|
| `id` | uuid PK | |
| `partner_id` | uuid NULL | NULL = subida del panel |
| `uploaded_by` | text NOT NULL | `console:<user_id>` u `operator:<id>` |
| `storage_key`, `content_type`, `size_bytes`, `width`, `height`, `filename` | | como el adjunto |
| `created_at` | timestamptz NOT NULL DEFAULT now() | caduca a las 24 h |

**Política del partner:** `partner_id = GUC` (USING y WITH CHECK). Al usarla en un ticket o una
respuesta, el servicio exige además `uploaded_by` = la persona de la sesión, mueve la fila a
`ticket_attachments` (misma clave de almacenamiento) y la borra de aquí, en la misma transacción.

## `ticket_events` (se amplía)

| Cambio | |
|---|---|
| `partner_id` | pasa a NULL (los internos no tienen); la política ya no lo usa |
| `kind` | `open` · `status` · `priority` · `assign` · `labels` · `due` · `visibility` · `reminder` · `link` · `purge` |
| `to_status` | pasa a NULL (solo `status` y `open` lo llevan) |
| `from_status`, `to_status` | CHECK sobre la unión de R5 |
| `data` | jsonb NOT NULL DEFAULT `{}` (antes/después de lo que no es estado) |
| `actor_name` | text NULL — «Laura de Auphere», «Marta Ruiz», «Auphere» para el sistema |

**Política del partner:** sustituye `ticket_events_partner_isolation` por la de `tickets` (R3).
La consola solo pinta `open`, `status`, `reminder` y `link` (4.4); el resto es del panel.

## `ticket_reads` (nueva) — lo leído por persona

| Columna | Tipo |
|---|---|
| `ticket_id` | uuid NOT NULL, FK a `tickets` ON DELETE CASCADE |
| `reader` | text NOT NULL — `console:<user_id>` |
| `last_read_at` | timestamptz NOT NULL |
| PK | `(ticket_id, reader)` |

**Política del partner:** por `tickets` (R3). Sin lecturas del panel en esta entrega.

## Vocabulario de auditoría

Se siembran en `console_audit_vocabulary` (categoría `support`): `ticket.reply`, `ticket.note`,
`ticket.priority`, `ticket.assign`, `ticket.labels`, `ticket.due`, `ticket.visibility`,
`ticket.reminder`, `ticket.auto_resolve`, `ticket.auto_close`, `ticket.attachments_purged`, y se
actualiza `ticket.open` para no exigir `category`. `ticket.status` ya existe.

## Estados y transiciones

Ver `research.md` R5. El servicio (`services/support_tickets.py`) es la única puerta: la consola,
el panel, el Companion y el worker llaman a sus funciones, nunca escriben las tablas a mano.
