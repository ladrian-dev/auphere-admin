# Especificación: El agente responde solo cuando toca

**Rama**: `102-cuando-responder` · **Creada**: 2026-12-10 · **Estado**: Borrador, enmendado el 2026-12-10 tras la investigación (`research.md`). Las decisiones de Luis están en la Entrada. El resto se tomó con criterio y queda en «Decisiones tomadas sin Luis».

> **Enmienda del 2026-12-10: lo que WhatsApp entrega.**
>
> - Cuando un cliente edita un mensaje, WhatsApp no manda el texto nuevo ni dice qué mensaje editó. El webhook trae `type: unsupported` con `unsupported.type: edit`, y nada más. Lo confirman:
>   - el ejemplo real del repo (`message_unsupported_error.json`, error 131051);
>   - la captura de Luis;
>   - la referencia de mensajes no soportados de Meta.
> - El formato con `original_message_id` existe, pero solo en los ecos de coexistencia: lo que edita o borra **el negocio** desde su app.
>
> Consecuencias:
>
> - **Decisión 2 (edición)**:
>   - se cumple entera en Instagram y Messenger;
>   - en WhatsApp solo se cumple que el agente no responde a la edición. La Bandeja dice que el cliente editó un mensaje, sin saber cuál.
> - **Decisión 4 (borrado)**: en WhatsApp se cumple solo si el borrado llega con el id del original. Lo primero del plan es capturar uno en staging.
> - **El Requisito 2 se escribe por plataforma**, y está preparado para que WhatsApp mande algún día el id y el texto.

**Entrada**: Luis, 2026-12-10: «Ya he recibido varios comentarios de parte de clientes que el agente responde cualquier mensaje que se le envía… Vamos a mejorar nuestro harness para que sea mucho más inteligente y decida qué mensajes debe responder y qué mensajes no, incluyendo saber cuándo un mensaje es la continuación de otro para que no responda por cada mensaje». Con una captura de la bandeja (Carito): «Hola, si, confirmada v», una edición que se ve como `[unsupported:edit]`, y dos respuestas del agente, la segunda «Recibí tu mensaje, pero no puedo abrirlo».

Decisiones de Luis del mismo día:

1. «ok», «gracias» o 👍 sin nada pendiente: silencio. Un «sí» que responde a una pregunta del agente: responde.
2. Edición: si el agente aún no respondió, usa el texto nuevo. Si ya respondió, no responde otra vez, y la bandeja muestra «editado».
3. Sticker suelto: se trata como un 👍, así que silencio si no hay nada pendiente. Lo ilegible (foto de ver una vez, encuesta, tipo raro) recibe un aviso, «no puedo abrir ese tipo de mensaje, ¿me lo escribes?», una sola vez seguida.
4. Borrado en WhatsApp: se vacía, como ya pasa con Instagram y Messenger.
5. Un borrador descartado porque el cliente siguió escribiendo (como mucho dos seguidos) se cobra como un turno.
6. Todo va junto a producción con la 103 y el arreglo de la ubicación, cuando esté probado en staging.

## Encabezado Auphere *(obligatorio)*

| Campo | Valor |
|---|---|
| **Superficie de confianza** | `0`: el webhook de Meta, el worker y la API que ya existen. No se abre ninguna superficie. |
| **Garantías de aislamiento tocadas** | **1 (RLS)** y **8 (cliente final dentro del tenant)**. Una edición o un borrado nombra otro mensaje por su id de la plataforma, y ese id llega de fuera. El servidor solo puede aplicarlo a un mensaje **de la misma conversación**, es decir, del mismo cliente final, del mismo canal y del mismo tenant. Un id que apunta a otra conversación se trata como no soportado y no toca nada. Se prueba con un barrido: ninguna edición o borrado con el id de un mensaje de otro cliente del mismo negocio, ni de otro negocio, cambia ese mensaje. **6 (logs)**: los eventos nuevos llevan el tenant y siguen el catálogo de la 096. |
| **Nota de KB que la justifica** | `[[research/2026-12-10-responder-cuando-toca]]` en `/Users/lmatos/Work/Auphere/nexus/` |
| **Qué se mide** | **Modelo, sin gasto nuevo por mensaje.** La decisión de responder viaja en la llamada de clasificación que ya existe. El silencio ahorra la respuesta. Un sticker suelto deja de pagar una llamada de visión. Un borrador descartado ya gastó su modelo y **se cobra como un turno** (decisión 5), igual que cualquier otro. Los descartes y los silencios se cuentan por negocio para vigilarlos. |

## Por qué

- **El agente no tiene forma de callar.** Antes del modelo solo se descartan los opt-out y las reacciones. El clasificador manda siempre a un manejador que responde, y una respuesta vacía se sustituye por una disculpa. La 047 (requisito 1.4) lo exige: ningún turno termina sin respuesta salvo pausa, audiencia o una persona al mando.
- **Una edición abre un turno.** WhatsApp la manda como un tipo que el adaptador no conoce. Se guarda `[unsupported:edit]`, se pierden el texto nuevo y el mensaje editado, y el modelo improvisa «no puedo abrirlo». Es la segunda respuesta de la captura.
  - En Instagram y Messenger las ediciones se descartan sin guardarse.
  - Los borrados de WhatsApp no se tratan.
- **Un sticker suelto abre un turno** y además paga una llamada de visión.
- **«Gracias» abre un turno.** El agente contesta «¡De nada! ¿Te ayudo con algo más?» y la conversación no se cierra nunca.
- **El cliente que sigue escribiendo recibe respuestas cruzadas.** La 047 agrupa las ráfagas con 3 s de espera desde el último mensaje, hasta 15 s. Pero si llega otro mensaje mientras el agente genera, la respuesta en curso sale igual, sin él, y otro turno contesta el nuevo.
- **Una persona que toma la conversación a mitad de turno no lo frena.** El agente comprueba si está al mando solo al empezar.
- **El modelo lee dos veces la misma ráfaga**: los mensajes 2 en adelante entran en el historial y también en el mensaje unido del turno.
- **La bandeja no sabe qué es cada mensaje.** Lo que guarda es el texto con marcas que lee el modelo. La 103 lo muestra bien. Esta spec guarda el tipo y los datos de cada mensaje que entra, porque también los necesita para decidir.

## Escenarios de usuario y pruebas *(obligatorio)*

### Historia 1 — Una edición o un borrado no abren un turno (Prioridad: P1)

Una clienta escribe «Hola, sí, confirmada v», el agente le confirma la cita y ella corrige el mensaje para quitar la «v». El agente no vuelve a escribir. En la bandeja, el mensaje sale con su texto nuevo y la marca «editado». Si lo hubiera corregido antes de que el agente respondiera, el agente habría respondido al texto corregido. Si lo borra, el mensaje se vacía en la bandeja y el agente no dice nada.

**Por qué esta prioridad**: es la queja de la captura y la respuesta más absurda que da hoy el agente.

**Prueba independiente**: en staging, con una cuenta real de Instagram, editar un mensaje ya respondido, editar uno antes de que el agente responda y borrar otro. Debe haber una sola respuesta, al texto corregido, y ninguna a la edición ni al borrado. Con un número real de WhatsApp, editar y borrar: ninguna respuesta del agente, y la Bandeja lo indica.

**Escenarios de aceptación**:

1. **Dado** un mensaje ya respondido (Instagram y Messenger), **cuando** el cliente lo edita, **entonces** el mensaje guarda el texto nuevo y la fecha de la edición, y el agente no responde.
2. **Dado** un mensaje que espera su turno (Instagram y Messenger), **cuando** el cliente lo edita, **entonces** el turno lee el texto nuevo y responde una sola vez.
3. **Dado** un mensaje que entró en un turno en curso (Instagram y Messenger), **cuando** el cliente lo edita, **entonces** el borrador se descarta y el turno siguiente responde al texto nuevo.
4. **Dado** cualquier mensaje del cliente, **cuando** lo borra, **entonces** se vacían su contenido y su archivo, queda marcado como eliminado y el agente no responde a ese borrado.
5. **Dado** una edición cuyo mensaje original no está en esa conversación, **cuando** llega, **entonces** se guarda como no soportada, sin turno, y no cambia ningún otro mensaje.
6. **Dado** una edición de WhatsApp que llega sin el id del original ni el texto nuevo, **cuando** llega, **entonces** se guarda como edición sin mensaje de origen, el agente no responde y ningún mensaje cambia.

---

### Historia 2 — «Gracias», «ok», 👍 y un sticker no reciben respuesta cuando no hay nada pendiente (Prioridad: P1)

El agente confirma una cita y pregunta «¿Te ayudo con algo más?». La clienta contesta «No, gracias 🙏». El agente no responde. Si en cambio el agente había preguntado «¿Te la reservo a las 10?» y ella contesta «ok» o reacciona con 👍, el agente reserva y lo confirma.

**Por qué esta prioridad**: es la otra mitad de «responde cualquier mensaje», y la que más se repite.

**Prueba independiente**: el conjunto de evaluación de cierres y de respuestas a preguntas, con su umbral (CE-001), y una pasada en staging con los dos casos.

**Escenarios de aceptación**:

1. **Dado** que el último mensaje del agente no preguntó ni dejó nada pendiente, **cuando** el cliente manda solo un cierre (agradecer, despedirse, «ok», «listo», un emoji de aprobación o un sticker), **entonces** el agente no responde y la conversación guarda el motivo.
2. **Dado** que el último mensaje del agente hizo una pregunta o una propuesta, **cuando** el cliente contesta «sí», «ok», 👍 o reacciona con 👍 a esa pregunta, **entonces** el agente responde y sigue.
3. **Dado** un cierre que también trae una petición («gracias, ¿y el sábado abren?»), **cuando** llega, **entonces** el agente responde.
4. **Dado** que la decisión de callar está apagada para la plataforma, **cuando** llega un cierre, **entonces** el agente responde como hoy.

---

### Historia 3 — Lo que el agente no puede leer recibe un solo aviso (Prioridad: P2)

Un cliente manda una foto de ver una vez. El agente contesta, con su tono y en el idioma del cliente, que no puede abrir ese tipo de mensaje y le pide que lo escriba. Si el cliente manda otra cosa ilegible justo después, el agente no repite el aviso.

**Por qué esta prioridad**: callar ante algo que el cliente cree haber enviado lo deja esperando. Repetir el aviso es ruido.

**Prueba independiente**: en staging, un mensaje de ver una vez y luego una encuesta. Un aviso, y nada más.

**Escenarios de aceptación**:

1. **Dado** un turno cuyo único contenido es ilegible, **cuando** el agente responde, **entonces** dice que no pudo abrirlo y pide que lo escriba, sin inventar lo que contenía.
2. **Dado** que el último mensaje del agente ya fue ese aviso y el cliente no escribió nada legible después, **cuando** llega otra cosa ilegible, **entonces** el agente no responde.
3. **Dado** un turno con texto legible y algo ilegible, **cuando** el agente responde, **entonces** responde a lo legible y menciona que no pudo abrir lo otro.

---

### Historia 4 — Si el cliente sigue escribiendo, el agente responde a todo junto (Prioridad: P1)

El cliente escribe «Hola, quiero una cita», el agente empieza a generar la respuesta, y antes de que se guarde llega «para mañana a las 5». El agente tira ese borrador y responde una sola vez a los dos mensajes. Si el cliente no para, como mucho se tiran dos borradores seguidos: el tercero sale aunque haya llegado otro mensaje.

**Por qué esta prioridad**: es «saber cuándo un mensaje es la continuación de otro», tal como lo pidió Luis.

**Prueba independiente**: en staging, una ráfaga de dos mensajes separados por el tiempo de generación. Una respuesta que cubre los dos, en 20 intentos seguidos.

**Escenarios de aceptación**:

1. **Dado** un turno en curso sin acciones con efecto, **cuando** llega un mensaje nuevo antes de que su respuesta se guarde, **entonces** el borrador se descarta y el turno siguiente toma los mensajes de los dos turnos.
2. **Dado** un turno que ya hizo una acción con efecto (reservar, cobrar, enviar un enlace o un archivo, escalar, consultar al dueño), **cuando** llega un mensaje nuevo, **entonces** su respuesta sale y el mensaje nuevo entra en el turno siguiente, como hoy.
3. **Dado** dos borradores ya descartados seguidos en la conversación, **cuando** llega otro mensaje durante el tercer turno, **entonces** la respuesta del tercero sale.
4. **Dado** un borrador descartado, **cuando** se mide el consumo, **entonces** cuenta como un turno cobrado y queda registrado como descartado.

---

### Historia 5 — Si una persona toma la conversación, el agente se calla al momento (Prioridad: P2)

El dueño ve la conversación en la bandeja y pulsa «Tomar el control» mientras el agente está generando. La respuesta del agente no sale.

**Por qué esta prioridad**: hoy la respuesta sale y pisa a la persona, justo cuando quería hablar ella.

**Prueba independiente**: en staging, tomar el control durante la generación. Ninguna respuesta del agente llega al cliente.

**Escenarios de aceptación**:

1. **Dado** un turno en curso, **cuando** una persona toma el control o se pausa el agente antes de que la respuesta se guarde, **entonces** la respuesta no se guarda para envío.
2. **Dado** una respuesta ya guardada y pendiente de envío, **cuando** una persona toma el control antes de que salga, **entonces** no se envía y queda marcada como no enviada por ese motivo.

---

### Historia 6 — Cada mensaje entra con su tipo y sus datos (Prioridad: P1, base de la 103)

Todo lo que llega por WhatsApp, Instagram o Messenger se guarda con lo que es (texto, imagen, sticker, audio, vídeo, documento, ubicación, contactos, reacción, respuesta a un botón, edición, borrado, publicación compartida, historia, no soportado) y con sus datos: coordenadas y nombre de una ubicación, nombres y teléfonos de un contacto, el mensaje al que responde, el enlace de lo compartido. El modelo sigue leyendo un texto. La bandeja y las decisiones de esta spec leen el tipo.

**Por qué esta prioridad**: sin esto no se puede decidir que un sticker es un sticker ni aplicar una edición, y la 103 no tiene qué mostrar.

**Prueba independiente**: un fixture de cada tipo de cada plataforma produce el tipo y los datos esperados, y ningún tipo cae a «no soportado» si la plataforma lo documenta.

**Escenarios de aceptación**:

1. **Dado** un mensaje de cualquier tipo documentado por la plataforma, **cuando** llega, **entonces** se guardan su tipo y sus datos estructurados.
2. **Dado** un tipo que la plataforma no documenta o marca como no soportado, **cuando** llega, **entonces** se guardan como no soportado, con el tipo y el subtipo de la plataforma y su contenido original acotado, para poder diagnosticarlo.

---

### Casos límite

- **Edición de un mensaje que no se guardó** (llegó antes de conectar el canal, o el webhook se perdió): se guarda como no soportada, sin turno.
- **Edición o borrado de un mensaje del negocio** (los que envía el agente o una persona): no aplica, porque la plataforma solo deja editar o borrar al autor. Si llega, se trata como no soportado.
- **Borrado de un mensaje que espera su turno**: sale del turno. Si era el único, no hay turno.
- **Borrado de un mensaje que está en un turno en curso**: se descarta el borrador, como un mensaje nuevo, con el mismo límite de dos.
- **Varias ediciones del mismo mensaje**: manda la última. Se conserva el texto anterior a la última edición.
- **Edición de un mensaje con más de 15 minutos** (más de lo que la plataforma permite): se aplica igual. La plataforma decide qué deja editar.
- **Un cierre en medio de un flujo** («ok» después de «¿Me confirmas tu nombre?»): responde, porque hay algo pendiente.
- **Cierre tras una escalada o con una persona al mando**: ni el agente ni la decisión de callar actúan. Manda la persona, como hoy.
- **El conjunto de evaluación no llega al umbral**: la decisión de callar no se enciende en producción. El resto de la spec sí.
- **Reacción a un mensaje que no es el último del agente**: no abre turno, como hoy.
- **Ráfaga de stickers**: un solo turno, como cualquier ráfaga, y la decisión mira la ráfaga entera.
- **El cliente sigue escribiendo y el turno ya reservó**: la respuesta sale. El mensaje nuevo entra en el turno siguiente, que ve la reserva hecha.
- **Ausencia diseñada (§V)**: la decisión de callar no tiene interruptor en la consola. Para el partner no existe como opción. Solo el motivo se ve en la conversación (lo muestra la 103).

## Requisitos *(obligatorio)*

Esta spec **enmienda la 047**:

- Requisito 1.2: un mensaje que llega durante un turno puede descartar el borrador.
- Requisito 1.4: el agente puede terminar un turno sin responder por la decisión de callar.
- Requisito 2.3: la lista de motivos sin turno se amplía.

### Requisito 1 — Lo que entra se guarda con su tipo y sus datos

**Historia de usuario:** Como negocio, quiero que cada mensaje se guarde como lo que es, para que el agente decida bien y la bandeja lo muestre bien.

#### Criterios de aceptación

1. WHEN llega un mensaje de WhatsApp, Instagram o Messenger THEN el sistema DEBE guardar su tipo, de una lista cerrada, y sus datos estructurados, además del texto que lee el modelo. La lista: texto, imagen, sticker, audio, vídeo, documento, ubicación, contactos, reacción, respuesta interactiva, edición, borrado, pedido, publicación compartida, historia y no soportado.
2. WHEN el mensaje es una ubicación THEN el sistema DEBE guardar latitud, longitud, nombre y dirección tal como llegan. WHEN son contactos THEN DEBE guardar el nombre y los teléfonos de cada uno.
3. WHEN el mensaje cita otro (una respuesta a un mensaje anterior) THEN el sistema DEBE guardar a qué mensaje responde.
4. IF el tipo no está en la lista o la plataforma lo marca como no soportado THEN el sistema DEBE guardarlo como `no soportado`, con el tipo y el subtipo de la plataforma y su contenido original acotado a 8 KB. NO DEBE escribir ese contenido en los registros.
5. El sistema DEBE tratar los datos estructurados como el contenido del mensaje: con la misma retención, el mismo vaciado al borrar o al anular el envío, y el mismo borrado al eliminar la cuenta del cliente final.
6. El sistema NO DEBE abrir, descargar ni seguir ningún enlace o coordenada que mande el cliente al guardarlos.

### Requisito 2 — Ediciones y borrados

**Historia de usuario:** Como cliente final, quiero poder corregir o borrar un mensaje sin que el agente me conteste por ello, y que si lo corrijo a tiempo me responda a lo corregido.

#### Criterios de aceptación

1. WHEN llega una edición THEN el sistema DEBE buscar el mensaje original solo entre los mensajes del cliente en esa misma conversación. IF no lo encuentra THEN DEBE guardar la edición como no soportada, sin turno, y NO DEBE cambiar ningún otro mensaje.
1a. WHEN llega una edición o un borrado sin el id del mensaje original (hoy, todas las ediciones de WhatsApp) THEN el sistema DEBE guardarlo como edición o borrado sin origen, NO DEBE abrir un turno y NO DEBE cambiar ningún mensaje.
2. WHEN la edición es de un mensaje que todavía no entró en ningún turno THEN el sistema DEBE sustituir su texto por el nuevo, guardar el anterior y la fecha de la edición, y dejar que el turno pendiente lea el texto nuevo.
3. WHEN la edición es de un mensaje que está en un turno en curso THEN el sistema DEBE aplicarla como en 2.2 y tratarla como un mensaje nuevo para el Requisito 5.
4. WHEN la edición es de un mensaje que ya tuvo respuesta THEN el sistema DEBE aplicarla como en 2.2, NO DEBE abrir un turno y DEBE dejar el motivo `edición`.
5. WHEN llega un borrado de un mensaje del cliente en esa conversación THEN el sistema DEBE vaciar su contenido, sus datos y su archivo guardado, marcarlo eliminado con su fecha, y NO DEBE abrir un turno.
6. WHEN el borrado es de un mensaje que todavía no entró en ningún turno THEN ese mensaje DEBE salir del turno pendiente. WHEN es de uno que está en un turno en curso THEN DEBE tratarse como un mensaje nuevo para el Requisito 5.
7. El sistema DEBE aplicar este requisito igual en WhatsApp, Instagram y Messenger cada vez que la plataforma mande el id del original. En WhatsApp también, si algún día manda el id y el texto. El vaciado de Instagram y Messenger que ya existe pasa a usar la misma marca de eliminado.
8. WHEN un borrado o una edición nombra un mensaje que no es del mismo cliente final en la misma conversación (otro cliente del negocio u otro negocio) THEN el sistema NO DEBE cambiar ese mensaje. El vaciado actual de Instagram y Messenger no lo comprueba, y pasa a hacerlo.

### Requisito 3 — Mensajes que no abren turno

**Historia de usuario:** Como negocio, quiero que el agente no gaste ni moleste con lo que no pide respuesta.

#### Criterios de aceptación

1. WHEN llega una reacción, una edición o un borrado THEN el sistema DEBE guardarlo y NO DEBE abrir un turno, con su motivo de la lista cerrada. Excepción: el criterio 3.2.
2. WHEN la decisión de callar está encendida (no apagada ni en observación) AND llega una reacción al último mensaje del agente THEN el sistema DEBE abrir un turno con ella y aplicar el Requisito 4: responde si ese mensaje preguntó o propuso algo, y calla si no. Con la decisión apagada o en observación, una reacción no abre turno, como hoy. Si la abriera, cada 👍 recibiría respuesta.
3. El sistema NO DEBE describir un sticker con una llamada de visión, vaya solo o con otros mensajes. El modelo lo lee como un sticker, igual que un emoji de aprobación, y un turno que solo tiene stickers sigue el Requisito 4.
4. El sistema NO DEBE meter en el historial que lee el modelo, como marcas sueltas, las reacciones que no abrieron turno, las ediciones, los borrados ni los no soportados. Las ediciones ya aplicadas se leen como el texto que quedó.

### Requisito 4 — Callar ante un cierre sin nada pendiente

**Historia de usuario:** Como cliente final, quiero que el agente no me conteste a «gracias», para que la conversación termine cuando termina.

#### Criterios de aceptación

1. WHEN un turno contiene solo cierres (agradecimientos, despedidas, confirmaciones de recibido, emojis de aprobación o stickers) AND el último mensaje del agente no hizo una pregunta, ni una propuesta, ni dejó un paso pendiente THEN el agente NO DEBE responder, y el sistema DEBE dejar el motivo `cierre`.
2. WHEN el turno contesta a una pregunta o a una propuesta del agente THEN el agente DEBE responder, aunque el texto sea solo «sí», «ok» o un emoji.
3. WHEN el turno contiene, además de un cierre, cualquier petición, pregunta, dato nuevo o archivo legible THEN el agente DEBE responder.
4. IF la decisión es dudosa, o la llamada que decide falla THEN el agente DEBE responder.
5. El sistema DEBE decidir callar en la misma llamada que ya clasifica el turno, sin una llamada de modelo más. La intención del turno se sigue clasificando igual: decidir callar no cambia a qué manejador va el turno ni qué herramientas tiene.
5a. El sistema NO DEBE callar si el turno trae un archivo legible distinto de un sticker, o un texto con una pregunta. Esto se comprueba sin modelo, antes de aplicar la decisión.
6. Auphere DEBE poder poner la decisión de callar, para toda la plataforma y sin desplegar, en uno de tres modos:
   - **apagada**: el agente responde como hoy;
   - **en observación**: se decide y se registra, pero el agente responde igual. Sirve para medirla con tráfico real;
   - **encendida**.
   El modo por defecto es apagada.
7. IF el conjunto de evaluación no supera su umbral (CE-001) con los modelos que clasifican en producción THEN la decisión de callar NO DEBE estar encendida en producción. Sí puede estar en observación.
8. WHEN el agente calla THEN NO DEBE enviarse la disculpa de respuesta vacía.

### Requisito 5 — El cliente sigue escribiendo

**Historia de usuario:** Como cliente final, quiero que el agente me conteste a todo lo que dije, no a la mitad.

#### Criterios de aceptación

1. WHEN llega a la conversación un mensaje nuevo, o una edición o un borrado de un mensaje del turno, mientras un turno está en curso y antes de que su respuesta se guarde para envío THEN el sistema DEBE descartar el borrador, y el turno siguiente DEBE tomar los mensajes del turno descartado más los nuevos.
2. IF el turno en curso ya ejecutó una acción con efecto (reservar, cancelar, cobrar, enviar un enlace o un archivo, escalar, consultar al dueño, traspasar, programar un recordatorio o cualquier otra herramienta que escribe fuera de la respuesta) THEN el sistema NO DEBE descartarlo: su respuesta sale y lo nuevo entra en el turno siguiente. El componente interactivo del propio turno no cuenta como efecto: es la respuesta y se guarda con ella.
3. IF en la conversación ya se descartaron dos borradores seguidos THEN el sistema NO DEBE descartar el tercero.
4. WHEN se descarta un borrador THEN el sistema DEBE cobrarlo como un turno y registrar el descarte con su motivo en el registro del turno. El turno siguiente DEBE ser un turno nuevo, con su propio cobro. Los mensajes del turno descartado no guardan ningún motivo sin respuesta, porque el turno siguiente sí les responde.
5. El sistema NO DEBE enviar al cliente nada de un borrador descartado.

### Requisito 6 — Una persona al mando frena la respuesta

**Historia de usuario:** Como dueño, quiero que al tomar una conversación el agente se calle en ese momento, no después de su respuesta.

#### Criterios de aceptación

1. IF una persona toma la conversación, o se pausa el agente, el canal o el cliente, mientras un turno está en curso THEN el sistema NO DEBE guardar su respuesta para envío, y DEBE dejar el motivo. Una escalada o un traspaso que hace el propio turno no cuenta: su respuesta sale. La comprobación solo lee el estado y no reanuda nada.
2. IF eso ocurre con la respuesta ya guardada y pendiente de envío THEN el sistema NO DEBE enviarla y DEBE marcarla como no enviada con ese motivo. Solo aplica a lo que escribió el agente: lo que escribe una persona, el sistema o una plantilla sale como hoy.

### Requisito 7 — El modelo lee cada mensaje una vez

**Historia de usuario:** Como negocio, quiero que el agente no lea dos veces lo mismo, para que no se confunda ni gaste de más.

#### Criterios de aceptación

1. El sistema DEBE dar al modelo cada mensaje del cliente una sola vez por turno: o en el historial o en el mensaje del turno, nunca en los dos.

### Requisito 8 — Lo ilegible recibe un solo aviso

**Historia de usuario:** Como cliente final, quiero saber que el agente no pudo abrir lo que mandé, sin que me lo repita.

#### Criterios de aceptación

1. WHEN un turno contiene solo contenido ilegible (no soportado, de ver una vez, o un archivo que no se pudo descargar ni leer) THEN el agente DEBE responder, con su tono y en el idioma del cliente, que no puede abrir ese tipo de mensaje y pedir que lo escriba. NO DEBE suponer lo que contenía.
2. IF el último mensaje del agente fue ese aviso y el cliente no mandó nada legible después THEN el agente NO DEBE repetirlo, y el sistema DEBE dejar el motivo `ilegible repetido`.
3. WHEN el turno mezcla contenido legible e ilegible THEN el agente DEBE responder a lo legible y decir que no pudo abrir lo otro.

### Requisito 9 — Los motivos se ven y se cuentan

**Historia de usuario:** Como Auphere, quiero ver por qué el agente no respondió, para vigilar que calla cuando toca y solo entonces.

#### Criterios de aceptación

1. El sistema DEBE guardar en cada mensaje del cliente que se quedó sin respuesta del agente el motivo, de una lista cerrada: `reacción`, `edición`, `borrado`, `cierre`, `ilegible repetido`, `persona al mando` y `en pausa`.
   - Los motivos que ya existían para los mensajes que nunca entran en un turno (`opted_out`, `not_admin`) siguen donde están y con lo que significan: la Bandeja oculta los de audiencia.
   - Los descartes se guardan en el registro del turno, con su motivo y su contador por conversación.
2. El sistema DEBE emitir un evento por cada decisión, con el negocio y el motivo, según el catálogo de eventos de la 096, y NO DEBE incluir el texto del cliente.

### Entidades clave

- **Mensaje** (existe): gana su **tipo**, sus **datos** estructurados, el **mensaje al que responde**, la **fecha de edición** con el **texto anterior**, y la **fecha de borrado**. Es del tenant de la conversación y la RLS lo alcanza por `tenant_id`, como hoy.
- **Motivo sin respuesta** (nuevo, junto al motivo de omisión que ya existe): el código de la lista cerrada que dice por qué un mensaje del cliente no tuvo respuesta del agente. Va aparte del motivo de omisión: ese hace que la Bandeja oculte el mensaje, y un `cierre` no debe ocultarse.
- **Registro del turno** (existe, se amplía): gana el estado `descartado`, con su motivo.
- **Contador de descartes** (nuevo, en la conversación): cuántos borradores seguidos se descartaron. Vuelve a cero cuando el agente guarda una respuesta o calla.
- **Interruptor de silencio** (nuevo, de plataforma): pone la decisión de callar en apagada, en observación o encendida, para todos los negocios. Lo cambia solo Auphere. No pertenece a ningún tenant.

## Criterios de éxito *(obligatorio)*

- **CE-001**: en el conjunto de evaluación, el agente calla en al menos el 90 % de los cierres sin nada pendiente, y no calla en **ninguno** de los casos que piden respuesta. Mínimo 40 cierres y 60 casos que piden respuesta, de varios sectores, en español y en inglés.
- **CE-002**: en staging, con un número real de WhatsApp y una cuenta real de Instagram, una edición y un borrado no generan ninguna respuesta.
  - En Instagram quedan aplicados en la conversación.
  - En WhatsApp quedan registrados. Si el borrado trae el id del original, también queda aplicado.
- **CE-003**: en staging, en 20 intentos de «dos mensajes, el segundo durante la generación», el cliente recibe una sola respuesta que contesta a los dos, salvo cuando ya hubo una acción con efecto.
- **CE-004**: en staging, en 10 intentos de tomar el control durante la generación, no sale ninguna respuesta del agente.
- **CE-005**: en las dos semanas siguientes a producción, el porcentaje de respuestas del agente a mensajes que solo eran un cierre baja al menos un 80 % frente a las dos semanas anteriores, medido sobre las conversaciones de los negocios en producción.
- **CE-006**: ningún sticker suelto ni ninguna edición vuelven a generar la respuesta «no puedo abrirlo» en producción.

## Fuera de alcance

- **Mostrar el tipo, los datos y los motivos en la bandeja**: es la 103.
- **Ventana de agrupación adaptativa o distinta por canal**: el descarte de borradores cubre el caso de la queja. Primero se mide con CE-003 y CE-005.
- **Interruptor de silencio por agente en la consola**: Luis eligió silencio para todos. Uno por agente añade pantalla y permisos sin un caso que lo pida.
- **Reaccionar con un emoji en vez de callar**: Luis eligió silencio.
- **Leer encuestas, mensajes de ver una vez o pedidos que la plataforma no entrega**: la plataforma no da su contenido.
- **Volver a responder cuando una edición cambia el sentido de un mensaje ya respondido**: descartado por Luis.
- **Ediciones y borrados que el negocio hace desde la app de WhatsApp Business** (ecos de coexistencia): son mensajes del negocio, no del cliente, y siguen su camino actual.
- **Pedir al cliente que repita un mensaje que editó en WhatsApp**: el agente no responde a la edición, que es lo que pidió Luis.

## Supuestos

- **Ediciones de WhatsApp, comprobado**: llegan como `unsupported` de tipo `edit`, sin el id del original ni el texto nuevo (ver la enmienda de arriba).
- **Borrados de WhatsApp, sin comprobar**: falta un ejemplo real. Lo primero del plan es capturar uno en staging.
- Instagram y Messenger entregan la edición como `message_edit`, con el id del mensaje y el texto nuevo.
- Las reacciones no tienen un texto que el modelo pueda leer como pregunta. «El último mensaje del agente hizo una pregunta o una propuesta» lo decide la llamada de clasificación con ese mensaje a la vista.

## Decisiones tomadas sin Luis

1. **Una reacción a la pregunta del agente cuenta como respuesta** (3.2). Si el agente pregunta «¿Te la reservo a las 10?» y el cliente reacciona con 👍, hoy no pasa nada. Es el mismo caso que «sí» a una pregunta, que Luis decidió que se responde.
2. **El aviso de lo ilegible lo dice el agente con su tono y en el idioma del cliente**, no un texto fijo. Los agentes atienden en varios idiomas y con su propia voz. Cuesta una respuesta del modelo, que es lo que cuesta hoy.
3. **Se guarda el texto anterior a la última edición.** Explica por qué el agente respondió lo que respondió. Es tan dato del cliente como el mensaje, y se borra con él.
4. **El interruptor de silencio es de plataforma, no por agente**, y lo maneja Auphere. Sirve para apagarlo al instante si en producción calla cuando no debe.
5. **El descarte se comprueba al guardar la respuesta, y lo de la persona al mando también al enviar.** El envío sale milisegundos después de guardar. Repetir ahí el descarte obligaría a deshacer una respuesta ya guardada, sin ganar casi nada. Que una persona tomó el control, en cambio, sí se mira justo antes de enviar.
6. **Una edición sin original en la conversación no abre turno.** Pasa si llega sin id o si el original es de antes de conectar el canal. Contestar «no puedo abrirlo» a una corrección es justo la queja.
7. **Modo de observación.** Antes de encender el silencio en producción, se puede dejar en observación: decide y registra, pero responde. Así se mide con tráfico real sin que nadie se quede sin respuesta.
8. **Ningún sticker pasa por visión**, tampoco acompañado. Luis decidió que un sticker vale lo que un 👍, así que describirlo no aporta y cuesta dinero.
9. **Una reacción a la pregunta del agente solo abre turno con el silencio encendido.** Si no, cada 👍 a un mensaje del agente recibiría respuesta, que es lo contrario de lo que se pide.
10. **Vetos sin modelo.** Un archivo legible o un texto con interrogación nunca se callan, decida lo que decida el modelo. La CE-001 exige cero silencios indebidos.
