# Especificación: Android como la demo, primer lote

**Rama**: `087-android-como-la-demo` · **Creada**: 2026-11-30 · **Estado**: Borrador

**Entrada**: Andrés (owner), 2026-11-30: «necesitamos actualizarla y auditarla correctamente para que se vea y funcione tal cual como en la demo en la que estuvimos trabajando (la cual ya está aprobada por el equipo)… Empezaremos trabajando en la app mobile de Android». Tras la auditoría en su teléfono aprobó empezar por el lote 1: «Sí, lote 1».

## Encabezado Auphere *(obligatorio)*

| Campo | Valor |
|---|---|
| **Superficie de confianza** | Ninguna nueva. Solo cambia cómo se ve la app móvil en Android (y el titular de Entrar en las dos plataformas). No toca la API ni lo que la app lee o envía. |
| **Garantías de aislamiento tocadas** | Ninguna. |
| **Nota que la justifica** | Auditoría del 2026-11-30 en un Honor ABR-NX1 (Android 16), app 1.3.0 en modo de ejemplo, comparada con la demo aprobada: `Documents/Auphere/docs/ux/auditoria-app-movil-2026-11-30/` (fuera del repo). Las capturas que importan están en `evidence/`. |
| **Qué se mide** | Nada nuevo. |

## Contexto

La spec 069 llevó a la app el diseño de la demo el 2026-11-21. La demo siguió cambiando después con el owner, y la auditoría en un teléfono real encontró quince diferencias. Este primer lote corrige las cuatro que más se ven en Android. Las demás quedan para los lotes 2 y 3.

La 069 decidió, con el owner, que **Android sigue en Material 3** y no imita la cápsula de vidrio de la demo. Esta spec no cambia esa decisión: pone los colores, las etiquetas y la colocación de la demo dentro de los componentes de Material 3.

## Clarificaciones

### Sesión 2026-11-30

- P: En Android, ¿la barra de pestañas pasa a ser la cápsula de la demo? → R: No. Sigue siendo la barra inferior de Material 3 (spec 069, Clarificaciones), con los colores de la marca y los cuatro nombres siempre visibles.
- P: En Android, ¿dónde va «Nueva reserva»? → R: En la cabecera de Reservas, junto al menú ⋯ y a Ajustes, igual que ya está en iOS. Es la decisión de la demo: el owner pidió subirlo «para que la vista tenga mejor visibilidad y fluidez» porque el botón flotante tapaba reservas. El botón flotante de «Llegada sin reserva» se queda, porque solo aparece con aforo y es pequeño.
- P: ¿Qué titular lleva Entrar? → R: El de la demo aprobada: «Ningún cliente sin respuesta» / «No customer left unanswered». El actual («Tus clientes, siempre accesibles») se escribió al implementar la 069 y no lo eligió el owner.
- P (2026-11-30, después del lote 1): ¿Android sigue en Material 3 o se ve como la demo? → R: **Como la demo.** El owner: «Me gustaría que la app mobile de Android esté tal cual el diseño de la Demo», y al preguntarle si eso cambia la decisión de la 069: «Sí, como la demo». **Enmienda a la spec 069** (Clarificaciones, «Material 3», y Requisito 4.1): en Android la barra de pestañas es la cápsula flotante de la demo, con la lente y el botón de búsqueda aparte, y los botones de cabecera van en círculos y cápsulas. Se mantiene el Requisito 4.3 de la 069: **sin desenfoque** en Android; las superficies son opacas con filo y sombra, por rendimiento. El Requisito 1 de esta spec queda sustituido por el 5.
- P: El recorte de textos al cambiar de tema, ¿entra en este lote? → R: Sí, como requisito, pero su arreglo toca la parte nativa de Android y se prueba primero (requisito 4, plan).

- P (2026-11-30, recorrido de diferencias): en la conversación que espera, la app ofrece «Devolver al agente» y la demo no. ¿Se quita? → R: **«Quítalo».** La tarjeta de espera solo ofrece «Atender a {nombre}»; devolver la conversación al agente sigue en el cuadro de escribir («Devolver») y en el menú, una vez atendida. Ver Requisito 8.

## Escenarios de usuario y pruebas *(obligatorio)*

### Historia 1 — La barra de pestañas es de Auphere (Prioridad: P1)

La persona abre la app en un Android con cualquier fondo de pantalla y ve la barra de pestañas con los colores de Auphere: fondo de tarjeta, la pestaña activa con un tinte menta y su icono y nombre en verde, y las cuatro pestañas con su nombre.

**Por qué esta prioridad**: hoy la barra toma el color del fondo de pantalla del teléfono (marrón en oscuro y salmón en claro en el Honor) y es lo primero que se ve en todas las pantallas.

**Prueba independiente**: con un fondo de pantalla de color fuerte, abrir la app en claro y en oscuro; la barra tiene los mismos colores en los dos teléfonos y los cuatro nombres.

**Escenarios de aceptación**:

1. **Dado** un Android con colores dinámicos del sistema, **cuando** abro la app, **entonces** la barra usa los colores de la marca y no los del fondo de pantalla.
2. **Dado** cualquier pestaña activa, **cuando** miro la barra, **entonces** veo el nombre de las cuatro pestañas.

---

### Historia 2 — «Nueva reserva» no tapa ninguna reserva (Prioridad: P1)

En Reservas, en Android, la persona encuentra «Nueva reserva» arriba, en la cabecera, y la lista se lee entera.

**Por qué esta prioridad**: el botón flotante tapa la tercera reserva del día y «Domingo · Cerrado» en la semana.

**Prueba independiente**: abrir Reservas en Android con un día lleno; ninguna fila queda debajo de un botón, y la cabecera ofrece «Nueva reserva», el menú y Ajustes.

**Escenarios de aceptación**:

1. **Dado** Reservas en Android, **cuando** miro la cabecera, **entonces** veo «Nueva reserva», el menú ⋯ y Ajustes, en ese orden.
2. **Dado** Reservas en Android, **cuando** toco «Nueva reserva» en la cabecera, **entonces** se abre Nueva reserva como antes.
3. **Dado** un día con aforo, **cuando** miro la lista, **entonces** sigue el botón flotante pequeño de «Llegada sin reserva».

---

### Historia 3 — Entrar como en la demo (Prioridad: P1)

La persona ve en Entrar el titular aprobado; con el teclado abierto, el logo nunca pasa por debajo de la hora ni de los iconos del teléfono; y en un teléfono como el Honor todo cabe sin que el texto final quede bajo la barra de gestos.

**Prueba independiente**: en el Honor, abrir Entrar, tocar el correo y escribir: la barra de estado conserva un fondo propio. Sin teclado, el texto bajo Google termina por encima de la barra de gestos.

**Escenarios de aceptación**:

1. **Dado** Entrar en español, **cuando** se abre, **entonces** el titular dice «Ningún cliente sin respuesta»; en inglés, «No customer left unanswered».
2. **Dado** Entrar con el teclado abierto, **cuando** el contenido sube, **entonces** detrás de la barra de estado hay un fondo del color de la marca y el logo no se ve debajo de la hora.
3. **Dado** un teléfono de 800 dp de alto sin teclado, **cuando** se abre Entrar, **entonces** el texto bajo «Continuar con Google» acaba por encima de la barra de gestos.

---

### Historia 4 — Cambiar de tema no corta textos (Prioridad: P2)

La persona tiene el modo oscuro programado. La app arranca en oscuro y, con ella abierta, el teléfono pasa a claro: ningún texto pierde su última palabra.

**Por qué esta prioridad**: en el Honor, arrancar en oscuro y pasar a claro corta textos en todas las pantallas («Abierta», «Sin 3», «15:3», «Nueva», «hoy 3»). Al revés no pasa, ni abriendo la app ya en claro (`evidence/recortes.jpg`, `evidence/recortes-no.jpg`).

**Prueba independiente**: en el Honor, forzar oscuro, abrir la app, ir a la Bandeja, forzar claro y recorrer Bandeja y Reservas.

**Escenarios de aceptación**:

1. **Dado** la app abierta tras arrancar en oscuro, **cuando** el teléfono pasa a claro, **entonces** los textos de la Bandeja, Reservas, Consumo y Ajustes se leen enteros.

## Requisitos *(obligatorio)*

### Requisito 1 — La barra de pestañas en Android

1. En Android la barra de pestañas DEBE usar el fondo de tarjeta de la app, el tinte menta suave para la pestaña activa, el verde de texto principal para su icono y su nombre, y el texto atenuado para las demás.
2. En Android la barra de pestañas NO DEBE tomar colores del sistema (colores dinámicos).
3. En Android la barra de pestañas DEBE enseñar el nombre de todas las pestañas.
4. En iOS la barra NO DEBE cambiar.

### Requisito 2 — Las herramientas de Reservas en Android

1. En Android la cabecera de Reservas DEBE ofrecer «Nueva reserva», el menú ⋯ y Ajustes, en ese orden, con su nombre accesible.
2. En Android NO DEBE haber botón flotante de «Nueva reserva».
3. WHEN el día tiene aforo THEN el botón flotante pequeño de «Llegada sin reserva» DEBE seguir.
4. WHILE no hay conexión, «Nueva reserva» NO DEBE aparecer en la cabecera, como hoy desaparece el botón flotante.

### Requisito 3 — Entrar

1. El titular DEBE ser «Ningún cliente sin respuesta» en español y «No customer left unanswered» en inglés.
2. WHEN el contenido de Entrar se desplaza THEN detrás de la barra de estado DEBE haber un fondo del color de la marca, para que nada pase por debajo de la hora.
3. En un teléfono de 800 dp de alto, sin teclado, todo el contenido de Entrar DEBE caber por encima de la barra de gestos.

### Requisito 4 — Cambiar de tema con la app abierta

1. WHEN el teléfono cambia entre claro y oscuro con la app abierta THEN ningún texto DEBE quedar cortado.
2. El arreglo NO DEBE devolver a la persona a otra pantalla ni borrar lo que esté escribiendo, salvo que el plan demuestre que no hay otra forma y el owner lo acepte.

### Requisito 5 — La cápsula de pestañas en Android (sustituye al Requisito 1)

1. En Android la barra de pestañas DEBE ser una cápsula flotante sobre el fondo de la pantalla, con las pestañas del cliente en el orden de la API, cada una con su icono y su nombre.
2. La pestaña activa DEBE llevar la lente: un fondo menta suave que se desliza hasta ella en 240 ms, sin rebote; con «Reducir movimiento», sin desplazamiento.
3. Junto a la cápsula DEBE haber un botón redondo de búsqueda que lleva a la Bandeja con el buscador abierto. WHERE el cliente no tiene Bandeja EL botón NO DEBE aparecer.
4. La Bandeja DEBE enseñar en su pestaña lo que espera a una persona, como hoy.
5. Con una sola pestaña NO DEBE haber cápsula (spec 031, R3.4).
6. La cápsula NO DEBE usar desenfoque (spec 069, R4.3) ni colores del sistema.

### Requisito 6 — Botones de cabecera en Android

1. En Android los botones de la cabecera de las pestañas DEBEN ir en un círculo (uno) o en una cápsula (varios), como en la demo, con su nombre accesible.

### Requisito 7 — Inicio como la demo (iOS y Android)

1. La tarjeta Hoy DEBE verse como las otras tres, sin marco ni fondo menta. Enmienda la spec 069, Requisito 11.1 («con marco menta»): el owner lo pidió en la demo el 2026-11-19 («colócala igual a las otras tres»).
2. La etiqueta de cada tarjeta DEBE ir a 13 pt, como en la demo, para que «Conversaciones» quepa en una línea a tamaño normal. Con texto grande se puede partir con guion.

### Requisito 8 — La conversación que espera (iOS y Android)

1. La tarjeta de espera NO DEBE ofrecer «Devolver al agente»: su única acción es «Atender a {nombre}» (o «Tomar el control» sin nombre). Devolverla sigue disponible tras atender, en el cuadro de escribir y en el menú de la conversación.

### Requisito 9 — Lo que comparten todas las pantallas de Android

1. La cápsula de pestañas, su botón de búsqueda y los botones de cabecera DEBEN ser semitransparentes (`glassFill`, entre 75 % y 100 % de opacidad; 92 % tras verlo en el Honor, porque sin desenfoque un botón verde se leía a través de los nombres de las pestañas), con filo fino y sin desenfoque ni halo claro. La cápsula y su búsqueda llevan sombra oscura solo por fuera (`boxShadow`); los botones de cabecera no, porque la cabecera nativa la recorta en un cuadrado gris.
2. El control segmentado DEBE tener carril redondeado y una pastilla rellena bajo la opción elegida, sin borde; la palabra elegida va en tinta y más gruesa. Enmienda la spec 069, R3.5 (borde 3:1 en el segmento elegido), por decisión del owner («tal cual el diseño de la Demo»).
3. Las pantallas de las pestañas DEBEN llevar la aurora verde suave de la demo arriba (`Aurora`), detrás de todo y sin captar toques, como una sola luz entre la cabecera y el cuerpo. Dentro de ella las pantallas no pintan fondo propio; fuera, lo conservan. La conversación y Ajustes quedan para otro lote.
4. La letra de Android DEBE seguir la escala de la demo: cuerpo 15,5, cabecera de fila 16, líneas secundarias 13,5, pequeña 12, título grande 28. Enmienda la spec 042, R7.3, en Android.
5. La cabecera DEBE ser transparente sobre la aurora y el contenido DEBE difuminarse en los 18 dp de debajo de la cabecera al pasar por ella, sin captar toques.

### Requisito 10 — Revisión del owner del 2026-12-01

Decidido por el owner tras ver el Honor: más contraste en la barra, «Atender» fijo sobre la barra y el cierre automático en una sola fila. Probó el nombre solo en la pestaña activa (como sus referencias) y lo descartó: el nombre sigue bajo el icono en todas.

1. Al pulsar un botón de icono, la marca de pulsación DEBE quedarse dentro de su forma (nada de onda sin límites).
2. El botón que lleva a Ajustes DEBE ser un engranaje, no una persona.
3. Ajustes DEBE seguir a la demo: la tarjeta de la persona aparte y Negocio y Rol en filas compactas con icono; los interruptores como los de la demo (carril de 48 × 28 en verde cuando están encendidos y botón blanco); Apariencia con Sistema, Claro y Oscuro (con icono) y una frase que explica Sistema; Idioma en una fila que abre la elección entre Español e English. La apariencia y el idioma elegidos se guardan en el teléfono.
4. El cierre automático de la Bandeja DEBE ser una sola fila («Cerrar chats inactivos» y la elección actual) que abre un selector con una frase que dice para qué sirve.
5. En Inicio, mientras alguien espera a una persona, su tarjeta con «Atender» DEBE ir justo encima de «Lo último en la Bandeja», dentro de la página (owner, 2026-12-01: primero se fijó sobre la barra y luego se descartó). La tarjeta DEBE poder cerrarse con una «X» sin atender (owner, 2026-12-01); sigue cerrada para esa misma espera y vuelve cuando espera alguien más. El aviso de la Bandeja no cambia.
6. En la Bandeja, los grupos DEBEN tener el borde igual de visible en todo su contorno; la lupa de la cabecera NO DEBE estar (la búsqueda es el botón redondo de la barra, que abre un campo de búsqueda en lugar del título, como en la demo); el primer filtro DEBE ser «Todos los canales», con su icono y su flecha, como en la demo.
7. La barra de pestañas DEBE contrastar con el fondo y con lo que pasa por debajo (casi opaca, borde claro y sombra amplia). Cada pestaña lleva su icono y su nombre debajo; la actual va sobre un fondo más claro que la barra (blanco en claro, velo claro en oscuro; antes menta, cambiado por el owner el 2026-12-01). La Bandeja conserva su icono de bandeja (el owner probó el de mensajes y lo descartó, 2026-12-01).
8. En Reservas, el botón de más acciones DEBE ser un icono de filtros que despliega sus opciones justo debajo (Lista de espera y Ajustes de reservas; con aforo, también Llegada sin reserva y Bloquear), cada una con su icono; tocar fuera o una opción lo cierra (owner, 2026-12-01). En iOS, el menú del sistema con el mismo icono.

### Requisito 11 — Revisión de calidad «premium» del 2026-12-01

Lista del owner (UX, UI, rendimiento y estabilidad), auditada en el código y medida en el Honor.

1. Una pantalla cuyo código falle DEBE mostrar una frase tranquila y «Reintentar», nunca cerrar la app (`ErrorBoundary` en la raíz, en las pestañas y en la conversación).
2. Sin conexión y sin nada leído aún, cada pantalla principal y la entrada DEBEN decirlo («Sin conexión. Lo verás en cuanto vuelva la red.») en lugar de un esqueleto que espera para siempre.
3. Cambiar de pestaña, elegir en un menú desplegable y tirar para recargar DEBEN responder con una vibración sutil; los controles segmentados, las pestañas, el botón de búsqueda y los interruptores DEBEN marcar la pulsación dentro de su forma.
4. Sin conexión, la línea en directo de la Bandeja NO DEBE reintentar cada 10 s: espera a que vuelva la red.
5. Ninguna promesa de una acción de la persona (abrir un enlace, adjuntar, abrir un archivo, leer la credencial de las fotos) DEBE quedar sin capturar.
6. En Entrar, el líquido NO DEBE congelarse porque el teléfono baje su frecuencia de refresco mientras nada se toca: un fotograma es lento a partir de 40 ms (por debajo de 25 fps), no de 20 ms. Enmienda la spec 069, R22.4 (owner, 2026-12-01: «la animación se paraliza tras dos segundos»).
7. Entrar NO DEBE desplazarse cuando su contenido cabe en la pantalla; solo con la letra más grande o un teléfono bajo, para que nada quede fuera de alcance (owner, 2026-12-01).
8. Los filtros de la Bandeja DEBEN ser un solo botón «Filtros» bajo el título, con lo elegido resumido a su lado («Abiertas · WhatsApp»), que abre una hoja con Estado (con los números que da la API), Canal (con su logo) y Agente; cada elección se aplica al momento y «Quitar filtros» vuelve a las abiertas de todos los canales y agentes. Sustituye la fila de fichas con desplazamiento lateral (owner, 2026-12-01).
9. Al pulsar un botón o una ficha, la marca de pulsación DEBE quedarse dentro de su forma redondeada y dejar leer el texto: se dibuja delante, recortada a la forma y en un velo translúcido (`ripple`), nunca como un recuadro (owner, 2026-12-01: Entrar y Google mostraban un rectángulo).
10. La barra de pestañas de Android NO DEBE llevar botón de búsqueda: solo Inicio, Bandeja, Reservas y Consumo, a todo el ancho, con aire entre la lente y las pestañas vecinas; la lente es lo más grande posible sin tocar las pestañas vecinas (2 dp de separación) y la pulsación es propia de la app: la misma pastilla, en la misma caja, que aparece bajo el dedo y encoge un poco el icono, nunca la onda del sistema. Al cambiar de pestaña, la lente se estira hacia la nueva (su borde delantero va primero, 180 ms, y el trasero la sigue, 240 ms), sin rebote; con «Reducir movimiento», sin desplazamiento. La búsqueda DEBE estar en la cabecera de la Bandeja, junto a Ajustes, y abrir el campo de búsqueda sobre la lista (owner, 2026-12-01). Enmienda el R5.3.
11. Al cambiar entre claro y oscuro NO DEBE haber estados a medias ni parpadeo: el selector se mueve al instante; 120 ms después toda la app (cabecera incluida) cambia en un mismo fotograma, sin tocar el modo noche de Android; y un velo del fondo anterior se disuelve en 240 ms (owner, 2026-12-01).
12. Cambiar de pestaña NO DEBE dejar fotogramas largos por la aurora: se dibuja con Skia en la GPU, no con SVG en la CPU (450 ms → ~70 ms medido en producción), y las pestañas visitadas no se desmontan.
13. Las hojas que suben desde abajo DEBEN tener las esquinas de arriba claramente redondeadas (28 dp, como la demo).
14. En la Bandeja, desplazarse NO DEBE arrastrar una fila ni abrir un chat: la fila solo sigue al dedo tras 28 dp en horizontal, y un toque que se movió más de 10 dp no abre la conversación (owner, 2026-12-01: «hipersensibilidad»).
15. En el calendario del mes, solo hoy —por su fecha completa— va en negro; nunca el mismo número de otro mes. Reservas no tiene botón «Hoy» (owner, 2026-12-01).
16. El fondo oscuro de una hoja DEBE cubrir toda la pantalla, también detrás de sus esquinas redondeadas, y aparecer con un fundido mientras la hoja sube.
17. El título del día en Reservas NO DEBE llevar «· hoy»: la tira de días ya marca hoy (owner, 2026-12-01).
18. Todo control segmentado de la app (Día/Semana/Mes, Lista/Cuadrícula, Apariencia, periodo de Consumo, corrección) DEBE moverse como la barra de pestañas: una pastilla que se desliza a la opción nueva en 240 ms y se estira un poco por el camino, sin rebote, y una opción que encoge un poco bajo el dedo (owner, 2026-12-01).
19. En Consumo, el gasto DEBE ir arriba y el saldo disponible debajo; el saldo dice en una línea cuánto dura y hasta cuándo («Para unos 4 meses · hasta el 31 mar 2027»), con el ritmo de los últimos 7 días solo para el lector de pantalla (owner, 2026-12-01).
20. El modo oscuro de la app DEBE ser el de la demo aprobada: sus valores de `.vp.dk` y la capa del 19 de noviembre (tinta #E8F1EE, secundario #95A6A0, líneas #2B3732, ámbar #F5B54A, rojo #FF8A80, lo elegido en blanco con tinta oscura y una aurora casi neutra), solo en la paleta de la app, sin tocar la de la consola web (owner, 2026-12-01).
21. El degradado del fondo NO DEBE mostrar anillos: se dibuja con difuminado y un grano imperceptible encima (owner, 2026-12-01).
22. En Android, Ajustes DEBE tener la misma cabecera que las pestañas: sin fondo propio, la aurora debajo y el difuminado de lo que se desplaza bajo ella (owner, 2026-12-01).

## Fuera de alcance

- Los lotes 2 y 3 de la auditoría: ficha de reserva y chat, Inicio, conversación que espera, Nueva reserva, Ajustes, fotos de contacto, datos de ejemplo.
- El desenfoque en Android.
- iOS, salvo el titular de Entrar.

## Supuestos

- El modo de ejemplo (`EXPO_PUBLIC_DEMO=1`) basta para probar los cuatro requisitos: no dependen de los datos.
- El Honor ABR-NX1 representa los Android con colores dinámicos y con letra más fina en oscuro (MagicOS). Un segundo Android, sin capa del fabricante, se prueba antes de cerrar el requisito 4.
