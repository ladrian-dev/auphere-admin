# Contrato — «Sugerir otra» (spec 084)

Sin ruta nueva. Cambia el cuerpo de una que ya existe.

## `POST /console/clients/{ref}/business/builder`

Permiso `clients:write`. Comprueba antes la partida «Construcción y pruebas» del partner.

### Cuerpo (opcional)

```json
{ "only": "faq" }
```

| Campo | Tipo | Qué hace |
|---|---|---|
| `only` | `"faq"` o ausente | `"faq"`: el constructor piensa **una** pregunta frecuente nueva («Sugerir otra»). Ausente o sin cuerpo: la pasada completa de siempre (políticas, preguntas y agentes) |

Cualquier otra clave → `422` (`extra="forbid"`). No se acepta `tenant_id`.

### Respuestas

| Código | Cuerpo | Cuándo |
|---|---|---|
| `202` | `{"job_id": uuid}` | Encolado; con `only: "faq"` y otro igual en marcha del mismo cliente, o en cola desde hace menos de 2 minutos, **su** id (no se encola otro) |
| `402` | `{"detail": {"code": "build_budget_exhausted"}}` | Sin partida; no se encola nada |
| `404` | el opaco de `resolve_mapping` | `ref` desconocido o de otro partner |

### El trabajo

`kind = "client_builder"`, `progress.input = {"only": "faq", "reason": "another"}`. Se lee con
`GET /console/jobs/{job_id}`. Al terminar (`done`):

```json
{ "sections": { "policies": [], "faqs": ["<id de la propuesta>"] }, "agents": [], "discarded": ["…"] }
```

`sections.faqs` vacío = ninguna distinta («No se nos ocurre otra distinta…»). `failed` con
`error_code = "builder_unavailable"` = el modelo no respondió tras los reintentos. La
propuesta nueva sale en `GET /console/clients/{ref}/business` → `suggestions`, con
`pointer = "/faqs/-"` y `proposed_value = {"q", "a"}`.

### Lo que cambia en la pasada completa

- Como mucho 2 propuestas `/faqs/-` nuevas por pasada.
- `proposed_value` de una pregunta es `{"q", "a"}`, sin `suggested` (las viejas lo
  conservan y siguen funcionando).
