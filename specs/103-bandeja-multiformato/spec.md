# Especificación: La bandeja muestra cada mensaje como lo que es

**Rama**: `102-cuando-responder` (la misma que la 102, de la que depende) · **Creada**: 2026-12-10 · **Estado**: Borrador, enmendado el 2026-12-10 tras la investigación (`research.md`). Las decisiones de Luis están en la Entrada. El resto se tomó con criterio y queda en «Decisiones tomadas sin Luis».

> **Enmienda del 2026-12-10.**
>
> 1. **Las notificaciones push del móvil también enseñan marcas.** Mandan el contenido en crudo:
>    - un 👍 sale como `[reaction:❤:on=wamid…]`, con el id del mensaje;
>    - una ubicación sale con sus coordenadas;
>    - un pedido sale con las instrucciones para el modelo.
>
>    Pasan al alcance (3.2).
> 2. **En WhatsApp, una edición no trae el mensaje editado** (ver la enmienda de la 102). La Bandeja dice «El cliente editó un mensaje» sin señalar cuál.
> 3. **La imagen de la publicación comentada de Instagram ya se carga desde el CDN de Meta.** Es una publicación del propio negocio, no algo que elige el cliente final. Queda fuera de 6.3 (decisión 6).

**Entrada**: Luis, 2026-12-10: «La bandeja de Auphere donde llegan los mensajes de WhatsApp, Instagram y Messenger debe soportar todos los formatos de mensajes que se envían por esas plataformas, sean emojis, stickers, imágenes, documentos, videos, etc.». En su captura, una edición de WhatsApp se ve como `[unsupported:edit]`.

Decisiones de Luis del mismo día:

1. La bandeja **muestra** todos los formatos. Enviar más formatos desde la bandeja (hoy JPG, PNG y PDF) queda fuera.
2. Un mensaje que el cliente borra en WhatsApp se vacía y queda «El cliente eliminó este mensaje», como ya pasa en Instagram y Messenger.
3. La app móvil sale en una versión nueva por tiendas, con reproductor de vídeo dentro de la app.
4. Todo va junto a producción con la 102 y el arreglo de la ubicación, cuando esté probado en staging.

## Encabezado Auphere *(obligatorio)*

| Campo | Valor |
|---|---|
| **Superficie de confianza** | `0`: la API de la consola, la consola lite, la app Auphere Customers y el panel de operador, que ya existen. No se abre ninguna superficie. |
| **Garantías de aislamiento tocadas** | **1 (RLS)** y **8 (cliente final dentro del tenant)**, rozadas por la lectura. Lo nuevo que se enseña sale de los mensajes de la misma conversación: el mensaje citado, la reacción y su mensaje, el texto anterior a una edición. Se prueba que el mensaje citado o reaccionado nunca se resuelve contra otra conversación del mismo negocio ni de otro. Las rutas de la bandeja que cambian ya las barre `tests/isolation/test_console_scope.py`. El archivo de un mensaje se sigue sirviendo por la ruta que ya existe, con su comprobación de bandeja. |
| **Nota de KB que la justifica** | `[[research/2026-12-10-responder-cuando-toca]]` en `/Users/lmatos/Work/Auphere/nexus/` |
| **Qué se mide** | **Nada nuevo de modelo.** Se guarda una copia más de algunos archivos: la foto o el vídeo de una mención o una respuesta a historia, que la plataforma borra a las 24 h. Ocupa almacenamiento como cualquier otro adjunto. |

## Por qué

- **La bandeja pinta lo que lee el modelo.** El texto guardado lleva marcas como `[media:image]`, `[location:lat=…]`, `[interactive:button:…]`, `[template:…]` o `[unsupported:edit]`, y la consola y el móvil las enseñan tal cual. Una foto sale con la imagen y, debajo, `[media:image]`.
- **Vídeo y documento** salen como un enlace, sin reproductor ni nombre útil.
- **En el móvil:** solo la imagen se ve dentro de la app. Un sticker sale en blanco, con la etiqueta «undefined» para el lector de pantalla. Cualquier documento se abre como PDF.
- **Ubicación, contactos, pedidos, botones elegidos, publicaciones compartidas, reels y menciones de historia** salen como marca cruda o se pierden. Si el mensaje trae texto, el adjunto se descarta sin decir nada.
- **La respuesta a un mensaje no dice a cuál responde.** Una reacción sale como un emoji suelto, separado del mensaje al que reacciona.
- **Lo que envía el agente** tampoco se ve bien. Los botones y las listas no aparecen. Una plantilla sale como `[template:nombre] k='v'`.
- La 102 guarda el tipo y los datos de cada mensaje que entra. Esta spec los enseña.

## Escenarios de usuario y pruebas *(obligatorio)*

### Historia 1 — Cada mensaje del cliente se ve como lo que es (Prioridad: P1)

La dueña abre una conversación en la consola o en el móvil.

- Las fotos y los stickers se ven, y los animados se mueven.
- Las notas de voz y los audios se reproducen.
- Los vídeos se reproducen dentro de la bandeja.
- Un documento enseña su nombre, su tipo y su tamaño, y se abre o se descarga.
- Una ubicación es una tarjeta con el nombre, la dirección y «Abrir en el mapa».
- Un contacto es una tarjeta con su nombre y sus teléfonos.
- Un mensaje que responde a otro enseña un trozo del citado.
- Una reacción aparece sobre el mensaje al que reacciona.
- Una edición dice «editado». Un borrado dice «El cliente eliminó este mensaje».
- Un botón elegido dice qué eligió. Un pedido de WhatsApp enseña los productos y las cantidades.
- Una publicación, un reel o una historia compartidos son una tarjeta con su enlace.
- Lo que la plataforma no deja ver (una encuesta, una foto de ver una vez) lo dice con palabras.

Nunca hay corchetes.

**Por qué esta prioridad**: es lo que pidió Luis, y lo que el partner ve todos los días.

**Prueba independiente**: en staging, mandar desde un WhatsApp y un Instagram reales un mensaje de cada tipo y abrir la conversación en la consola y en el móvil.

**Escenarios de aceptación**:

1. **Dado** un mensaje de cada tipo de la lista de la 102, **cuando** la bandeja lo pinta, **entonces** lo enseña con su forma propia y sin ninguna marca entre corchetes.
2. **Dado** un mensaje con texto y adjunto, **cuando** se pinta, **entonces** se ven los dos.
3. **Dado** un mensaje que cita otro de la conversación, **cuando** se pinta, **entonces** enseña un trozo del citado. Si el citado no está guardado, dice «Mensaje anterior».
4. **Dado** una reacción, **cuando** se pinta la conversación, **entonces** el emoji aparece sobre el mensaje al que reacciona. Si se quitó la reacción, desaparece.

---

### Historia 2 — Lo que envía el agente también se ve como lo que es (Prioridad: P1)

En la conversación, una imagen o un vídeo que manda el agente se ven sin pies inventados. Una respuesta con botones o con lista enseña el texto y las opciones. Una plantilla enseña su nombre y los valores que llevó, en lenguaje llano. Una reacción del agente aparece sobre el mensaje del cliente.

**Por qué esta prioridad**: la dueña tiene que ver lo que recibió su cliente.

**Prueba independiente**: un agente de staging manda una imagen sin pie, una lista, una plantilla y una reacción. La bandeja enseña exactamente eso.

**Escenarios de aceptación**:

1. **Dado** un mensaje del agente con botones o con lista, **cuando** se pinta, **entonces** se ven el texto y las opciones.
2. **Dado** una plantilla enviada, **cuando** se pinta, **entonces** dice qué plantilla es y con qué valores, sin la marca.
3. **Dado** un archivo enviado sin pie, **cuando** se pinta, **entonces** se ve el archivo sin ningún texto debajo.

---

### Historia 3 — La lista de conversaciones se lee (Prioridad: P1)

En la lista de conversaciones, la última línea de cada una dice algo legible:

- «Foto», «Nota de voz · 0:12», «Ubicación», «Sticker», «Documento · menu.pdf»;
- «El cliente eliminó este mensaje»;
- o el texto, si lo hay.

**Por qué esta prioridad**: es lo primero que ve el partner, y hoy enseña `[media:image]`.

**Prueba independiente**: una conversación cuyo último mensaje es de cada tipo enseña su resumen en la consola y en el móvil.

**Escenarios de aceptación**:

1. **Dado** que el último mensaje es de cualquier tipo, **cuando** se pinta la lista, **entonces** su resumen es legible, con el icono del tipo y sin marcas.

---

### Historia 4 — Por qué el agente no respondió (Prioridad: P2)

Cuando el agente no respondió a algo (un cierre, una edición, una persona al mando), la conversación lo dice con una línea discreta, por ejemplo «El agente no respondió: el cliente cerró la conversación».

**Por qué esta prioridad**: la pantalla no miente. Sin esa línea, un silencio correcto parece un fallo.

**Prueba independiente**: una conversación con cada motivo de la 102 enseña su línea en la consola y en el móvil.

**Escenarios de aceptación**:

1. **Dado** un motivo sin respuesta de la 102, **cuando** se pinta la conversación, **entonces** aparece su línea en lenguaje llano, en el sitio del mensaje que la causó.

---

### Historia 5 — Las conversaciones de antes también se leen (Prioridad: P2)

Las conversaciones guardadas antes de este cambio se ven sin corchetes, aunque no tengan tipo guardado.

**Prueba independiente**: una conversación de antes, con cada marca que existía, se pinta legible.

**Escenarios de aceptación**:

1. **Dado** un mensaje antiguo con una marca, **cuando** se pinta, **entonces** se lee su equivalente en palabras.

---

### Historia 6 — La app móvil reproduce vídeo y llega por tiendas (Prioridad: P2)

La versión nueva de Auphere Customers reproduce el vídeo dentro de la app, enseña cada tipo como la consola y nombra cada tipo al lector de pantalla. Quien siga con la versión anterior sigue viendo sus conversaciones: con menos detalle, pero sin corchetes y sin fallos.

**Prueba independiente**: la versión nueva en un iPhone y en un Android contra staging. La anterior, contra la misma API.

**Escenarios de aceptación**:

1. **Dado** un vídeo en la conversación, **cuando** se toca, **entonces** se reproduce dentro de la app.
2. **Dado** la versión anterior de la app, **cuando** abre una conversación con tipos nuevos, **entonces** enseña su texto legible y no falla.

---

### Historia 7 — El panel de operador lee lo mismo (Prioridad: P3)

En el panel, el equipo de Auphere ve cada mensaje con su tipo y su texto legible, en vez de la marca.

**Prueba independiente**: la conversación de la Historia 1, abierta en el panel.

**Escenarios de aceptación**:

1. **Dado** un mensaje de cualquier tipo, **cuando** se abre en el panel, **entonces** se ven su tipo y su texto legible, y los datos que ya enseñaba (archivo, tamaño, transcripción).

---

### Casos límite

- **El archivo no se pudo descargar**: el mensaje dice «No se pudo descargar el archivo», con su tipo, en vez de un hueco o un enlace roto.
- **El archivo es más grande de lo que se guarda**: igual que el anterior, con el motivo.
- **Un formato que el navegador o el móvil no reproducen** (un vídeo 3GPP, un audio AMR): se ofrece descargar, con su nombre.
- **Coordenadas fuera de rango o ausentes** en una ubicación: la tarjeta enseña nombre y dirección, sin «Abrir en el mapa».
- **Un enlace compartido que no es `http(s)`**: se enseña como texto, sin enlace.
- **Texto muy largo, emojis compuestos y escritura de derecha a izquierda**: se pintan enteros, con saltos, y sin romper la burbuja.
- **Un contacto sin teléfono**: solo el nombre.
- **Un pedido con muchos productos**: los tres primeros y «y N más».
- **Mensaje citado borrado**: «Mensaje eliminado».
- **Mensaje citado que es del agente**: se cita igual, porque es de la misma conversación.
- **Cargando**: cada archivo enseña un esqueleto de su tamaño final hasta que llega.
- **Error al cargar un archivo**: el mensaje lo dice y ofrece reintentar.
- **Ausencia diseñada (§V)**: no hay botón para enviar los formatos nuevos. La bandeja ofrece lo que ya ofrecía.

## Requisitos *(obligatorio)*

### Requisito 1 — Cada tipo se pinta con su forma

**Historia de usuario:** Como partner o dueño, quiero ver cada mensaje como lo que es, para entender la conversación sin descifrar nada.

#### Criterios de aceptación

1. El sistema DEBE pintar en la consola y en el móvil cada tipo de mensaje de la lista de la 102 con su forma propia:
   - imagen y sticker visibles, y animados si lo son;
   - audio y nota de voz con reproductor y duración;
   - vídeo con reproductor dentro de la bandeja;
   - documento con nombre, tipo, tamaño y abrir o descargar;
   - ubicación con nombre, dirección y «Abrir en el mapa»;
   - contactos con nombre y teléfonos;
   - respuesta interactiva con la opción elegida;
   - pedido con productos, cantidades y total si lo trae;
   - publicación compartida e historia con su enlace, y su imagen si se guardó;
   - edición con «editado»;
   - borrado con «El cliente eliminó este mensaje»;
   - no soportado con el nombre de lo que es, en palabras.
2. El sistema NO DEBE enseñar en ninguna bandeja (consola, móvil o panel) una marca interna entre corchetes, ni en la conversación ni en la lista.
3. WHEN un mensaje trae texto y adjunto THEN el sistema DEBE enseñar los dos, y NO DEBE descartar el adjunto.
4. WHEN un mensaje cita otro THEN el sistema DEBE enseñar un trozo del citado, resuelto solo dentro de la misma conversación. IF no está guardado THEN DEBE decir «Mensaje anterior».
5. WHEN hay una reacción a un mensaje THEN el sistema DEBE enseñarla sobre ese mensaje, y la última de cada autor manda. IF se quitó THEN NO DEBE enseñarla.

### Requisito 2 — Lo que envía el agente

**Historia de usuario:** Como dueño, quiero ver exactamente lo que recibió mi cliente.

#### Criterios de aceptación

1. WHEN el agente envía botones o una lista THEN la bandeja DEBE enseñar el texto y las opciones.
2. WHEN se envía una plantilla THEN la bandeja DEBE enseñar su nombre y sus valores en lenguaje llano.
3. WHEN el agente envía un archivo sin pie THEN la bandeja DEBE enseñar el archivo sin texto debajo.
4. WHEN el agente reacciona THEN la bandeja DEBE enseñar la reacción sobre el mensaje del cliente.

### Requisito 3 — La lista de conversaciones

**Historia de usuario:** Como dueño, quiero entender de un vistazo cuál fue el último mensaje.

#### Criterios de aceptación

1. El resumen del último mensaje de cada conversación DEBE ser legible para cada tipo: el texto si lo hay, o el nombre del tipo con su dato breve (duración, nombre de archivo), con su icono, y sin marcas.
2. El aviso push de un mensaje nuevo DEBE usar ese mismo resumen. NO DEBE llevar marcas, ids de mensajes de la plataforma, coordenadas ni las instrucciones internas de un pedido. Una reacción, una edición o un borrado no generan aviso push.

### Requisito 4 — Los motivos sin respuesta

**Historia de usuario:** Como dueño, quiero saber por qué el agente no respondió, para no tomar un silencio correcto por un fallo.

#### Criterios de aceptación

1. WHEN un mensaje tiene un motivo sin respuesta de la 102 THEN la conversación DEBE enseñarlo junto a ese mensaje, en una línea discreta y en lenguaje llano.

### Requisito 5 — Lo de antes y las versiones viejas

**Historia de usuario:** Como dueño, quiero leer también las conversaciones de antes y seguir usando la app mientras no la actualice.

#### Criterios de aceptación

1. WHEN un mensaje guardado no tiene tipo THEN el sistema DEBE sacar su tipo y un texto legible de su marca, al leerlo y sin migrar datos.
2. La API de la bandeja DEBE seguir dando un texto legible de cada mensaje, y DEBE añadir el tipo y los datos sin quitar ni cambiar lo que ya daba. Así las versiones de la app que ya están instaladas siguen funcionando.

### Requisito 6 — Archivos y estados

**Historia de usuario:** Como dueño, quiero saber qué pasa con un archivo que no se ve.

#### Criterios de aceptación

1. Cada archivo DEBE tener los cinco estados: cargando (con un esqueleto de su tamaño final), vacío (sin archivo guardado: «No se pudo descargar el archivo»), error (no carga, con reintentar), parcial (el archivo está pero el formato no se reproduce: se ofrece descargar) e ideal.
2. WHEN llega una mención o una respuesta a una historia con imagen o vídeo THEN el sistema DEBE guardar una copia, como cualquier adjunto, porque la plataforma la borra a las 24 h.
3. El sistema NO DEBE cargar en la bandeja ninguna imagen ni recurso que mande o elija el cliente final desde una dirección de fuera de Auphere. Las imágenes salen de la ruta de archivos de la bandeja. Los enlaces compartidos se enseñan como enlace, sin vista previa. La imagen de la publicación del negocio que el cliente comenta sigue como hoy (decisión 6).
4. Los enlaces que se pintan DEBEN ser `http` o `https`, abrirse en otra pestaña sin dar acceso a la bandeja, y el de «Abrir en el mapa» DEBE construirse con las coordenadas validadas, nunca con texto del cliente.

### Requisito 7 — Accesible y en cualquier tamaño

**Historia de usuario:** Como dueño que usa lector de pantalla o un móvil pequeño, quiero entender y manejar cada mensaje igual que cualquiera.

#### Criterios de aceptación

1. Cada tipo DEBE tener un nombre para el lector de pantalla, en el idioma de la interfaz: el móvil no puede decir «undefined».
2. Los reproductores y botones DEBEN manejarse con teclado, tener un foco visible y un área táctil de al menos 24×24 px, según WCAG 2.2 AA.
3. La bandeja DEBE pintarse bien desde 360 px de ancho hasta escritorio, con zoom al 200 %, con textos un 30 % más largos y con `prefers-reduced-motion`, que detiene los stickers animados.

### Requisito 8 — La app móvil por tiendas

**Historia de usuario:** Como dueño con la app, quiero ver los vídeos sin salir de ella.

#### Criterios de aceptación

1. La versión nueva de la app DEBE reproducir el vídeo dentro de la app y salir por las tiendas de Apple y de Google.
2. La versión nueva NO DEBE salir a las tiendas antes de que la API de producción tenga esta spec.

### Requisito 9 — El panel de operador

**Historia de usuario:** Como equipo de Auphere, quiero leer las conversaciones sin marcas.

#### Criterios de aceptación

1. El panel DEBE enseñar el tipo y el texto legible de cada mensaje, junto a los datos que ya enseña.

### Entidades clave

- **Mensaje** (existe, ampliado por la 102): esta spec solo lo lee. Su tipo, sus datos, la cita, la edición y el borrado llegan con la 102.
- **Vista de un mensaje en la bandeja** (existe, se amplía): lo que la API da a la consola, al móvil y al panel. Gana el tipo, los datos que se pueden enseñar, la cita resuelta, las reacciones agrupadas y el motivo sin respuesta. Conserva el texto legible. Es de la conversación y la alcanza la RLS como hoy.

## Criterios de éxito *(obligatorio)*

- **CE-001**: una prueba automática pinta una conversación con un mensaje de cada tipo, en la consola, en el móvil y en el panel. Ninguno enseña corchetes y cada uno tiene su forma.
- **CE-002**: en staging, con un WhatsApp y un Instagram reales, un mensaje de cada tipo enviable desde la app del cliente se ve bien en la consola y en la app nueva.
- **CE-003**: la auditoría de accesibilidad de la conversación no da ningún fallo de nivel AA.
- **CE-004**: la versión anterior de la app abre una conversación con todos los tipos sin fallar.
- **CE-005**: la versión nueva de la app está aprobada en las dos tiendas.

## Fuera de alcance

- **Enviar vídeo, audio, documentos de otro tipo o ubicación desde la bandeja**: descartado por Luis. Solo ver.
- **Vista previa de enlaces externos** (la imagen de una web o de una publicación pública): cargaría recursos de fuera en la consola. Va el enlace.
- **Mapa dentro de la tarjeta de ubicación**: necesitaría un proveedor de mapas nuevo, con su licencia y su coste. Va «Abrir en el mapa».
- **Votar o leer encuestas, ver fotos de ver una vez**: la plataforma no da su contenido.
- **Rediseñar la bandeja**: se pinta cada tipo dentro de la burbuja que ya existe, con el sistema de diseño de la consola y el del móvil.

## Supuestos

- Los adjuntos de Instagram y Messenger (incluidas las menciones de historia) llegan con un enlace de la plataforma que se puede descargar mientras dura, como los que ya se descargan.
- La consola y el móvil ya tienen la ruta autenticada que sirve los archivos de la bandeja. Se reutiliza.
- `expo-video` es MIT. Se confirma en el plan, con la cita de su licencia.

## Decisiones tomadas sin Luis

1. **«Abrir en el mapa» lleva a Google Maps con las coordenadas** y no inserta un mapa. Un mapa dentro de la tarjeta pide un proveedor nuevo con licencia y coste.
2. **Ningún recurso externo en la bandeja**: los enlaces compartidos van sin vista previa. Una vista previa cargaría en la consola contenido de fuera, que el cliente final elige.
3. **El panel de operador entra con lo mínimo** (tipo y texto legible). No gana reproductores, porque es una herramienta de diagnóstico.
4. **Las conversaciones de antes se leen traduciendo las marcas al leer**, sin migrar datos. Una migración de todos los mensajes guardados solo cambiaría cómo se enseñan, y se arriesga a dañar lo que se guardó.
5. **La copia de la foto o el vídeo de una historia se guarda**, porque a las 24 h la plataforma la borra y el mensaje quedaría vacío.
6. **La imagen de la publicación comentada sigue saliendo del CDN de Meta.** Es contenido del propio negocio, y la consola ya la deja entrar por su CSP. Copiarla a Auphere sería otra tarea, sin un caso que la pida.
7. **El audio del móvil usa el mismo reproductor que el vídeo** (`expo-video`), así que la versión 1.4.0 solo añade un módulo nativo. Si el reproductor no sirve para notas de voz en iOS o en Android, se pregunta a Luis antes de añadir `expo-audio`, con la misma licencia y en la misma versión.
8. **Un mensaje borrado dice «El cliente eliminó este mensaje»**, como decidió Luis. Hoy dice «El contacto…».
