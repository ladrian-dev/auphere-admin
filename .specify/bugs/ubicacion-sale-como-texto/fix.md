# Bug Fix: la ubicación sale como texto `[location:lat=…]`

- **Slug**: ubicacion-sale-como-texto
- **Fixed**: 2026-12-10
- **Assessment**: ./assessment.md
- **Status**: applied

## Summary

El agente ya no puede mandar un pin. La herramienta `notification.send_location` ponía coordenadas inventadas por el modelo, y el cliente recibía la marca interna como texto. Ahora el agente da la dirección en texto, tal como está en la ficha, siguiendo una nota fija del runtime. Además, ninguna marca interna sale hacia el cliente, por ningún canal: ni como texto ni como pie de un archivo.

## Changes

| File | Change | Notes |
|------|--------|-------|
| `apps/channels/src/nexus_channels/markers.py` | added | La gramática de las marcas internas, en un solo sitio para la API y el worker. Se reconoce por prefijo o ficha exactos, nunca por «empieza por `[`». |
| `apps/worker/src/nexus_worker/runtime/pipeline.py` | modified | Cambios: <ul><li>`send_location` sale de `_NATIVE_OUTPUT_TOOLS`.</li><li>Nuevo `_NOT_OFFERED_TOOLS`. Se suma a `_NATIVE_TOOL_NAMES`, así la rama de conectores tampoco la ofrece en `info`. Se filtra en los dos filtros por intención.</li><li>Nuevo `_LOCATION_NOTE`. Va después de la nota del canal y antes del reloj del turno, así queda en el prefijo cacheado.</li></ul> |
| `apps/worker/src/nexus_worker/streams/outbound.py` | modified | Cambios: <ul><li>El pie pasa por `caption_or_none`.</li><li>El camino de texto lanza `InternalMarkerError` si el texto es una marca.</li><li>`_send_one` la aparca con `_fail_internal_marker`: `failed`, `failure_code="internal_marker"` y `outbound.outcome`, en `warning`, con canal y proveedor.</li></ul> |
| `apps/api/alembic/versions/0253_retire_send_location.py` | added | Marca la herramienta `deprecated`. La consola y el constructor dejan de ofrecerla. Quien ya la tiene sigue validando (`held_tools`). |
| `specs/096-logs-limpios/contracts/events.md` | modified | Nuevo resultado `internal_marker` en `outbound.outcome`. |
| `docs/canales.md` | modified | §9: las marcas nunca salen, y la ubicación va en texto. |
| `apps/channels/tests/test_markers.py` | added test | 24 casos: marcas reconocidas, textos de persona que no lo son, pies. |
| `apps/worker/tests/unit/test_bug_ubicacion_sale_como_texto.py` | added test | 16 casos (ver abajo). |
| `apps/api/tests/integration/test_bug_ubicacion_retira_send_location.py` | added test | Tras migrar, el catálogo la tiene `deprecated`. |
| `apps/api/tests/integration/channels/test_096_outbound_outcome.py` | modified test | Caso de punta a punta por `_send_one`: la marca no llega al adaptador y el evento dice `internal_marker`. El contrato pasa de quince a dieciséis resultados. |
| `apps/api/tests/unit/test_repo_tool_catalog.py` | modified test | `send_location` se une a las retiradas: 36 visibles, 42 en total. |
| `apps/worker/tests/unit/test_console_context.py` | modified test | Fija el orden de las notas de sistema: la política pasa del índice 4 al 5 por la nota nueva. |

## Diff Highlights

```python
# pipeline.py
_NOT_OFFERED_TOOLS: frozenset[str] = frozenset({"notification.send_location"})
...
    return tuple(t for t in base + tuple(extras) if t not in _NOT_OFFERED_TOOLS)

# outbound.py, camino de texto
    if is_internal_marker(msg.content):
        raise InternalMarkerError(msg.content or "")
    return await adapter.send_text(...)
```

## Tests Added or Updated

- `test_send_location_is_never_offered_even_when_whitelisted[*]`: ninguna intención la ofrece, aunque esté en la lista blanca.
- `test_the_other_native_tools_are_still_offered`: `send_image` sigue ofreciéndose.
- `test_every_turn_carries_the_location_note`: la nota dice que pregunte cuál, que mande la regla y que no invente. Sin sedes, busca en la información del negocio.
- `test_the_location_note_goes_before_the_turn_clock_so_it_stays_cached`.
- `test_a_location_marker_never_reaches_the_customer` y `test_a_media_row_without_its_file_does_not_send_its_marker`.
- `test_products_without_catalog_never_fall_back_to_the_marker`: un componente sin cuerpo (`[interactive]`) sin catálogo ya no sale como texto.
- `test_text_that_only_looks_like_a_marker_goes_out_intact`: «[Nota] mañana cerramos a las 5» sale tal cual.
- `test_a_marker_caption_is_sent_as_no_caption[*]` y `test_a_real_caption_is_kept`.
- `test_a_refused_marker_is_parked_failed_with_its_own_code`.
- `test_an_internal_marker_says_internal_marker_and_never_goes_out`: integración, por `_send_one`.
- `test_send_location_is_retired_from_the_catalog`: integración, tras la 0253.

## Local Verification

Primero se vieron en rojo: `ImportError` por `InternalMarkerError` y `nexus_channels.markers`. Después, en verde:

- `./scripts/verify.sh lint`: ruff y `mypy --strict` de api, worker, channels, mcp y renderer, todo en verde.
- Worker completo (`uv run --with lupa pytest apps/worker/tests`): 1447 passed.
- Channels y MCP completos: 600 passed.
- API sobre la base propia `nexus_test_102`: 5157 passed y 1 skip en 11 min 54 s. Cubre el aislamiento completo, el catálogo, la consola de herramientas, el validador, los canales de integración y el dry-run MCP.
  - Dio dos rojos esperados: `test_repo_tool_catalog`, que fija las herramientas retiradas.
  - Se corrigieron, y el fichero pasó en verde (5 passed).
  - Las pruebas del bug, tras el último cambio: worker 17 passed y marcas 26 passed.

## Deviations from Assessment

1. **La consola deja de ofrecerla por el catálogo, no por `capability_names.py`.** Se usa el mecanismo existente: el estado `deprecated`, como `booking.*` en la 0205. Hace falta la migración 0253. `capability_names.py` conserva el nombre, porque los agentes que la tienen siguen mostrándolo.
2. **La nota no remite solo a «Sedes».** Solo las sedes guardan dirección. Un negocio sin sedes puede tenerla escrita en la información, en una regla o en una FAQ. Remitir solo a «Sedes» habría hecho que ese agente dijera que no la tiene, que es peor que hoy.
3. **`[sticker]`, `[interactive]` y `[comprobante]` entran en las marcas.**
   - `[sticker]` no lo escribe nadie hoy, pero lo usa la spec 103, y así no hay una segunda lista.
   - `[interactive]` es el contenido de un componente sin cuerpo. Si se pierde el catálogo, la vuelta a texto de los productos lo habría mandado al cliente: ahora esa vuelta pasa por la misma guarda.
   - `[comprobante]` es la fila del comprobante de un pago.
4. **El fallo se registra en `warning`**, con canal y proveedor. No va en `_POLICY_OUTCOMES`: es un error de quien escribió la fila, no una regla que se cumple.

## Follow-ups

- **Eval del constructor «Pregunta la dirección»** (`agent_draft.py`). La juzga un modelo y corre por agente, así que se comprueba en staging. Allí también: Autprod / Jemma, «¿dónde están?», con una sede y con varias.
- **Prompts que nombran `send_location`.** Si las instrucciones de algún agente dicen «usa send_location», el modelo ya no la tiene. Manda la nota. Conviene buscarlo en staging y en prod antes de main.
- **Filas antiguas `[location:…]` en la Bandeja.** Las traduce la spec 103 (historia 5), al leer.
