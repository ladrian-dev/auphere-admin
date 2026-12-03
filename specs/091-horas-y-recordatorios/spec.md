# Especificación: Horas del negocio y recordatorios configurables

**Rama**: `091-horas-y-recordatorios` · **Creada**: 2026-12-03 · **Estado**: Aprobada por Luis el 2026-12-03 («Sí, implementa la spec»). Las decisiones tomadas con criterio quedan confirmadas con la aprobación.

**Entrada**: Autpro (partner Autprod; su único cliente es Jemma's Hair Salón, en Caracas) pide dos cosas: que las horas se digan como en Venezuela, y revisar si el agente y otros servicios respetan la zona. El cliente le contó a Luis que «allá era un día y para el sistema ya era el siguiente». En un audio del 2-dic añadió: «si hoy reservas para mañana, ese recordatorio no se está enviando». Luis, 2026-12-03: «Lo de las notificaciones de recordatorio debemos poder configurarlo en el panel para que cada cliente coloque el tiempo que considera conveniente» y «abre la spec para que incluya la solución de raíz».

## Encabezado Auphere *(obligatorio)*

| Campo | Valor |
|---|---|
| **Superficie de confianza** | `0`: la API de la consola, el agente y el worker que ya existen. No se abre ninguna superficie. |
| **Garantías de aislamiento tocadas** | **5 (prompt aislado), rozada:** la frase del horario se compila en el prompt de cada negocio, y el formato de hora va en la hora de su turno, las dos a partir de **su** país y **su** zona; no hay formato global ni valor por defecto compartido que pueda llevar datos de otro. Se prueba como hoy: el prompt de A no contiene nada de B. **1 (RLS), rozada:** los ajustes nuevos de los recordatorios viven en la fila de ajustes de Reservas del negocio, y el formato elegido en la ficha del negocio; la RLS ya alcanza las dos por `tenant_id`. |
| **Nota de KB que la justifica** | `[[research/2026-12-03-horas-y-recordatorios-autpro]]` en `/Users/lmatos/Work/Auphere/nexus/` |
| **Qué se mide** | **Modelo:** en los negocios en 12 h, cada turno lleva una frase más sobre cómo decir la hora (decenas de tokens), y la evaluación suma casos de hora. Los negocios en 24 h no gastan nada nuevo. **Mensajes:** un segundo aviso por reserva cuando el negocio lo enciende; entra en el medidor de mensajes enviados del cliente como cualquier saliente, y fuera de la ventana de 24 h sale por plantilla de Meta, con su coste. Nada nuevo se cobra aparte. |

## Por qué

**Las horas.** En las 12 conversaciones reales de Jemma (18-nov a 2-dic), el agente dice siempre «a las 16:00». Una clienta tuvo que preguntar «¿Qué hora es esa?». Las clientas escriben «3 pm», «10 am» o «4:00 pm», y el equipo escribe «3:00pm» desde la consola, pero el agente vuelve a «15:00». No es un descuido de un prompt: la plataforma no tiene formato regional.
- El país del negocio solo fija la zona y la moneda.
- El idioma es «es» o «en», sin región.
- Todo se escribe en 24 h: la hora que recibe el agente, el horario del prompt, los avisos a clientas, los push al dueño y las pantallas.

**El «día siguiente».** Varias pantallas cuentan el día en UTC: Inicio y Consumo (en la app, en la consola lite y en la consola del partner) y la lista de espera de la app. En Caracas (UTC−4), desde las 8 p. m. todo lo de ese rato cae en «mañana».

Además, algunas herramientas del agente mezclan zonas:
- las reservas llegan con la hora local y, al lado, el instante UTC;
- el historial del cliente llega solo en UTC;
- un recordatorio programado con una hora sin zona se lee como UTC.

La zona vive en tres sitios (el negocio, la ficha y la política de consola), y no todos los cambios escriben en los tres.

**Los recordatorios.** En Servicios, el aviso automático va siempre 24 h antes (spec 043). Si la reserva se crea después de ese momento, no sale nada, y cada reserva recibe un solo aviso. Lo que se ve en las conversaciones:
- Una reserva hecha el 30-nov para el 1-dic no recibió aviso.
- Una clienta recibió la petición de confirmación 24 h antes, no recibió nada el mismo día y no fue.

El salón pide un aviso el mismo día, unas 6 h antes, que también pida confirmar: hoy lo hacen a mano. El 24-nov salieron dos peticiones iguales con dos minutos de diferencia: una manual anterior a la hora no frena la automática.

## Clarifications

### Session 2026-12-03

Decisiones de Luis:

- P: ¿Cómo se escribe la hora en Venezuela? → R: «3:00 p. m.». Al leer, flexible: «a las 3pm» también se reconoce.
- P: ¿De dónde sale el formato? → R: Del país del negocio.
- P: ¿Qué zona usan las pantallas? → R: La del negocio.
- P: ¿Quién decide cuándo salen los recordatorios? → R: Cada cliente, desde el panel, «el tiempo que considera conveniente».
- P: ¿Spec de parche o de raíz? → R: «Abre la spec para que incluya la solución de raíz».

Decisiones de Luis en la revisión de la spec (2026-12-03, por la tarde):

- P: ¿Qué países escriben en 12 h? → R: «Todos los que la usan». La lista sale de CLDR, la base de datos de formatos que usan los móviles y los navegadores: Estados Unidos, Canadá, México, Guatemala, El Salvador, Honduras, Nicaragua, Costa Rica, Panamá, Cuba, República Dominicana, Puerto Rico, Colombia, Venezuela, Ecuador, Perú, Bolivia, Chile, Argentina, Uruguay, Paraguay, Grecia y Chipre. Brasil, España y el resto de Europa siguen en 24 h. Los negocios que ya existen en esos países pasan a 12 h al desplegar.
- P: ¿Se puede ajustar el formato por negocio? → R: Sí, en la ficha: «Según el país» (por defecto), «12 h» o «24 h».
- P: ¿En qué franja no sale ningún aviso? → R: La elige cada cliente. Solo en Servicios, siempre activa (no se apaga), por defecto de 9:00 p. m. a 8:00 a. m. Aforo sigue avisando de noche.
- P: ¿El segundo aviso de los clientes que ya existen? → R: Nace apagado; cada cliente lo enciende (confirma lo propuesto).
- P: ¿Qué horas puede elegir el cliente? → R: El primero de 12 a 72 h y el segundo de 2 a 12 h, siempre más cerca que el primero (confirma lo propuesto).
- P: ¿Un aviso que llega tarde vale también en Aforo? → R: Sí: más de 15 minutos tarde no sale, en Servicios y en Aforo (confirma lo propuesto).
- P: ¿Cuándo frena una petición a mano al aviso automático? → R: Desde 2 h antes de su hora, o después, en Servicios y en Aforo (confirma lo propuesto).

Tomadas con criterio (informe del 2026-12-03), confirmadas al aprobar:

- P: ¿Una spec o dos? → R: Una, con los recordatorios dentro. El texto del aviso («hoy a las 4:00 p. m.») une las dos mitades, y un solo `tasks.md` evita dos planes. Esta spec **enmienda** la aclaración «¿Cuándo?» de la 043 y sus requisitos 2.5 y 7.1; la nota de enmienda va en la 043 en el mismo commit que la implementación.
- P: ¿Uno o dos avisos? → R: Dos, cada uno con su interruptor y su hora: el **primero**, por defecto 24 h antes; el **segundo**, por defecto 6 h antes. Es lo que el salón hace a mano, y cubre solo la reserva de «anoche para hoy».
- P: ¿Cuándo no sale un aviso? → R: Cuando falta menos de 1 h para la cita, o cuando caería dentro de la franja sin avisos del negocio. En ese caso sale al final de la franja, si para entonces falta 1 h o más; si no, no sale.
- P: ¿Quién gana si el prompt del partner pide otro formato? → R: La plataforma dice al agente el formato del negocio. La revisión del constructor marca como incoherencia la instrucción que imponga otro, igual que ya marca las horas que contradicen la ficha.

Aclaraciones de `/speckit-clarify`, resueltas con criterio y confirmadas al aprobar:

- P: Al desplegar, ¿qué pasa con las reservas que ya recibieron su aviso de hoy? → R: Ese aviso cuenta como su primer aviso, y no se vuelve a mandar. El despliegue no debe hacer salir ningún mensaje.
- P: ¿«Hoy» y «mañana» se calculan al preparar el aviso o al enviarlo? → R: Al enviarlo, en la zona del negocio. Un aviso preparado a las 11:59 p. m. y enviado a las 12:01 a. m. no puede decir «mañana» de la cita de hoy.
- P: ¿Quién puede cambiar las horas de los avisos? → R: Los mismos que hoy cambian los ajustes de Reservas, con los mismos permisos. No hay permiso nuevo.
- P: En las listas del panel de admin que mezclan negocios, ¿qué zona se muestra? → R: Esas listas se muestran en UTC, rotuladas. Lo que es de un solo negocio se muestra en la zona de ese negocio. Ordenar por hora con zonas mezcladas engañaría al operador.
- P: ¿Cómo se sabe por qué no salió un aviso? → R: Por el historial de la reserva, para el cliente, y por un evento en los logs con el negocio y el motivo, para Auphere. Así se diagnostica con Logs Insights, como el resto.

Precisiones de `/speckit-plan` (research D4 y D11), confirmadas al aprobar:

- P: ¿Dónde va la línea que dice al agente el formato? → R: En la hora del turno, que llega a cada agente en cada turno, incluidos los de instrucciones libres. Solo la reciben los negocios en 12 h; los de 24 h no cambian ni un byte (3.2).
- P: ¿Qué pasa con el interruptor «recordatorio» que ya existe? → R: Se queda: los dos interruptores de hoy deciden qué dice un aviso, y los dos avisos nuevos deciden cuándo. Así quien no recordaba a las confirmadas sigue sin hacerlo (5.2, 5.11).
- P: ¿Las citas antes de las 8:00 a. m. de los clientes que ya existen? → R: La franja les aplica: con la de por defecto, su aviso de 24 h sale a las 8:00 a. m. del día anterior, no a las 7:00. Es el único cambio de avisos que notan sin tocar nada.
- P: ¿Qué pasa con los avisos cuya hora ya pasó cuando el cliente enciende el segundo aviso, sube el primero de 24 a 72 h o mueve una reserva? → R: No salen. Un aviso solo sale en su hora o, como mucho, 15 minutos después, y nunca dentro de la franja; si no, el historial dice «llegó tarde». Una reserva movida cuenta como hecha en el momento de moverla. Así un cambio de ajustes no dispara una ráfaga de mensajes que se pagan (5.4, 5.14).

Precisiones tras la revisión de Luis, tomadas con criterio y confirmadas al aprobar:

- P: ¿Entre qué horas se mueve la franja sin avisos? → R: El inicio, entre las 6:00 p. m. y las 11:00 p. m.; el final, entre las 5:00 a. m. y las 11:00 a. m.; en horas en punto. Así la franja siempre cruza la medianoche y no puede tapar el día.
- P: Un negocio en Grecia o Chipre, en 12 h, ¿en qué idioma dice «p. m.»? → R: En el idioma del negocio en la plataforma (español o inglés), como el resto de sus textos.
- P: ¿Cambiar el formato en la ficha cambia el prompt? → R: Sí, como cambiar la zona: el horario del prompt se recompila sin versión nueva ni pasada de pruebas, y el agente usa el formato nuevo desde su siguiente turno.

## Escenarios de usuario y pruebas *(obligatorio)*

### Historia 1 — Las horas se dicen como en el país del negocio (Prioridad: P1)

Una clienta de Jemma pide cita «mañana a las 3pm». El agente contesta «mañana, viernes 4, a las 3:00 p. m.», y la confirmación y el recordatorio que llegan después dicen lo mismo. Si escribe «a las 15:00» o «a las 3 de la tarde», el agente entiende la misma hora.

**Por qué esta prioridad**: es lo que pidió el cliente y lo que hoy confunde a sus clientas.

**Prueba independiente**: con un negocio en Venezuela y otro en España, la misma reserva se dice «3:00 p. m.» en el primero y «15:00» en el segundo: en la hora del turno que recibe el agente, en el horario del prompt, en los avisos y en el push al dueño. La evaluación del agente incluye casos con «3pm», «3 de la tarde», «15:00» y «3:00 p. m.».

**Escenarios de aceptación**:

1. **Dado** un negocio en Venezuela, **cuando** el agente confirma una cita a las 15:00 locales, **entonces** la dice como «3:00 p. m.».
2. **Dado** el mismo negocio, **cuando** sale la petición de confirmación por plantilla, **entonces** la variable de la hora dice «el viernes 4 a las 3:00 p. m.».
3. **Dado** un negocio en España, **cuando** pasa lo mismo, **entonces** se dice «15:00», como hoy.
4. **Dado** que la clienta escribe «a las 3pm», **cuando** el agente busca disponibilidad, **entonces** busca a las 15:00 locales.
5. **Dado** un negocio en Argentina que eligió «24 h» en su ficha, **cuando** el agente confirma la misma cita, **entonces** dice «15:00».

---

### Historia 2 — Recordatorios a la hora que elige cada cliente (Prioridad: P1)

En los ajustes de Reservas, el salón elige cuándo sale cada aviso: el primero, 24 h antes; el segundo, el mismo día, 6 h antes. Una clienta reserva a las 9:00 p. m. para el día siguiente a las 4:00 p. m. No recibe el aviso de 24 h, porque ya pasó, pero a las 10:00 a. m. recibe «Te esperamos hoy a las 4:00 p. m. ¿Nos confirmas que vienes?».

**Por qué esta prioridad**: es la queja del audio, y ya costó una cita perdida.

**Prueba independiente**: con el reloj fijado, se crean reservas a distintas distancias de la cita y se comprueba qué avisos salen, a qué hora y con qué texto. No hace falta tocar el agente.

**Escenarios de aceptación**:

1. **Dado** el primer aviso a 24 h y el segundo a 6 h, **cuando** se reserva con 3 días de antelación, **entonces** salen los dos: el primero 24 h antes y el segundo 6 h antes.
2. **Dado** lo mismo, **cuando** se reserva la noche anterior, **entonces** sale solo el segundo.
3. **Dado** lo mismo, **cuando** se reserva 3 h antes, **entonces** no sale ninguno.
4. **Dado** una cita a las 11:00 a. m. con el segundo aviso a 6 h y la franja sin avisos por defecto (9:00 p. m. a 8:00 a. m.), **cuando** su hora caería a las 5:00 a. m., **entonces** no sale de noche: sale a las 8:00 a. m., porque aún faltan 3 h. Con la cita a las 8:30 a. m., a las 8:00 faltaría media hora, y no sale.
5. **Dado** que la clienta confirmó con el primer aviso, **cuando** toca el segundo, **entonces** es un recordatorio sin pregunta («Te esperamos hoy a las 4:00 p. m.»).
6. **Dado** que el equipo pidió confirmación a mano a las 10:58, **cuando** el aviso automático toca a las 11:00, **entonces** no sale.
7. **Dado** que el salón movió su franja sin avisos para que acabe a las 7:00 a. m., **cuando** el segundo aviso de una cita a las 9:00 a. m. caería a las 3:00 a. m., **entonces** sale a las 7:00 a. m.

---

### Historia 3 — Las pantallas cuentan el día del negocio (Prioridad: P2)

A las 9:30 p. m. en Caracas, la dueña abre Inicio y Consumo en la app y en la consola. Ve lo de hoy como de hoy, y la lista de espera dice «hoy, 9:15 p. m.», no «mañana, 01:15».

**Por qué esta prioridad**: es el «allá era un día y para el sistema el siguiente». Va después de las dos primeras porque no cambia lo que recibe el cliente final.

**Prueba independiente**: con el reloj a las 21:30 de Caracas (01:30 UTC del día siguiente), cada pantalla con días o fechas muestra el día de Caracas; y lo mismo con un navegador en otra zona.

**Escenarios de aceptación**:

1. **Dado** un consumo a las 9:00 p. m. de Caracas, **cuando** se abre Consumo, **entonces** cuenta en ese día y no en el siguiente.
2. **Dado** un navegador en Madrid, **cuando** el partner mira la Bandeja o el consumo de un cliente de Caracas, **entonces** las horas son las de Caracas y lo dice.
3. **Dado** la lista de espera de la app, **cuando** alguien entró a las 9:15 p. m., **entonces** pone «hoy, 9:15 p. m.».

---

### Historia 4 — Una sola zona por negocio (Prioridad: P3)

El operador o el partner cambia la zona de un negocio desde cualquier sitio, y todo lo que la usa ve la nueva: el agente, Reservas, la ficha y las pantallas.

**Por qué esta prioridad**: hoy no falla en Jemma, pero el mismo hueco hizo nacer las horas en UTC.

**Prueba independiente**: se cambia la zona desde cada sitio que la cambia y se comprueba que el negocio, la ficha y el prompt compilado dicen la misma.

**Escenarios de aceptación**:

1. **Dado** un cambio de zona desde el panel de admin, **cuando** termina, **entonces** la ficha y el prompt activo tienen la zona nueva.
2. **Dado** un negocio sin horario en la ficha, **cuando** el agente recibe el bloque de reservas, **entonces** usa la zona del negocio, no UTC.

---

### Casos límite

- **Negocio sin país**: sigue en 24 h, como hoy, salvo que elija otro formato en la ficha; la ficha muestra en qué formato se dicen sus horas.
- **Negocio que cambia de país**: si su ficha dice «Según el país», el formato cambia con el país; si eligió uno, se queda con el suyo.
- **Mediodía y medianoche**: «12:00 p. m.» es mediodía y «12:00 a. m.» es medianoche. Un horario que cierra a medianoche no se dice «0:00».
- **Cambio de hora** (zonas con horario de verano): un aviso a «N h antes» cuenta horas reales; el texto dice la hora local de la cita en esa fecha.
- **Reserva movida**: los avisos se recalculan desde la hora nueva. Un aviso que ya salió para la hora vieja no cuenta para la nueva. Excepción aceptada: si la reserva ya tenía su aviso antes del despliegue y se mueve después, no recibe un primer aviso nuevo; sí el segundo, si está encendido.
- **Cita temprano, poco después del final de la franja**: el segundo aviso no sale de madrugada; si no cabe, no sale. El primero, si está encendido, ya avisó.
- **Primer aviso movido al final de la franja**: si así saldría después del segundo o a menos de 2 h de él, sale solo el segundo, para que la clienta no reciba dos seguidos.
- **El cliente cambia la franja con un aviso esperando**: si adelanta el final y la nueva hora del aviso ya pasó hace más de 15 minutos, ese aviso no sale y el historial dice que llegó tarde, como al encender un aviso (5.14). Si la alarga, el aviso se mueve al nuevo final.
- **Plantilla de Meta**: solo cambia el texto de la variable de la hora. Si Meta rechazara un envío por el formato, el historial de la reserva lo dice, como hoy.
- **Inglés**: un negocio con 12 h e idioma inglés escribe «3:00 PM».
- **Grecia y Chipre**: en 12 h por su país, pero escriben en el idioma del negocio en la plataforma («3:00 p. m.» o «3:00 PM»).
- **Sin Reservas**: un negocio sin el módulo no ve los ajustes de avisos (constitución §V), pero el formato de hora le aplica igual en el agente y las pantallas.

## Requisitos *(obligatorio)*

### Requisito 1 — Un formato de hora por país, ajustable en la ficha

**Historia de usuario:** Como cliente de Auphere, quiero que mis horas se escriban como se escriben en mi país, para que mis clientas no tengan que traducirlas.

#### Criterios de aceptación

1. El sistema DEBE decidir el formato de hora por defecto de un negocio por su país, con una sola tabla para toda la plataforma: 12 h para los países que lo usan según CLDR (Estados Unidos, Canadá, México, Guatemala, El Salvador, Honduras, Nicaragua, Costa Rica, Panamá, Cuba, República Dominicana, Puerto Rico, Colombia, Venezuela, Ecuador, Perú, Bolivia, Chile, Argentina, Uruguay, Paraguay, Grecia y Chipre); 24 h para el resto y para un negocio sin país. Añadir o quitar un país NO DEBE exigir más cambio que su línea en la tabla.
2. WHERE el formato es de 12 h EL sistema DEBE escribir «3:00 p. m.», «9:30 a. m.» y «12:00 p. m.» en español, y «3:00 PM» en inglés; los rangos DEBEN decirse «de 9:00 a. m. a 5:30 p. m.».
3. WHERE el formato es de 24 h EL sistema DEBE seguir escribiendo «15:00», como hoy.
4. El sistema DEBE usar ese mismo formato en el agente, los avisos al cliente final, los push al dueño, los correos con horas de un negocio y las pantallas de la consola, la app y el panel. NO DEBE haber una segunda regla de formato en ninguna de esas superficies.
5. La ficha del negocio DEBE mostrar en qué formato se dicen sus horas, con un ejemplo, junto al país y la zona, y DEBE dejar elegir «Según el país» (por defecto), «12 h» o «24 h», con los mismos permisos que hoy editan la ficha.
6. WHERE el negocio eligió «12 h» o «24 h» en su ficha EL sistema DEBE usar ese formato en todas las superficies del criterio 4, por encima del de su país.
7. WHEN cambia el formato elegido o el país de un negocio THEN el agente DEBE usar el formato nuevo desde su siguiente turno, y el horario de su prompt DEBE compilarse de nuevo, sin versión nueva ni pasada de pruebas.

### Requisito 2 — Leer la hora en cualquier forma

**Historia de usuario:** Como clienta, quiero escribir la hora como me salga, para no tener que adaptarme al sistema.

#### Criterios de aceptación

1. WHEN una persona escribe «3pm», «3 pm», «3:00 p. m.», «3 de la tarde» o «15:00» THEN el agente DEBE entender las 15:00 locales del negocio. La evaluación del agente DEBE tener un caso de cada forma.
2. WHERE la consola o la app dejan escribir una hora a mano EL campo DEBE aceptar esas mismas formas y mostrarla después en el formato del negocio.
3. WHEN una hora escrita no dice mañana o tarde («a las 3») THEN el agente DEBE quedarse con la lectura que cae dentro del horario del negocio. IF las dos lecturas caben en el horario THEN DEBE preguntar, y NO DEBE elegir una.

### Requisito 3 — Lo que recibe el agente, en la hora y la zona del negocio

**Historia de usuario:** Como agente, quiero recibir cada hora como la debo decir, para no tener que convertir nada.

#### Criterios de aceptación

1. La hora del turno, el horario del negocio en el prompt y el bloque «abierto o cerrado ahora» DEBEN ir en la zona y el formato del negocio, con el día de la semana en el idioma del negocio.
2. WHERE el formato es de 12 h EL agente DEBE recibir en cada turno una línea de la plataforma que dice cómo se escriben las horas en ese negocio, con un ejemplo. Un negocio en 24 h NO DEBE recibir ninguna línea nueva.
3. Toda herramienta que devuelva una hora o una fecha (reservas, historial del cliente, recordatorios programados, notas de herramientas ya usadas) DEBE darla en la zona del negocio, acompañada del texto con el que se dice en su formato. NO DEBE darle al modelo el instante UTC al lado. Los argumentos que reciben las herramientas no cambian.
4. WHEN una herramienta recibe una hora sin zona THEN DEBE leerla en la zona del negocio, nunca como UTC.
5. Toda herramienta que interprete «hoy», «mañana» o un día DEBE cortar el día en la zona del negocio.
6. IF las instrucciones que escribe el partner imponen un formato de hora distinto del de su negocio THEN la revisión del constructor DEBE marcarlo como incoherencia, con la frase y el formato que aplica.

### Requisito 4 — Avisos que dicen «hoy» y «mañana»

**Historia de usuario:** Como clienta, quiero que el aviso me diga cuándo es mi cita como lo diría una persona, para entenderlo a la primera.

#### Criterios de aceptación

1. Los avisos automáticos de Reservas (confirmación, petición de confirmación, recordatorio, cambio, cancelación y ofertas de la lista de espera) DEBEN escribir la hora en el formato del negocio.
2. WHEN la cita es el mismo día del aviso THEN el texto DEBE decir «hoy a las 4:00 p. m.»; WHEN es al día siguiente, «mañana a las…»; en otro caso, «el viernes 4 a las…». El día del aviso DEBE ser el del momento de enviarlo, en la zona del negocio, y no el de cuando se preparó.
3. El cambio DEBE caber en la variable de hora de las plantillas aprobadas, sin plantillas nuevas.
4. Los ejemplos que se mandan a Meta con una plantilla nueva DEBEN usar el formato del negocio que la crea.

### Requisito 5 — Recordatorios configurables por cliente (enmienda a la 043)

**Historia de usuario:** Como cliente con Reservas en Servicios, quiero elegir cuándo se recuerda la cita y se pide confirmación, para que nadie se quede sin aviso por haber reservado tarde.

#### Criterios de aceptación

1. En los ajustes de Reservas de la consola y de la app, con los mismos permisos que hoy cambian esos ajustes, el negocio en Servicios DEBE poder encender o apagar dos avisos y elegir cuántas horas antes de la cita sale cada uno:
   - el **primero**, de 12 a 72 h (por defecto 24 h);
   - el **segundo**, de 2 a 12 h (por defecto 6 h).

   IF el segundo no es menor que el primero THEN el ajuste DEBE rechazarse y decir por qué.

   En los mismos ajustes, el negocio DEBE poder mover su **franja sin avisos** (criterio 6): el inicio, entre las 6:00 p. m. y las 11:00 p. m.; el final, entre las 5:00 a. m. y las 11:00 a. m.; en horas en punto. La franja NO DEBE poder apagarse.
2. Los interruptores «pedir confirmación» y «recordatorio» DEBEN seguir existiendo y decidir qué dice cada aviso, como hoy:
   - Con «pedir confirmación» encendido, un aviso a una reserva pendiente DEBE pedir confirmación.
   - A una reserva confirmada, o a una pendiente con «pedir confirmación» apagado, DEBE ser un recordatorio sin pregunta, si «recordatorio» está encendido.
   - Con los dos apagados, NO DEBE salir ningún aviso, aunque los avisos estén encendidos.
3. WHEN un aviso toca THEN DEBE salir una sola vez por reserva y por aviso. Los dos avisos DEBEN contarse por separado.
4. IF la reserva se creó o se movió después de la hora de un aviso THEN ese aviso NO DEBE salir; el siguiente sí, si le toca.
5. IF a la cita le falta menos de 1 h cuando un aviso toca THEN ese aviso NO DEBE salir.
6. IF un aviso cae dentro de la franja sin avisos del negocio (por defecto, de 9:00 p. m. a 8:00 a. m.) THEN DEBE salir al final de la franja, si para entonces falta 1 h o más para la cita. Si no, NO DEBE salir. Ningún aviso DEBE salir dentro de la franja, aunque llegue tarde.
7. IF el primer aviso, movido al final de la franja, saldría después del segundo o a menos de 2 h de él THEN NO DEBE salir; sale solo el segundo.
8. IF el equipo pidió confirmación a mano desde 2 h antes de la hora del aviso, o después, THEN el aviso automático NO DEBE salir. Esto vale en Servicios y en Aforo.
9. WHEN una reserva cambia de hora THEN sus avisos DEBEN calcularse desde la hora nueva.
10. El historial de la reserva DEBE decir qué aviso salió y cuándo, o por qué no salió (hecha o movida después, menos de 1 h, en la franja sin hueco, pegado al segundo, ya avisada a mano, llegó tarde). Cada aviso que no sale DEBE dejar además un evento en los logs con el negocio, la reserva y el motivo.
11. Los clientes que ya existen DEBEN conservar lo que tienen: el primer aviso, 24 h antes, con su interruptor actual, y el segundo apagado. Los nuevos DEBEN nacer con los dos encendidos. Todos DEBEN nacer con la franja sin avisos de 9:00 p. m. a 8:00 a. m.
12. WHEN se despliega este cambio THEN un aviso automático que ya salió para una reserva DEBE contar como su primer aviso. El despliegue NO DEBE hacer salir ningún mensaje por sí mismo.
13. Fuera de los criterios 8 y 14, el modo Aforo NO DEBE cambiar: conserva sus opciones de confirmación y «liberar si no confirman».
14. IF un aviso no ha salido 15 minutos después de su hora (porque se encendió o se cambiaron sus horas después, o el sistema estuvo parado) THEN NO DEBE salir, y el historial DEBE decir por qué. Encender un aviso o ampliar sus horas NO DEBE hacer salir de golpe los avisos cuya hora ya pasó.

### Requisito 6 — Las pantallas en el día y la hora del negocio

**Historia de usuario:** Como dueña o partner, quiero ver el día del negocio en cada pantalla, para que lo de esta noche no aparezca como de mañana.

#### Criterios de aceptación

1. Toda pantalla que agrupe o filtre por día, semana o mes DEBE cortar en la zona del negocio: Inicio y Consumo de la app y de la consola, el consumo del cliente en la consola del partner y la semana de mejoras. Lo que es del partner y no de un negocio (el presupuesto de pruebas, que suma todos sus clientes) DEBE mostrarse en UTC, rotulado, sin moverse de día en el navegador.
2. Toda hora de la consola, la app y el panel que pertenezca a un negocio (Bandeja, conversaciones, auditoría, reservas, lista de espera) DEBE mostrarse en la zona del negocio y no en la del navegador. Las listas del panel de admin que mezclan negocios DEBEN mostrarse en UTC, rotuladas.
3. IF quien mira está en otra zona THEN la pantalla DEBE decir de qué zona es la hora.
4. WHEN una pantalla se pinta en el servidor THEN DEBE pintar ya la hora del negocio. NO DEBE haber un primer pintado en UTC que después se corrige.
5. IF una pantalla no recibe la zona del negocio THEN DEBE decir que no la sabe. NO DEBE suponer una zona fija.
6. Los correos con fecha u hora de un negocio (caducidad de una invitación) DEBEN darla en su zona y su formato.

### Requisito 7 — Una sola zona por negocio

**Historia de usuario:** Como operador, quiero cambiar la zona en un sitio y que llegue a todo, para no tener tres verdades.

#### Criterios de aceptación

1. WHEN la zona de un negocio cambia desde cualquier sitio (panel, consola del partner, ficha) THEN DEBE cambiar en el negocio y en la ficha en la misma operación, y DEBE compilarse de nuevo el prompt activo de sus agentes.
2. Lo que hoy cae en UTC cuando falta una zona (la política de reservas del agente sin horario en la ficha) DEBE usar la zona del negocio.
3. Una prueba DEBE fallar si aparece un nuevo sitio que escriba la zona en un solo lugar.

### Entidades clave

- **Ajustes de Reservas del negocio** (ya existen; un negocio, una fila): suman, para Servicios:
  - el primer aviso, con su interruptor y sus horas;
  - el segundo aviso, con su interruptor y sus horas;
  - el inicio y el final de la franja sin avisos.

  Pertenecen al negocio por `tenant_id`, y la RLS los alcanza como hoy.
- **Aviso automático de una reserva** (ya existe, en la cola de avisos): pasa a distinguir primer y segundo aviso, cada uno con su clave de una sola vez.
- **Formato por país** (un dato más en la tabla de países de la plataforma, junto a la zona, la moneda y el idioma): 12 h o 24 h. No pertenece a ningún tenant y no lleva datos de clientes.
- **Formato elegido en la ficha** (un dato más de la ficha del negocio): vacío («Según el país»), 12 h o 24 h. Pertenece al negocio por `tenant_id`, y la RLS lo alcanza como al resto de la ficha.

## Criterios de éxito *(obligatorio)*

- **CE-001**: En las conversaciones de Jemma de las dos semanas siguientes al despliegue, ninguna hora dicha por el agente ni por un aviso sale en 24 h. Ninguna clienta vuelve a preguntar qué hora es.
- **CE-002**: En los negocios con el segundo aviso encendido, una reserva hecha la noche anterior para el día siguiente lo recibe en el 100 % de los casos en que su hora cae fuera de la franja sin avisos o, movida al final de la franja, aún deja 1 h o más.
- **CE-003**: En Servicios, ningún aviso automático a una clienta sale dentro de la franja sin avisos del negocio.
- **CE-004**: Entre las 8:00 p. m. y la medianoche del negocio, todas las pantallas con días muestran el día del negocio, también vistas desde un navegador en otra zona.
- **CE-005**: Un cliente cambia cuándo salen sus avisos desde la consola o la app en menos de un minuto, sin pedírselo a Auphere.
- **CE-006**: No llegan peticiones de confirmación duplicadas a una misma reserva por una petición manual y una automática seguidas.

## Fuera de alcance

- **Formato de fecha** (dd/mm frente a mm/dd): hoy ya se escribe la fecha a la manera hispana, y nadie se ha quejado.
- **Idiomas con región** más allá de «es» y «en»: el formato sale del país, no del idioma.
- **Aforo**: ya tiene sus opciones de confirmación; no se tocan.
- **Las líneas que escribió el partner en el prompt de Jemma**: son suyas y se cambian desde la consola, como cualquier versión. Esta spec hace que la plataforma diga el formato y que la revisión marque la contradicción.
- **Bajar la hora del turno al final del prompt para aprovechar la caché**: es otro problema (coste), con su propia medición. Esta spec cambia el formato de esa línea, no su sitio.
- **Calendario de Google**: escribe instantes con zona y funciona bien.
- **El correo de cambio de contraseña**: es de una persona, no de un negocio. Sigue diciendo la hora en UTC, rotulada.
- **El compañero de consola del partner**: habla con una persona del partner, en su zona, y la persona no tiene país. Sigue en 24 h.
- **La franja sin avisos en Aforo**: un restaurante avisa 3 h antes de una cena a las 11:00 p. m. Aforo no cambia salvo la petición a mano (5.8) y los avisos que llegan tarde (5.14).
- **Apagar la franja sin avisos**: se mueve, pero no se apaga (Luis, 2026-12-03).

## Supuestos

- El país de la ficha está bien puesto en los negocios de los países en 12 h. Si falta, el negocio sigue en 24 h y la ficha lo muestra.
- Los negocios que ya existen en los países en 12 h pasan a 12 h al desplegar, sin pedirlo (Luis, 2026-12-03). Antes de desplegar se listan y se avisa a sus partners; quien prefiera 24 h lo elige en la ficha.
- El modelo ya entiende «3pm» y «3 de la tarde» (se ve en las conversaciones de Jemma). Los casos de evaluación lo fijan para que no se pierda.
- Cambiar el texto de la variable de hora de una plantilla aprobada no obliga a Meta a revisarla de nuevo. Se confirma con el primer envío; si Meta lo rechazara, el historial lo dice y se reabre.
- La app y la consola reciben la zona del negocio en todo lo que pintan; donde no la reciben, la API la añade.
- Que los clientes que ya existen conserven su comportamiento lo decide esta spec. Un cliente que quiera el segundo aviso lo enciende él.
