# Bug Assessment: la ubicación le llega al cliente como texto interno

- **Slug**: ubicacion-sale-como-texto
- **Created**: 2026-12-10
- **Source**: pasted text. Luis, 2026-12-10, con una captura de WhatsApp de Autprod (Jemma's Hair Salón) y quejas de varios clientes.
- **Verdict**: valid
- **Severity**: high

## Report (verbatim or summarized)

> «Mira lo que pasa cuando le piden la ubicación o la dirección de un lugar: envía las coordenadas primero y luego es que envía la dirección que colocó el negocio. SIEMPRE debe enviar la dirección que está puesta en ese negocio o la sucursal si llega a existir, además de respetar si ya está definido como regla.»

En la captura, a «¿Dónde están ubicados?» el cliente recibe primero un mensaje con el texto literal `[location:lat=10.492600,lon=-66.852800]Jemma's Hair Salón — Chacao` y después la dirección de la sede con un enlace de Maps.

**Decisiones de Luis (2026-12-10):**

1. La dirección se da en texto: nombre de la sede y dirección de la ficha. Sin pin nativo.
2. No se añade un campo de enlace de Maps a la ficha. El enlace solo sale si está en las reglas, las FAQ o la información del negocio.
3. Si el negocio tiene varias sedes y no se sabe cuál, el agente pregunta cuál.
4. Una regla del agente sobre la ubicación sigue mandando.

## Symptom

Cuando el agente usa la herramienta `notification.send_location`, el cliente recibe la marca interna `[location:lat=…,lon=…]Nombre` como mensaje de texto, en vez de la dirección. Además, las coordenadas las escribe el modelo: la ficha no las guarda, así que pueden mandar al cliente a otro sitio. Lo esperado es la dirección exacta de la ficha, de la sede que corresponda.

Del mismo defecto, sin queja todavía: una imagen o un vídeo que el agente envía sin pie salen con el pie `[image]` / `[video]`.

## Reproduction

1. Un agente con `notification.send_location` en su lista blanca (Jemma, Autprod).
2. El cliente escribe «¿Dónde están ubicados?» por WhatsApp.
3. El modelo llama a `notification.send_location` con unas coordenadas y un nombre.
4. El despachador no sabe enviar una ubicación y manda el texto de la fila: `[location:lat=…]Nombre`.
5. El modelo responde además con la dirección en texto.

Para el pie: el agente llama a `notification.send_image` sin `caption`, y el cliente ve la imagen con el pie `[image]`.

## Suspected Code Paths

- `apps/mcp/src/nexus_mcp/servers/notification/tools.py:431` (`SendLocation`). Guarda la ubicación como `content="[location:lat=…,lon=…]Nombre"` (`:451`) y las coordenadas en `tool_calls`. Las coordenadas llegan del modelo (`schemas.py:137`, `SendLocationInput`).
- `apps/worker/src/nexus_worker/streams/outbound.py:1203`. El comentario lo dice: ubicación, contactos y sticker «fall through to text». El despachador no tiene rama de ubicación y el adaptador de WhatsApp (`whatsapp_meta/adapter.py`) no tiene `send_location`. Acaba en `send_text(text=msg.content)` (`:1209`), que manda la marca tal cual.
- `apps/worker/src/nexus_worker/streams/outbound.py:1158`. Solo quita del pie lo que empieza por `[media:`. Pero `tools.py:330` y `:387` guardan `"[image]"` y `"[video]"` cuando no hay pie, así que ese texto sale como pie.
- `apps/worker/src/nexus_worker/runtime/pipeline.py:662-677`. `_NATIVE_OUTPUT_TOOLS` ofrece `notification.send_location` al modelo en `book`, `queue`, `info` y `fallback` cuando el agente la tiene en la lista blanca.
- `apps/api/src/nexus_api/db/models/business.py:338` (`BusinessLocation`). La sede guarda nombre, dirección, teléfono y horario. **No tiene coordenadas.**
- `apps/api/src/nexus_api/services/business/compilation.py:137`. Las sedes, con su dirección, ya entran en el prompt en el bloque «Sedes:». El modelo tiene la dirección correcta. Lo que falla es la herramienta.
- `apps/api/src/nexus_api/api/console/capability_names.py:718` y `:1232`, y `apps/worker/src/nexus_worker/simulation/registry.py:78`. Nombran la herramienta en la consola y en la simulación.

## Root Cause Hypothesis

Confianza **alta**. `notification.send_location` se sembró en la 0020 pensando en un pin nativo que nunca se construyó. El despachador no tiene rama de ubicación, y el adaptador no sabe enviarla. La fila cae al camino de texto con la marca interna que se escribió para el panel de operador. No hay ninguna guarda que impida que una marca interna (`[…]`) salga como texto o como pie hacia el cliente. Con las coordenadas elegidas por el modelo, aunque se construyera el pin, no habría una fuente verificada.

## Proposed Remediation

**Preferred**:

1. **La herramienta sale del repertorio del modelo.** `notification.send_location` deja de ofrecerse en `_NATIVE_OUTPUT_TOOLS`, y la consola deja de ofrecerla para añadirla. Las listas blancas que ya la tengan quedan inertes: el runtime nunca la ofrece. La herramienta sigue registrada en el servidor MCP y en la simulación, sin uso, para no romper listas blancas guardadas ni versiones de agente. Si un día hay coordenadas verificadas en la ficha, se rehace sobre ellas.
2. **Una nota fija del runtime para la ubicación**, junto a las demás notas del sistema (`pipeline.py`, cerca de `_GENDER_NEUTRAL_NOTE`). Cuando pregunten dónde está el negocio o cómo llegar:
   - el agente da el nombre de la sede y su dirección exactamente como están en «Sedes»;
   - si hay varias y no sabe cuál, pregunta cuál;
   - si una regla del agente dice cómo responder a eso, manda la regla;
   - no inventa coordenadas, direcciones ni enlaces. Un enlace solo si está en las reglas, las FAQ o la información del negocio;
   - si la ficha no tiene dirección, lo dice.
   Va en el runtime y no en el prompt compilado: así vale para todos los agentes sin regenerarlos.
3. **Guarda en el despachador**: ningún texto ni pie que sea una marca interna sale hacia el cliente. Las marcas son `[location:`, `[media:`, `[image]`, `[video]`, `[audio]`, `[document]`, `[template:`, `[interactive:`, `[reaction:`, `[contacts]` y `[unsupported:`.
   - Un pie que es marca se envía sin pie.
   - Un texto que es solo marca no se envía: la fila queda `failed` con un motivo propio (`internal_marker`), y se registra un evento para vigilarlo.
   - La comparación es por prefijo exacto de la marca, no por «empieza por `[`»: un cliente puede escribir legítimamente un texto que empiece por corchete.

**Alternatives**:

- Construir el pin nativo (`send_location` en el adaptador, coordenadas confirmadas por el dueño). **Descartada por Luis**: dirección en texto, sin pin.
- Arreglar solo el despachador para que mande la dirección en vez de la marca. Seguiría saliendo un mensaje extra, duplicado con la respuesta del modelo, que ya trae la dirección. Y las coordenadas seguirían siendo del modelo.

**Files likely to change**:

- `apps/worker/src/nexus_worker/runtime/pipeline.py`: sacar la herramienta de `_NATIVE_OUTPUT_TOOLS` y añadir la nota de ubicación.
- `apps/worker/src/nexus_worker/streams/outbound.py`: la guarda de marcas, en el camino de texto y en el de pies.
- `apps/api/src/nexus_api/api/console/capability_names.py`: que la consola no ofrezca añadir `notification.send_location`.
- Las pruebas de cada una.
- `docs/` del despachador o del runtime, si describen los envíos nativos.

**Tests to add or update**:

- Worker: un turno con `notification.send_location` en la lista blanca no la ofrece al modelo, en ningún intent.
- Worker: la nota de ubicación está en los mensajes del sistema de cada turno con sedes, y dice «pregunta cuál» cuando hay más de una.
- Despachador: una fila de texto `[location:lat=…]X` no llega al adaptador y queda `failed` con `internal_marker`.
- Despachador: una imagen con contenido `[image]` sale sin pie; con un pie real, sale con él.
- Despachador: un texto de cliente o de operador que empieza por `[` y no es una marca sale intacto.
- Eval del constructor «Pregunta la dirección», que ya existe (`agent_draft.py:1161`): sigue en verde.

## Risks & Considerations

- **Agentes con versión que la nombran**: las listas blancas guardadas siguen conteniendo el nombre. El barrido de herramientas inexistentes no debe tratarla como retirada, porque la herramienta sigue existiendo.
- **Operadores que envían «[algo]» a mano**: la guarda solo actúa sobre las marcas exactas de la lista, y se prueba con textos de persona.
- **Instagram y Messenger**: el mismo despachador sirve a los dos; la guarda los cubre igual.
- **Aislamiento**: no toca fronteras. Ni rutas nuevas ni lecturas entre tenants.
- **Coste**: ninguno nuevo. Sale una llamada de herramienta menos.

## Open Questions

Ninguna: Luis cerró las cuatro el 2026-12-10.
