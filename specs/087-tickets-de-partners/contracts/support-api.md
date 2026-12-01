# Contrato: API de tickets (spec 087)

Todas las rutas con `extra="forbid"` en sus cuerpos y consultas: un campo que no está aquí es un
422. Los identificadores públicos son el `AU-n` (`ticket_ref`); los de adjuntos e imágenes en
espera son uuid.

**El parámetro de ruta se llama `{ticket_ref}`**, no `{ref}`: en la consola `{ref}` es la
referencia de un cliente y `test_console_scope.py` le exige su 404 de cliente (R14). Abajo se
escribe `{ref}` por brevedad.

## Consola — `/console/support/*`

Sesión de consola (token EdDSA de 60 s de la consola, `require_console_principal("partner:read")`).
El partner, la persona y el rol salen **siempre** de la sesión. Cualquier ticket que el partner no
alcance (ajeno, interno, oculto o inexistente) responde **404 `Unknown ticket`**, idéntico.

### `POST /console/support/uploads` — subir una imagen

`multipart/form-data` con un único campo `file`. 5 MB como mucho; PNG, JPEG o WebP por bytes
mágicos; nunca SVG. Se vuelve a codificar antes de guardar.

- **201** `{ "id": uuid, "content_type": "image/webp", "size_bytes": int, "width": int, "height": int, "filename": str }`
- **413** `{ "detail": "too_large" }` · **415** `{ "detail": "unsupported_type" }` · **429** límite de subidas.

### `DELETE /console/support/uploads/{id}` — descartar una imagen en espera

Solo la de la propia persona. **204**, o **404** opaco.

### `POST /console/support/tickets` — abrir

Dos formas, distinguidas por sus campos (R9). **Consola:**

```json
{
  "kind": "bug | idea | question",
  "title": "1..120",
  "body": "1..5000",
  "impact": "blocking | not_blocking | null",
  "client_ref": "str | null",
  "upload_ids": ["uuid", "… hasta 5"],
  "related_ref": "AU-n | null",
  "context": {
    "path": "str ≤ 300", "shell": "v1 | v2", "build": "str ≤ 40",
    "browser": "str ≤ 120", "viewport": "str ≤ 20", "language": "str ≤ 16",
    "timezone": "str ≤ 64", "client_ref": "str | null",
    "failed_request_ids": ["str ≤ 64", "… hasta 5"]
  }
}
```

`impact` solo con `kind = bug` (si no, 422). `role`, `user`, `partner`, `priority`,
`assignee_operator_id`, `labels`, `due_on`, `partner_visible` no existen en el cuerpo: 422.

**Companion** (sin cambios en lo que manda): `{ category, topic, need, checked, alternative, bridge, client_ref }`.

- **201** `{ "ticket_ref": "AU-134", "kind": str, "status": "new", "sla": str, "topic": str, "category": str | null, "opened_at": datetime }` — conserva `category`, `topic`, `sla` y `opened_at` de la respuesta de F4.
- **404** `client_ref` o `related_ref` que no alcanza · **409** `{ "detail": "upload_not_available" }` una imagen en espera que no es suya o ya se usó · **422** · **429**.

### `GET /console/support/tickets?state=open|resolved&q=`

`open` = cualquier estado no resuelto ni final; `resolved` = `resolved`, `closed`, `shipped`,
`declined`. `q` busca en título o `AU-n`. Orden: `last_activity_at` descendente. 200 como mucho.

```json
{ "items": [ {
  "ticket_ref": "AU-134", "title": str, "kind": str, "status": str,
  "client_ref": str | null, "client_name": str | null,
  "opened_by": { "kind": "person | companion | auphere", "name": str | null, "is_me": bool },
  "last_activity_at": datetime, "last_activity": { "kind": "reply | status | open", "by_name": str | null, "is_me": bool },
  "unread": bool
} ], "counts": { "open": int, "resolved": int } }
```

### `GET /console/support/tickets/{ref}`

```json
{
  "ticket_ref": str, "title": str, "body": str, "kind": str, "impact": str | null,
  "status": str, "client_ref": str | null, "client_name": str | null,
  "opened_by": { … como en la lista }, "opened_at": datetime,
  "context": { … lo que se guardó, sin claves de servidor },
  "related": { "ticket_ref": str, "title": str } | null,
  "related_from": [ { "ticket_ref": str, "title": str } ],
  "shipped_url": str | null,
  "auto_close_on": date | null,
  "attachments": [ attachment ],
  "timeline": [
    { "type": "message", "id": uuid, "author_kind": "partner | operator | system", "author_name": str,
      "is_me": bool, "body": str, "created_at": datetime, "attachments": [ attachment ] },
    { "type": "event", "kind": "open | status | reminder | link", "from_status": str | null,
      "to_status": str | null, "actor_name": str | null, "created_at": datetime }
  ],
  "can_reply": bool, "can_resolve": bool, "can_close": bool, "can_reopen": bool
}
```

`attachment` = `{ "id": uuid, "filename": str, "content_type": str, "width": int, "height": int, "available": bool }`.
`available = false` cuando se borró por retención (4.8, 13.1). **Nunca** salen prioridad,
asignación, etiquetas, fecha límite, notas internas ni eventos que no sean de los cuatro tipos; y
`blocked` se devuelve como `in_progress`.

### `POST /console/support/tickets/{ref}/messages`

`{ "body": "1..5000", "upload_ids": [≤5] }`. En `waiting_on_partner` o `resolved` pasa a
`in_progress`. En un final: **409** `{ "detail": "ticket_closed" }`. **201** con el mensaje.

### `POST /console/support/tickets/{ref}/transitions`

`{ "action": "resolve | close | reopen" }`. `resolve` desde un estado abierto de fallo o pregunta;
`close` y `reopen` solo desde `resolved`. Otra combinación: **409** `{ "detail": "invalid_transition" }`.
Las ideas no admiten ninguna. **200** con el detalle.

### `POST /console/support/tickets/{ref}/read`

Marca leído hasta ahora para la persona de la sesión. **204**.

### `GET /console/support/unread`

`{ "tickets": int }` — tickets visibles con algo de Auphere (`operator` o `system`) posterior a la
última lectura de la persona. Lo pide la consola con el mismo ritmo que la campana.

### `GET /console/support/attachments/{id}`

Los bytes, con su `Content-Type`, `Cache-Control: private, no-store` y
`Content-Disposition: inline`. 404 opaco si el partner no alcanza su ticket o el adjunto se borró.

## Panel — `/admin/tickets/*`

Token de servicio del panel (`require_admin_token`) **y** `X-Operator-Id` de un operador habilitado.
Lecturas: permiso `read`. Escrituras: permiso `operate` (403 `{ "detail": "forbidden" }` si no).
Sesión con `apply_admin_to_session`.

### `GET /admin/tickets?view=&kind=&partner_id=&priority=&assignee=&label=&q=`

`view`: `open` (por defecto), `unassigned`, `mine`, `waiting`, `internal`, `resolved`. Orden de
6.4. Cada fila: `ticket_ref`, `title`, `kind`, `partner` (`{id, name, slug}` o null),
`partner_visible`, `priority`, `status`, `assignee` (`{id, name}` o null), `labels`,
`sla` (`{ "state": "running | overdue | paused | none", "due_at": datetime | null }`),
`due_on`, `last_activity_at`, `source`.

### `GET /admin/tickets/counts`

`{ "views": { "open": n, "unassigned": n, "mine": n, "waiting": n, "internal": n, "resolved": n },
  "kinds": { "bug": n, "idea": n, "question": n, "task": n }, "nav": n }` — `nav` = nuevos sin
asignar (6.5).

### `POST /admin/tickets`

`{ kind: bug|idea|question|task, title, body, partner_id?: uuid, assignee_operator_id?: uuid,
   due_on?: date, partner_visible: bool, upload_ids?: [≤5] }`. `partner_visible` sin
`partner_id`: 422. Origen `panel`. **201** con el detalle.

### `GET /admin/tickets/{ref}`

El ticket entero: lo de la consola más `priority`, `assignee`, `labels`, `due_on`, `sla`,
`first_response_at`, `partner_visible`, `source`, todos los eventos, las notas internas en la línea
de tiempo (`"type": "note"`), el contexto completo con el rol y la persona, y
`partner_card` (`name`, `slug`, `balance`, `clients`, `open_tickets`, `created_at`, `links`,
`other_tickets` (5)).

### `PATCH /admin/tickets/{ref}`

Cualquiera de: `status`, `priority`, `assignee_operator_id` (o null), `labels`, `due_on`,
`shipped_url`, `partner_visible` (solo `true`; `false` sobre uno visible: 409). Cada cambio deja
su evento y su auditoría con el operador.

### `POST /admin/tickets/{ref}/messages` y `POST /admin/tickets/{ref}/notes`

`{ body, upload_ids? }` para la respuesta (409 si el ticket no es visible para el partner);
`{ body }` para la nota.

### `POST /admin/tickets/uploads` · `GET /admin/tickets/attachments/{id}`

Como en la consola, con `partner_id` NULL en la imagen en espera.

### `GET /admin/tickets/operators`

Los operadores a los que se puede asignar un ticket: `[{ id, name, email }]`. Solo los habilitados y con el permiso `operate` (admin y qa_operator); un viewer no lleva tickets. `PATCH` y `POST /admin/tickets` responden 422 a un `assignee_operator_id` que no cumpla lo mismo.

## Worker

`support-ticket-lifecycle`, cada 15 minutos, con elección de líder: recordatorio a los 3 días,
resolución a los 7, cierre a los 7, borrado de adjuntos a los 90 días de un final, y limpieza de
imágenes en espera de más de 24 h. Cada paso es un `UPDATE … WHERE <condición> RETURNING`, así
que correr dos veces no duplica nada (5.7).
