# Especificación: tickets de partners, de la consola al panel

**Rama**: `087-tickets-de-partners` (desde `develop` `d48de0cf`) · **Creada**: 2026-12-01 · **Estado**: Borrador

**Entrada**: Luis, 2026-12-01: «Necesito crear o integrar un sistema de tickets dentro de auphere admin donde podamos trackear las issues o ideas que tengan los partners y que estos lo levanten desde la consola de partner. […] un partner vio un bug, le da click a un icono y le aparece un modal y este le permite definirle un título, una descripción, pegar screenshot (editar la screenshot para mejor contexto) y cada partner puede hacerle seguimiento a sus tickets […]. Nosotros desde el admin panel vamos a tener un módulo donde nos van a llegar los tickets, vamos a poder agregar comentarios (se verá reflejado en el ticket que tiene el partner ya que al final será el mismo ticket), actualizar el estado del ticket, crear nuevos tickets nosotros mismos para nuestro control interno de cosas pendientes por hacer.» Tras revisar la propuesta, Luis aprobó las ocho decisiones el mismo día, con D6 (ningún correo) y D8 (todo en una entrega) cambiadas.

## Encabezado Auphere *(obligatorio)*

| Campo | Valor |
|---|---|
| **Superficie de confianza** | `0`: la API de la consola, la consola de partners, el panel de Auphere y el worker, que ya existen. La captura de pantalla la hace la propia página de la consola en el navegador del partner, con su sesión; no hay agente con navegador ni nada que salga de la consola. |
| **Garantías de aislamiento tocadas** | **1 (RLS):** un ticket es de un partner, y un partner solo alcanza los suyos que además estén marcados como visibles para él. Los tickets internos (sin partner o marcados como ocultos), las notas internas y lo que cuelga de un ticket oculto no llegan nunca a la consola, por ninguna vía: lista y detalle de Soporte, campana, Auditoría, Companion ni adjuntos. Se prueba con un barrido en `tests/isolation/`, no con una lista de endpoints. **6 (log + trace tagging):** las líneas de log de un ticket llevan su partner. |
| **Nota de KB que la justifica** | `[[research/2026-12-01-tickets-de-partners]]` en `/Users/lmatos/Work/Auphere/nexus/`, con la propuesta en artifact (https://claude.ai/artifact/YRW4EMHrFuUMZsDus8PY75) |
| **Qué se mide** | Nada nuevo: abrir, responder y capturar no llaman al modelo ni a herramientas de pago. El Companion ya mide sus propias llamadas; esta spec solo cambia dónde aterriza su ticket. Las capturas ocupan almacenamiento propio de Auphere, con borrado a los 90 días de cerrar (D7). |

## Por qué

La fase F4 del plan del panel (fusionada el 2026-08-26) dejó la base: una tabla de tickets por partner con RLS forzada, una bandeja «Tickets» en el panel y el número dictable `AU-n`. Pero hoy:

- **El partner no tiene dónde abrir un ticket.** Solo se abre desde el Companion, y el Companion viene apagado por defecto. Un partner sin Companion no puede contar un fallo desde la consola.
- **El partner no ve sus tickets.** No hay ninguna lectura de tickets en la consola. Le llega un correo de acuse, y el aviso de la campana sale como «Aviso: support.ticket_opened» porque ese tipo de aviso no tiene texto.
- **No hay conversación.** El historial solo guarda aperturas y cambios de estado. El equipo no puede responder dentro del ticket ni preguntar nada.
- **No hay evidencia.** Sin captura, la mitad del ida y vuelta es «¿me mandas una captura?».
- **No hay tickets internos.** Todo ticket exige un partner, así que el equipo apunta lo pendiente en otro sitio.

Se construye encima de lo que hay (D1): ningún helpdesk evita maquetar la vista del partner dentro de la consola, y las capturas llevan teléfonos y mensajes de los clientes de nuestros partners, que así no salen de nuestra infraestructura.

## Clarificaciones

### Sesión 2026-12-01 (propuesta)

Las ocho decisiones de la propuesta, aprobadas por Luis:

- D1: construir sobre los tickets de F4. → **Aceptada.**
- D2: modal para abrir, vista «Soporte» para seguir; cada ticket tiene su propia dirección, que es a donde lleva el aviso. → **Aceptada.**
- D3: los tickets de un partner los ve todo su equipo; las personas de un cliente (consola de customers, app) no. → **Aceptada.**
- D4: las ideas van en el mismo sistema, con su tipo y sus estados, sin tablero de votos. → **Aceptada.**
- D5: Auphere responde con nombre de pila + «de Auphere». → **Aceptada.**
- D6: → **Cambiada: ningún correo, en ninguna dirección.** Al partner le avisan la campana y un punto en el icono de Soporte. Se quitan el acuse que hoy recibe al abrir un ticket y el correo interno que hoy recibe Auphere. El equipo se entera por el contador de la bandeja del panel.
- D7: las capturas se borran 90 días después de cerrar el ticket; el texto se queda. → **Aceptada.**
- D8: → **Cambiada: todo en esta entrega**, incluida «Capturar esta pantalla» sin plan B (basta con que se lea) y el editor. Lo que estaba marcado como fase 2 o «más tarde» queda fuera.

### Sesión 2026-12-01 (al abrir la spec)

- P: ¿Qué horario y plazos de primera respuesta promete Auphere? → R: **Lunes a viernes, 9:00–18:00 hora de Madrid, sin festivos.** Un fallo que bloquea: 4 horas laborables. El resto de fallos y las preguntas: antes del final del siguiente día laborable. Ideas y tareas: sin reloj.
- P: ¿Qué rol del panel (spec 079) puede escribir en un ticket? → R: **El permiso `operate`: admin y qa_operator.** Responder, cambiar estado, anotar, asignar, fijar prioridad y crear tickets. El rol viewer ve la bandeja y los tickets, nada más. «Ver como» sigue siendo del permiso `impersonate`.

Decidido sin preguntar, con su razón (Luis pidió avanzar y revisar al final):

- **Los tickets abiertos antes de esta spec** conservan su `AU-n` y su historial. `open` pasa a Nuevo, `pending` a En curso y `closed` a Cerrado. `pending` no va a «Esperando al partner» para que ningún ticket viejo dispare recordatorios ni cierres automáticos al desplegar. Las dos categorías de F4 se traducen: `help` a Pregunta y `capability` a Idea. Una idea de F4 en `pending` pasa a En valoración, y una ya cerrada queda **Cerrada**, sin decir si salió o se descartó: F4 no lo sabía, y la pantalla no miente (§V). Ese estado solo existe para esas filas; el equipo no puede ponerlo. Son visibles para su partner, porque los abrió él.
- **Quien responde sin nombre de pila** en su cuenta del panel aparece como «Equipo de Auphere».
- **Las notas internas no llevan adjuntos** en esta entrega: son texto. Así ningún adjunto puede ser a la vez de una nota y estar al alcance del partner.
- **Etiquetas** (texto libre, solo del equipo): entran, porque la maqueta aprobada las filtra en la bandeja.
- **Fecha límite** opcional en un ticket: entra, porque la maqueta aprobada la muestra en las tareas internas.
- **Menciones con @**: se escriben como texto, sin avisar a nadie. Avisar exigiría un canal que D6 descarta.
- **Una idea «Disponible»** puede llevar un enlace a la novedad publicada.
- **Responder a un ticket cerrado** abre uno nuevo enlazado al anterior, y los dos lo dicen.
- **Un ticket interno sobre un partner** se puede mostrar al partner más tarde; uno visible no se puede volver a ocultar, porque el partner ya lo ha visto.
- **Un mensaje enviado no se edita ni se borra.** Un ticket no se retira: se cierra.
- **La suplantación (F5) no da acceso a Soporte.** Es una capa del panel, no una sesión de consola: «Ver como» enlaza a la que ya existe y no cambia nada de ella.
- **Un ticket solo se asigna a quien puede trabajarlo** (añadido el 2026-12-01 en el recorrido, sin Luis): un operador habilitado con `operate`. Un viewer no aparece en «Asignado» y la API rechaza asignárselo; asignarle algo que no puede responder ni cambiar dejaría el ticket parado a su nombre.

## Escenarios de usuario y pruebas *(obligatorio)*

### Historia 1 — El partner cuenta un fallo desde cualquier vista (Prioridad: P1) 🎯 MVP

Marta, de Nodo Digital, ve que el agente de Spa Lumen no lee las fotos de WhatsApp. Sin salir de la vista en la que está, pulsa el icono de Soporte de la barra superior. Se abre «Nuevo ticket»: elige «Algo falla», escribe un título y lo que ha pasado, elige el cliente afectado, dice que puede seguir trabajando, pega con ⌘V la captura que hizo con su sistema y la envía. Ve «Ticket AU-134 enviado» y un botón para verlo.

**Por qué esta prioridad**: es la mitad de la petición que hoy no existe en absoluto para un partner sin Companion.

**Prueba independiente**: con una sesión de consola de un partner, abrir el modal desde Clientes, rellenarlo con una imagen pegada y enviarlo. El ticket existe con su `AU-n`, su tipo, su impacto, su cliente, su contexto y su imagen; ningún correo sale.

**Escenarios de aceptación**:

1. **Dado** un partner en cualquier vista de la consola, **cuando** pulsa el icono de Soporte, **entonces** se abre «Nuevo ticket» sobre esa vista, con el foco en el primer campo.
2. **Dado** el modal abierto, **cuando** pega una imagen con ⌘V, **entonces** aparece como miniatura con «Editar».
3. **Dado** un título vacío, **cuando** pulsa «Enviar ticket», **entonces** el título se marca, dice «Escribe un título corto» y recibe el foco; no se envía nada.
4. **Dado** un envío que falla, **cuando** vuelve la respuesta de error, **entonces** el modal sigue abierto con todo lo escrito y ofrece reintentar.
5. **Dado** un borrador a medias, **cuando** cierra el modal con Esc y lo vuelve a abrir, **entonces** el borrador sigue ahí.

---

### Historia 2 — El equipo lo recibe, responde y lo lleva (Prioridad: P1)

En el panel, el número de «Tickets» del menú lateral pasa a 1. Laura abre la bandeja, ve AU-134 arriba por su reloj de SLA, se lo asigna, sube la prioridad, escribe una nota interna para Diego y responde a Marta preguntándole por Android. Pasa el ticket a «Esperando al partner».

**Por qué esta prioridad**: es la otra mitad de la petición; sin ella el ticket de la historia 1 no llega a nadie, porque D6 quita el correo interno.

**Prueba independiente**: con un ticket abierto por un partner, un operador con `operate` lo ve en «Sin asignar», se lo asigna, deja una nota y una respuesta pública y cambia el estado. La nota no aparece en ninguna respuesta de la consola; la respuesta sí, firmada como «Laura de Auphere».

**Escenarios de aceptación**:

1. **Dado** un ticket nuevo sin asignar, **cuando** se carga el panel, **entonces** el contador de «Tickets» lo cuenta y la bandeja lo muestra en «Sin asignar».
2. **Dado** el detalle de un ticket, **cuando** el operador guarda una nota interna, **entonces** se ve con su fondo propio y «Nota interna · solo equipo», y el partner no la ve.
3. **Dado** el detalle de un ticket, **cuando** el operador envía una respuesta al partner, **entonces** el partner la ve en su ticket firmada con el nombre de pila del operador + «de Auphere», y le llega un aviso a la campana.
4. **Dado** un operador con el rol viewer, **cuando** abre un ticket, **entonces** lo lee entero pero no ve cómo responder, anotar ni cambiar nada, y la API le niega esas escrituras.

---

### Historia 3 — El partner sigue su ticket y contesta (Prioridad: P1)

Marta ve un punto en el icono de Soporte y un aviso en la campana: «Laura de Auphere ha respondido en AU-134». Pulsa el aviso y llega al ticket. Lee la pregunta, contesta pegando otra captura y el ticket vuelve a «En curso». Desde el menú del perfil, «Soporte» le muestra la lista de tickets de todo su equipo.

**Por qué esta prioridad**: sin esto el equipo no puede preguntar nada y el partner no sabe qué pasó con lo que contó.

**Prueba independiente**: con un ticket en «Esperando tu respuesta» y una respuesta de Auphere sin leer, el partner ve el punto, abre el ticket desde la campana, responde con un adjunto y el estado pasa a En curso. Otro miembro del mismo partner ve el ticket en su lista; un miembro de otro partner recibe un 404 al pedirlo.

**Escenarios de aceptación**:

1. **Dado** una respuesta de Auphere sin leer, **cuando** el partner carga la consola, **entonces** el icono de Soporte lleva un punto y el ticket aparece con su título resaltado en la lista.
2. **Dado** el ticket en «Esperando tu respuesta», **cuando** el partner responde, **entonces** pasa a «En curso» y el reloj de SLA del equipo vuelve a correr.
3. **Dado** un ticket «Resuelto», **cuando** el partner pulsa «No, sigue pasando», **entonces** vuelve a «En curso»; **cuando** pulsa «Sí, cerrar», **entonces** se cierra.
4. **Dado** un ticket «Cerrado», **cuando** el partner quiere añadir algo, **entonces** la consola le ofrece abrir un ticket nuevo enlazado a ese, no responder en él.
5. **Dado** el teléfono (hasta 900 px), **cuando** el partner abre el menú del perfil, **entonces** «Soporte» está ahí, porque la barra superior no tiene sitio para el icono.

---

### Historia 4 — Capturar esta pantalla y señalar el problema (Prioridad: P2)

En vez de pegar una captura, Marta pulsa «Capturar esta pantalla». El modal se oculta, la consola pinta la vista que había detrás con los teléfonos, nombres y mensajes de sus clientes tapados por bloques, y abre el editor. Marta pone una flecha y un recuadro, escribe «No lee las fotos» y tapa un nombre más. «Usar esta captura» sustituye la miniatura.

**Por qué esta prioridad**: aporta la evidencia que pidió Luis, pero las historias 1 a 3 ya funcionan con capturas pegadas o subidas.

**Prueba independiente**: en la vista Clientes, capturar, comprobar que los datos marcados como privados salen tapados, anotar solo con el teclado y enviar. La imagen guardada es la aplanada: lo tapado no se recupera de ella.

**Escenarios de aceptación**:

1. **Dado** una vista con teléfonos de clientes finales, **cuando** se pulsa «Capturar esta pantalla», **entonces** la imagen muestra esos datos como bloques sólidos y el modal no sale en ella.
2. **Dado** el editor abierto, **cuando** se elige «Tapar» y se marca una zona, **entonces** queda una caja sólida opaca, nunca un desenfoque.
3. **Dado** el editor y solo el teclado, **cuando** se pulsa la letra de una herramienta, se coloca la marca con dos Intro y se mueve con las flechas, **entonces** la marca queda puesta sin arrastrar.
4. **Dado** que la captura falla, **cuando** vuelve el error, **entonces** el modal lo dice en una frase y sugiere pegar una captura propia; nada se pierde.

---

### Historia 5 — Los tickets no se quedan colgados (Prioridad: P2)

AU-134 lleva tres días en «Esperando tu respuesta»: la campana de Marta se lo recuerda. A los siete, pasa solo a «Resuelto» y se lo avisa. Si nadie dice nada en otros siete días, se cierra solo y también se avisa.

**Por qué esta prioridad**: sin esto la bandeja se llena de tickets que nadie sabe si siguen vivos, y sin correo (D6) no hay otro empujón.

**Prueba independiente**: con el reloj del sistema avanzado, un ticket en espera recibe el recordatorio a los 3 días, pasa a Resuelto a los 7 y a Cerrado 7 días después; cada paso deja su evento y su aviso, una sola vez.

**Escenarios de aceptación**:

1. **Dado** un ticket en espera desde hace 3 días, **cuando** pasa la comprobación periódica, **entonces** el partner recibe un recordatorio en la campana, y solo uno.
2. **Dado** un ticket en espera desde hace 7 días, **cuando** pasa la comprobación, **entonces** pasa a Resuelto y lo dice en su historial y en la campana.
3. **Dado** un ticket Resuelto desde hace 7 días, **cuando** pasa la comprobación, **entonces** pasa a Cerrado, con su evento y su aviso.

---

### Historia 6 — Tickets internos y en nombre de un partner (Prioridad: P2)

Diego crea en el panel «Rotar la clave de Resend antes del 15 de diciembre» sin partner, de tipo Tarea, con fecha límite. Laura recibe una llamada de Kúbica Studio y abre un ticket en su nombre con «El partner lo ve en su consola» encendido.

**Por qué esta prioridad**: es lo que Luis pidió para el control interno; no bloquea a los partners.

**Prueba independiente**: un ticket sin partner y uno con partner y oculto no aparecen en ninguna respuesta de la consola de ningún partner; el visible aparece en la consola de ese partner con «abierto por Auphere».

**Escenarios de aceptación**:

1. **Dado** el diálogo «Nuevo ticket» del panel sin partner, **cuando** se crea, **entonces** es interno y el interruptor de visibilidad no se puede encender.
2. **Dado** un ticket con partner y el interruptor apagado, **cuando** el partner pide su lista o ese ticket, **entonces** no lo ve (404 opaco para el detalle).
3. **Dado** un ticket con partner y el interruptor encendido, **cuando** se crea, **entonces** el partner lo ve en Soporte como «abierto por Auphere» y le llega un aviso.

---

### Historia 7 — Las ideas tienen su propio camino (Prioridad: P3)

Iván, del equipo de Kúbica, abre «Una idea»: conectar Shopify. No se le pregunta si le impide trabajar. En el panel pasa a «En valoración» y luego a «Planificada»; cuando sale, «Disponible» con el enlace a la novedad. Iván lo ve con esas mismas palabras.

**Prueba independiente**: una idea recorre sus estados y el partner ve cada etiqueta y el enlace final; ninguna idea tiene reloj de SLA ni cierre automático.

**Escenarios de aceptación**:

1. **Dado** el tipo «Una idea», **cuando** se rellena el modal, **entonces** no aparece la pregunta del impacto.
2. **Dado** una idea marcada «Disponible» con enlace, **cuando** el partner la abre, **entonces** ve «Disponible» y el enlace.

---

### Historia 8 — Las capturas no se guardan para siempre (Prioridad: P3)

Noventa días después de cerrarse AU-134, sus capturas se borran. El ticket y su conversación siguen ahí; donde estaba la imagen pone que ya no está y por qué.

**Prueba independiente**: con el reloj avanzado, un ticket cerrado hace 91 días pierde sus adjuntos y deja una línea en la auditoría; uno cerrado hace 89, no.

**Escenarios de aceptación**:

1. **Dado** un ticket cerrado hace más de 90 días, **cuando** pasa la comprobación periódica, **entonces** sus adjuntos dejan de existir en el almacenamiento y en la base, y queda una línea en el registro de actividades.
2. **Dado** un adjunto borrado, **cuando** alguien abre el ticket, **entonces** ve «Esta captura ya no está: las borramos 90 días después de cerrar el ticket», y el resto del ticket igual.

---

### Casos límite

- **Un partner que pide el ticket de otro**, uno interno o uno oculto: la misma respuesta 404 opaca que para un ticket que no existe. Nada distingue «no existe» de «no es tuyo».
- **Un partner que manda prioridad, asignación, visibilidad, etiquetas o su propio rol** en el cuerpo de una petición: se rechaza la petición; ninguna de esas cosas se acepta desde la consola. El rol, la persona y el partner del contexto salen siempre de la sesión.
- **Un archivo que dice ser PNG y no lo es**, un SVG, un PDF, más de 5 MB o más de 5 imágenes: se rechaza con un mensaje que dice cuál y por qué; lo demás del borrador se conserva.
- **El Companion abre un ticket**: aterriza en la misma tabla, con origen «Companion», y el partner lo ve en Soporte como «desde el Companion». No sale ningún correo.
- **Dos personas del equipo responden a la vez**: las dos respuestas quedan, en el orden en que llegaron.
- **Un operador deshabilitado** o una petición del panel sin identificar al operador: no puede escribir en un ticket.
- **Un cliente referenciado que ya no es del partner** o no existe: el mismo 404 opaco que hoy, sin decir de quién es.
- **El partner cierra el modal a mitad de una subida**: el borrador conserva lo que ya estaba; nada queda a medias en el ticket, porque el ticket solo existe al enviar.
- **Ausencia diseñada (§V)**: si un partner no tiene ningún ticket, Soporte dice que no hay ninguno y ofrece abrir uno; no hay vistas vacías ni botones apagados. Si la captura no es posible en ese navegador, el botón no se ofrece y se pega o se sube.

## Requisitos *(obligatorio)*

### Requisito 1 — Abrir un ticket desde la consola

**Historia de usuario:** Como persona del equipo de un partner, quiero contar un fallo, una idea o una pregunta sin salir de lo que estoy haciendo, para que Auphere lo reciba con todo el contexto.

#### Criterios de aceptación

1. La consola DEBE mostrar un acceso a Soporte en la barra superior de sus dos shells (v1 y v2) y una entrada «Soporte» en el menú del perfil; en anchos de hasta 900 px DEBE quedar al menos la entrada del menú del perfil.
2. WHEN el partner pulsa el acceso de la barra superior THEN la consola DEBE abrir el diálogo «Nuevo ticket» sobre la vista actual, con el foco atrapado dentro; WHEN pulsa Esc THEN el diálogo DEBE cerrarse y devolver el foco al acceso.
3. El diálogo DEBE pedir tipo (Algo falla · Una idea · Una pregunta), título y descripción, y ofrecer cliente afectado (opcional, entre los clientes del partner) y adjuntos (opcional). WHERE el tipo es «Algo falla» EL diálogo DEBE preguntar además si le impide trabajar.
4. IF el título o la descripción están vacíos al pulsar «Enviar ticket» THEN la consola DEBE marcar cada campo vacío con un mensaje debajo, llevar el foco al primero, y NO DEBE enviar nada.
5. WHEN el envío funciona THEN el sistema DEBE crear un ticket con un `AU-n` nuevo, en estado Nuevo, de origen «consola», visible para su partner, y la consola DEBE mostrar el `AU-n` con un acceso al ticket.
6. IF el envío falla THEN la consola DEBE mantener el diálogo abierto con todo lo escrito y adjuntado, y ofrecer reintentar.
7. WHEN el partner cierra el diálogo sin enviar THEN la consola DEBE conservar el borrador (tipo, título, descripción, cliente, impacto y adjuntos) hasta que lo envíe o lo descarte, aunque cambie de vista; IF recarga la página THEN DEBE conservar al menos el texto.
8. La consola DEBE mostrar, antes de enviar, qué contexto se adjunta, y el sistema DEBE guardarlo con el ticket: la página, la versión de la consola (shell y build), navegador y sistema, tamaño de ventana, idioma, zona horaria, el cliente que estaba mirando y los identificadores de las últimas peticiones fallidas. El rol, la persona y el partner DEBEN salir de la sesión, nunca de lo que manda el navegador.
9. El sistema DEBE limitar la apertura de tickets por persona en una ventana corta (hoy 6 por minuto) y, al pasarse, responder que espere sin perder el borrador.
10. IF el cliente indicado no existe o no es del partner THEN el sistema DEBE responder con el mismo 404 opaco, sin crear el ticket.

### Requisito 2 — Adjuntos

**Historia de usuario:** Como partner o como equipo, quiero adjuntar imágenes al abrir y al responder, para no tener que describir con palabras lo que se ve.

#### Criterios de aceptación

1. La consola DEBE aceptar imágenes pegando con ⌘V (o Ctrl+V) en el diálogo y en la caja de respuesta, arrastrando y eligiendo un archivo.
2. El sistema DEBE aceptar solo PNG, JPEG y WebP, de 5 MB como mucho cada una y 5 como mucho por mensaje. IF un archivo no cumple THEN el sistema DEBE rechazarlo diciendo cuál y por qué, y NO DEBE aceptar nunca SVG.
3. El sistema DEBE comprobar el tipo real del archivo por su contenido, no por su nombre ni por lo que declara el navegador, y DEBE volver a codificar la imagen antes de guardarla para que no conserve metadatos.
4. El sistema DEBE servir un adjunto solo a quien puede ver el mensaje al que pertenece, a través de la API y con la misma regla de visibilidad que el ticket. NO DEBE entregar al navegador del partner una dirección del almacenamiento que funcione sin su sesión.
5. Las respuestas del equipo al partner DEBEN admitir adjuntos con las mismas reglas. Las notas internas NO DEBEN admitir adjuntos en esta entrega.

### Requisito 3 — Capturar esta pantalla y anotar

**Historia de usuario:** Como partner, quiero capturar la vista en la que estoy y marcar el problema, para mandar más evidencia sin herramientas aparte.

#### Criterios de aceptación

1. WHEN el partner pulsa «Capturar esta pantalla» THEN la consola DEBE ocultar el diálogo, pintar la vista actual como imagen y abrir el editor con ella. El diálogo NO DEBE aparecer en la imagen.
2. WHEN se captura THEN todo elemento de la consola marcado como dato privado (teléfonos, nombres y mensajes de clientes finales) DEBE salir como un bloque sólido, sin su texto.
3. La captura DEBE poder leerse en Chrome, Safari y Firefox de escritorio en las vistas principales de la consola. No se exige que sea idéntica a la pantalla.
4. IF la captura falla THEN la consola DEBE decirlo en una frase, sugerir pegar o subir una captura propia, y NO DEBE perder nada del borrador.
5. El editor DEBE funcionar sobre cualquier imagen adjunta (pegada, subida o capturada) y ofrecer flecha, recuadro, texto, tapar y recortar.
6. «Tapar» DEBE dibujar una caja sólida opaca, nunca un desenfoque ni un pixelado. WHEN se acepta la edición THEN la consola DEBE aplanar la imagen en el navegador, y solo la imagen aplanada DEBE salir del equipo del partner.
7. Cada herramienta DEBE poder elegirse con una letra, y toda marca DEBE poder ponerse, moverse y quitarse solo con el teclado, sin arrastrar (WCAG 2.5.7).
8. IF la imagen viene pegada o subida THEN el editor DEBE recordar que se tapen los datos de clientes, porque esa imagen no se tapa sola.
9. La captura y el editor NO DEBEN cargarse en la consola hasta que el partner abra el diálogo de un ticket.
10. WHEN el partner pulsa sobre la imagen sin arrastrar THEN el editor NO DEBE fallar ni dejar una marca, salvo con «Texto», que DEBE pedir sus palabras donde se pulsó. El cursor del teclado DEBE verse solo mientras se usa el teclado. Añadir un texto a la captura NO DEBE enviar el ticket ni sacar el foco del editor. _(Añadido tras la prueba de Luis en staging, 2026-12-01: pulsar sobre la captura tumbaba la vista entera, el cursor salía siempre como un círculo rojo en medio de la imagen, y al revisarlo apareció que añadir un texto enviaba el formulario del ticket.)_

### Requisito 4 — Soporte en la consola: lista y detalle

**Historia de usuario:** Como persona del equipo de un partner, quiero ver los tickets de mi equipo y lo que Auphere responde, para saber en qué punto está cada cosa.

#### Criterios de aceptación

1. La consola DEBE tener una vista «Soporte» con los tickets visibles del partner, de todo su equipo, separados en Abiertos y Resueltos, con búsqueda por título o `AU-n`.
2. Cada fila DEBE decir `AU-n`, título, tipo, cliente si lo hay, quién lo abrió (una persona del equipo, «desde el Companion» o «abierto por Auphere»), estado en palabras del partner y última actividad.
3. Cada ticket DEBE tener su propia dirección en la consola, y los avisos de la campana sobre un ticket DEBEN llevar a ella.
4. El detalle DEBE mostrar el ticket, sus mensajes públicos y sus cambios de estado en orden, con los adjuntos y el contexto que se envió. NO DEBE mostrar prioridad, asignación, etiquetas, notas internas ni el estado Bloqueado.
5. El partner DEBE poder responder con texto y adjuntos. WHEN responde a un ticket en «Esperando tu respuesta» o «Resuelto» THEN el ticket DEBE pasar a «En curso».
6. El partner DEBE poder marcar como resuelto un ticket suyo abierto, y, en uno resuelto, confirmar el cierre o decir que sigue pasando.
7. WHILE un ticket está Cerrado la consola NO DEBE ofrecer responder en él; DEBE ofrecer abrir uno nuevo enlazado, y los dos tickets DEBEN mostrar el enlace.
8. La lista y el detalle DEBEN tener sus estados honestos: cargando con filas fantasma de la altura final, vacío con su acceso a abrir uno, error con reintentar, y parcial cuando un adjunto no carga o ya se borró.
9. WHEN una persona abre un ticket THEN el sistema DEBE marcar como leído para esa persona lo que había en él. El acceso de Soporte DEBE llevar un punto mientras esa persona tenga respuestas de Auphere sin leer.

### Requisito 5 — Estados y ciclo de vida

**Historia de usuario:** Como equipo de Auphere, quiero estados que digan quién tiene la pelota, y que los tickets abandonados se cierren solos avisando.

#### Criterios de aceptación

1. Un fallo, una pregunta o una tarea DEBE estar en uno de: Nuevo, En curso, Bloqueado, Esperando al partner, Resuelto, Cerrado. El partner DEBE verlos como Recibido, En curso (también para Bloqueado), Esperando tu respuesta, Resuelto y Cerrado.
2. Una idea DEBE estar en uno de: Nueva, En valoración, Planificada, Disponible, Descartada. El partner DEBE ver Recibida en lugar de Nueva y las demás igual. Una idea Disponible PUEDE llevar un enlace a la novedad. Disponible y Descartada son finales, como Cerrado.
3. WHEN un ticket lleva 3 días en «Esperando al partner» THEN el sistema DEBE avisar al partner en la campana, una sola vez por espera.
4. WHEN un ticket lleva 7 días en «Esperando al partner» THEN el sistema DEBE pasarlo a Resuelto y avisarlo; WHEN lleva 7 días Resuelto THEN DEBE pasarlo a Cerrado y avisarlo.
5. Las ideas y los tickets que el partner no ve NO DEBEN recibir recordatorios ni cierres automáticos.
6. Todo cambio de estado, de prioridad, de asignación y de visibilidad DEBE quedar como evento del ticket, con quién lo hizo (una persona del partner, un operador o el sistema) y cuándo, y en el registro de actividades de Auphere.
7. Un cierre o resolución automáticos DEBEN hacerse una sola vez aunque la comprobación periódica corra dos veces o en paralelo.

### Requisito 6 — La bandeja del panel

**Historia de usuario:** Como operador de Auphere, quiero ver primero lo que vence y lo que nadie ha cogido, para responder a tiempo sin depender de un correo.

#### Criterios de aceptación

1. El panel DEBE sustituir la página «Tickets» actual por una bandeja con las vistas Todos abiertos, Sin asignar, Míos, Esperando al partner, Internos y Resueltos, y por tipo (Fallos, Ideas, Preguntas, Tareas), cada una con su número.
2. La bandeja DEBE filtrar por partner, prioridad, persona asignada y etiqueta, y buscar por título, partner o `AU-n`.
3. Cada fila DEBE decir `AU-n`, título, tipo, partner (o «Interno»), prioridad, reloj de SLA o fecha límite, estado y persona asignada (o que no la tiene).
4. La bandeja DEBE ordenarse por el reloj de SLA: lo vencido primero, después lo que vence antes, y al final lo que no tiene reloj, por última actividad.
5. El número de «Tickets» del menú lateral DEBE contar los tickets nuevos sin asignar.
6. Todas las vistas DEBEN tener sus estados honestos (cargando, vacío, error, parcial).

### Requisito 7 — El reloj de SLA

**Historia de usuario:** Como operador, quiero saber cuánto me queda para responder, con el horario que Auphere promete.

#### Criterios de aceptación

1. El horario laborable DEBE ser de lunes a viernes, de 9:00 a 18:00 hora de Madrid, sin festivos.
2. WHEN se abre un fallo que impide trabajar THEN el plazo de respuesta DEBE ser de 4 horas laborables. WHEN se abre cualquier otro fallo o una pregunta THEN el plazo DEBE vencer al final del siguiente día laborable. Las ideas y las tareas NO DEBEN tener reloj.
3. Un ticket del Companion DEBE tomar el plazo que ya le asigna su motor: el urgente equivale a 4 horas laborables y el resto al siguiente día laborable.
4. El reloj DEBE correr desde que el partner escribe (al abrir o al responder) hasta la siguiente respuesta pública de Auphere. WHILE el ticket espera al partner, está resuelto o cerrado, el reloj NO DEBE correr.
5. La bandeja DEBE mostrar el tiempo que queda, «Vencido» con cuánto, «En pausa» cuando espera al partner, o la fecha límite si el ticket la tiene.

### Requisito 8 — El detalle de trabajo en el panel

**Historia de usuario:** Como operador, quiero responder al partner, anotar para el equipo y cambiar el ticket desde una sola vista, con los datos del partner al lado.

#### Criterios de aceptación

1. El detalle DEBE mostrar el ticket, los mensajes públicos, las notas internas, los eventos y el contexto adjunto, en orden.
2. El detalle DEBE ofrecer «Responder al partner» y «Nota interna» como dos modos distintos, cada uno con su borrador. La nota DEBE llevar fondo propio, la etiqueta «Nota interna · solo equipo» y un botón «Guardar nota»; la respuesta, «Lo ve el partner» y «Enviar al partner».
3. WHERE el ticket no es visible para el partner EL detalle NO DEBE ofrecer responder al partner.
4. El operador con `operate` DEBE poder cambiar estado, prioridad (Baja, Normal, Alta, Urgente), persona asignada, etiquetas y fecha límite. IF la persona que se asigna no es un operador habilitado con `operate` THEN la API DEBE rechazar el cambio, y la lista de «Asignado» NO DEBE ofrecerla.
5. WHEN se abre un fallo que impide trabajar THEN su prioridad inicial DEBE ser Alta; en otro caso, Normal. Solo el equipo cambia la prioridad.
6. Una respuesta pública DEBE firmarse ante el partner con el nombre de pila del operador + «de Auphere», o «Equipo de Auphere» si su cuenta no tiene nombre; el panel DEBE mostrar quién fue.
7. El detalle DEBE mostrar una tarjeta del partner con su saldo, número de clientes, tickets abiertos, fecha de alta, accesos a su Consumo, Modelos, Conocimiento y Auditoría, y sus otros tickets. WHERE el operador tiene `impersonate` LA tarjeta DEBE ofrecer «Ver como» con la suplantación que ya existe.
8. IF la petición del panel no identifica a un operador habilitado con `operate` THEN la API DEBE rechazar toda escritura en un ticket.
9. El panel DEBE mostrar el contexto adjunto como texto, nunca como contenido activo: lo escribió el navegador del partner.

### Requisito 9 — Tickets internos y en nombre de un partner

**Historia de usuario:** Como operador, quiero apuntar lo pendiente del equipo y abrir un ticket cuando un partner nos avisa por teléfono.

#### Criterios de aceptación

1. El panel DEBE ofrecer «Nuevo ticket» con título, tipo (Fallo, Idea, Pregunta, Tarea), partner opcional, persona asignada opcional, descripción, fecha límite opcional y el interruptor «El partner lo ve en su consola».
2. WHERE no hay partner EL interruptor NO DEBE poder encenderse, y el ticket DEBE ser interno.
3. WHEN se crea con partner y el interruptor encendido THEN el partner DEBE verlo en Soporte como «abierto por Auphere» y recibir un aviso. WHEN se crea con el interruptor apagado THEN el partner NO DEBE verlo por ninguna vía.
4. Un ticket con partner y oculto DEBE poder mostrarse al partner más tarde, avisando de que verá el título y la descripción. Un ticket visible NO DEBE poder ocultarse.
5. El tipo Tarea solo DEBE poder crearse desde el panel.

### Requisito 10 — Avisos sin correo

**Historia de usuario:** Como partner, quiero enterarme en la consola de lo que pasa con mis tickets; como Auphere, no quiero mandar correos por esto.

#### Criterios de aceptación

1. WHEN Auphere responde al partner, pasa un ticket a «Esperando al partner», Resuelto o Cerrado, cambia el estado de una idea, abre un ticket visible en nombre del partner o lo hace visible, o salta el recordatorio de los 3 días, THEN el sistema DEBE crear un aviso en la campana del partner con texto propio en español e inglés, que lleve al ticket.
2. Los avisos sobre tickets que ya existen en la campana con los tipos de F4 DEBEN mostrarse con texto, no como «Aviso: support.ticket_opened».
3. El flujo de tickets NO DEBE enviar ningún correo: ni el acuse al partner al abrir, ni el aviso interno a Auphere, ni ningún otro.
4. El sistema DEBE seguir escribiendo una línea de log al abrir un ticket, con su partner, su tipo y su tema, para poder contar peticiones por tema.
5. Lo que hace el propio partner (abrir, responder, cerrar) NO DEBE avisarle a él mismo.

### Requisito 11 — Un solo camino de entrada

**Historia de usuario:** Como Auphere, quiero que un ticket sea lo mismo venga de donde venga.

#### Criterios de aceptación

1. WHEN el Companion abre un ticket THEN DEBE aterrizar en la misma tabla, con origen «Companion», título y descripción, visible para su partner, y el partner DEBE verlo en Soporte.
2. La comprobación que hace el Companion de que su ticket existe DEBE leer el ticket, no la campana.
3. Los tickets abiertos antes de esta spec DEBEN conservar su `AU-n`, su historial y su contenido, con sus estados y categorías traducidos según las clarificaciones.

### Requisito 12 — Aislamiento

**Historia de usuario:** Como Auphere, quiero que ningún partner pueda ver nada que no sea suyo ni nada que sea solo del equipo, aunque una consulta tenga un fallo.

#### Criterios de aceptación

1. Un partner DEBE alcanzar solo los tickets de su partner que estén marcados como visibles para él, y la base de datos DEBE imponerlo por sí misma, no solo la API.
2. Los mensajes, adjuntos, eventos y marcas de leído de un ticket DEBEN seguir la misma regla a través de su ticket: lo que cuelga de un ticket oculto o ajeno NO DEBE llegar al partner.
3. Las notas internas DEBEN guardarse aparte de lo que el partner puede leer, de forma que ninguna consulta hecha con la sesión de un partner pueda devolverlas.
4. Un ticket sin partner NO DEBE poder cumplir nunca la regla de visibilidad de un partner.
5. Ninguna respuesta de la consola (Soporte, campana, Auditoría, Companion ni ninguna otra) DEBE contener un ticket interno, uno oculto, una nota interna o algo de otro partner. Se DEBE probar con un barrido sobre todas las rutas de la consola, no con una lista.
6. IF una petición de la consola intenta fijar prioridad, asignación, visibilidad, etiquetas, fecha límite, rol, persona o partner THEN el sistema DEBE rechazarla.
7. Las personas de un cliente (consola de customers y app) NO DEBEN alcanzar los tickets de su partner.

### Requisito 13 — Retención de las capturas

**Historia de usuario:** Como encargado del tratamiento de los datos de los clientes finales, Auphere quiere guardar las capturas solo el tiempo necesario.

#### Criterios de aceptación

1. WHEN un ticket lleva 90 días Cerrado (o una idea, Disponible o Descartada) THEN el sistema DEBE borrar sus adjuntos del almacenamiento y de la base, y DEBE conservar el texto.
2. Cada borrado DEBE dejar una línea en el registro de actividades con el ticket y cuántos adjuntos se borraron.
3. IF un borrado falla a medias THEN el sistema DEBE reintentarlo en la siguiente pasada, y NO DEBE dar el adjunto por borrado mientras siga en el almacenamiento.

### Entidades clave *(si la feature toca datos)*

- **Ticket**: lo que se cuenta. `AU-n`, tipo, título, descripción, origen (consola, Companion, panel), impacto, prioridad, estado, persona asignada, etiquetas, fecha límite, cliente, contexto adjunto, plazo de SLA, enlace a otro ticket y si el partner lo ve. Pertenece a un partner o a ninguno (interno). La RLS lo alcanza por su partner **y** su visibilidad.
- **Mensaje**: lo que ve el partner. Lo escribe una persona del partner, un operador o el sistema. Pertenece al ticket; la RLS lo alcanza a través de él.
- **Nota interna**: solo del equipo. Pertenece al ticket, pero ninguna regla de partner la alcanza: solo la de administración.
- **Adjunto**: una imagen de un mensaje. La RLS la alcanza a través del mensaje y su ticket.
- **Evento**: un cambio del ticket (abrir, estado, prioridad, asignación, visibilidad, recordatorio). La RLS lo alcanza a través del ticket.
- **Lectura**: hasta dónde ha leído cada persona del partner cada ticket. De la persona y su partner, a través del ticket.

## Criterios de éxito *(obligatorio)*

- **CE-001**: Un partner abre un ticket con una captura anotada en menos de 2 minutos desde que pulsa el icono.
- **CE-002**: Todo ticket abierto desde la consola o el Companion aparece en la bandeja del panel en cuanto se carga, y el contador lo cuenta.
- **CE-003**: Una respuesta de Auphere llega a la campana del partner en el siguiente refresco de la consola (hoy, como mucho un minuto).
- **CE-004**: Cero notas internas, tickets internos, tickets ocultos o datos de otro partner en cualquier respuesta de la consola, comprobado por el barrido de aislamiento.
- **CE-005**: Cero correos enviados por el flujo de tickets.
- **CE-006**: La captura de las vistas principales se lee en Chrome, Safari y Firefox, con los datos privados tapados.
- **CE-007**: Ningún ticket se queda en «Esperando al partner» más de 7 días ni Resuelto más de 7 días.
- **CE-008**: Ningún adjunto sobrevive más de 90 días a su ticket cerrado.

## Fuera de alcance

- Correos de cualquier tipo sobre tickets — D6.
- Duplicados entre partners, motivo de cierre, enlace a ingeniería (Linear), triaje con teclado, respuestas guardadas, valoración y responder por correo — eran fase 2 o «más tarde» y Luis los quitó.
- Tablero de votos de ideas — D4.
- Acceso de las personas de un cliente — D3.
- Avisos por mención con @ — no hay canal sin correo; se escribe como texto.
- Adjuntos en notas internas — así ningún adjunto es a la vez interno y alcanzable.
- Festivos en el calendario del SLA — Luis eligió lunes a viernes sin festivos.
- Editar o borrar un mensaje enviado — un ticket se cierra, no se reescribe.
- Capturar otras pestañas o el escritorio (getDisplayMedia) — pide permiso en cada captura y no tapa datos.
- Subir React a 19.3 — riesgo bajo pero no hace falta; va aparte.

## Supuestos

- El equipo de Auphere son 3 a 5 personas y hay entre 20 y 100 partners; el volumen es de decenas de tickets por semana, no de miles.
- La campana de la consola sigue refrescándose como hoy (cada 60 segundos), y eso basta como canal de aviso.
- Los componentes de la consola que pintan datos de clientes finales se pueden marcar como privados sin cambiar lo que muestran.
- El almacenamiento de medios de Auphere en la UE (el mismo de los adjuntos de clientes) sirve para las capturas.
- Las cuentas del panel tienen nombre visible; si no, se usa «Equipo de Auphere».
