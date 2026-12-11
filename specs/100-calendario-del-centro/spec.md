# Especificación: el calendario del centro, y los calendarios dentro de Reservas

**Rama**: `100-calendario-del-centro` (sale de `develop` en `5bb7db55`) · **Creada**: 2026-12-09 · **Estado**: Borrador. Las cuatro decisiones de Luis están en «Clarificaciones». Lo que se decidió sin él está en «Decisiones tomadas sin Luis».

**Entrada**: Luis, el 2026-12-09, sobre la sección «Calendarios de Google» de Negocio en la consola del partner (spec 097): «Esta sección debe ir dentro del grupo de bookings/reservas. Adicionalmente agreguemos la opción dentro de bookings la opción de conectar un calendario del centro, es decir un calendario centralizado donde todas las reservas se vean en un solo calendario, ese calendario del negocio será uno solo y podrá tener las reservas de todos los profesionales que tenga su negocio».

## Encabezado Auphere *(obligatorio)*

| Campo | Valor |
|---|---|
| **Superficie de confianza** | `1`, la misma página pública de las specs 040, 085 y 097 (`/connect/calendar`). La abre alguien sin cuenta, el dueño del negocio o quien él diga. La autoriza un token de un solo uso que caduca y se puede anular. La API solo la atiende con la credencial de servicio de la consola. No se abre una superficie nueva: el enlace de la 097 gana un destino, el calendario del centro. Lo demás es la API de la consola (`0`). |
| **Garantías de aislamiento tocadas** | **1 (RLS).** La conexión del calendario del centro y la referencia de cada evento suyo son del cliente, bajo su RLS, y la referencia a la reserva es compuesta (cliente, reserva). El enlace del centro queda atado a un cliente. El token de un cliente no toca a otro. Las rutas nuevas del partner sacan el cliente de su referencia, por la membresía del partner, y entran en el barrido de `test_console_scope.py`. Cada garantía lleva su prueba en `tests/isolation/`. |
| **Nota de KB que la justifica** | `[[research/2026-12-09-calendario-del-centro]]` en `/Users/lmatos/Work/Auphere/nexus/` |
| **Qué se mide** | **Nada nuevo.** Escribir en Google no se cobra al cliente, como hoy los calendarios de los profesionales. |

## Clarificaciones

### Sesión 2026-12-09 (Luis)

- P: ¿Dónde van los calendarios de los profesionales en Negocio? → R: **Dentro de Reservas**, no en Equipo (requisito 1).
- P: ¿Qué se ve en cada cita del calendario del centro? → R: **Profesional, servicio y nombre del cliente.** Sin teléfono ni notas (requisito 2). Los calendarios de los profesionales siguen recibiendo solo «Ocupado».
- P: Si alguien apunta a mano una cita en ese Google, ¿bloquea horas en Reservas? → R: **No, solo refleja.** Es un espejo de Reservas (requisito 3.5).
- P: ¿También en modo aforo (restaurantes, bares, clases), que no tiene profesionales? → R: **Sí, en los dos modos** (requisito 2.3).
- P: ¿Quién puede conectarlo? → R: **El partner, con el enlace de un solo uso, o el cliente desde su consola**, como los calendarios de los profesionales (requisito 4).
  - **Riesgo aceptado:** quien abra el enlace podría conectar una cuenta de Google que no es del negocio y ver en ella los nombres de los clientes. Lo frenan en parte tres cosas: la página pide la cuenta del negocio, la fila enseña qué cuenta entró, y la auditoría dice quién pidió el enlace y qué cuenta lo usó.

## Por qué

- **El dueño y la recepción viven en Google.** La agenda de Auphere ya enseña todo el negocio, pero quien organiza el día lo mira en su calendario. Con un calendario por profesional tendría que superponer varios, y cada uno solo dice «Ocupado».
- **En aforo no hay ningún calendario.** Un restaurante no tiene profesionales, así que hoy ninguna reserva suya llega a Google.
- **Nada lo hace hoy.** El «Google del negocio» de la spec 023 solo se lee, para bloquear a quien aún no conectó el suyo, y nunca se escribe en él (043, 12.13). Y cada reserva guarda una sola referencia de evento: la del calendario de su profesional.
- **Los calendarios están en el sitio equivocado.** En Negocio cuelgan de Equipo. Son de Reservas: sin Reservas no hay nada que escribir. Y el calendario del centro, que no es de nadie del equipo, no cabe en Equipo.

## Escenarios de usuario y pruebas *(obligatorio)*

### Historia 1 — Los calendarios, dentro de Reservas (Prioridad: P1)

El partner abre Negocio de un cliente en modo servicios. Equipo enseña el equipo y su horario. Los calendarios de Google de cada profesional están ahora en Reservas, al final, con las mismas filas y los mismos botones que tenían en Equipo.

**Por qué esta prioridad**: es lo que Luis pidió primero, es solo de pantalla y sale antes que lo demás.

**Prueba independiente**: con un cliente en modo servicios y dos profesionales, el partner ve los calendarios en Reservas y no en Equipo. «Enviar enlace», «Anular», «Desconectar» y «Comprobar» funcionan como antes.

**Escenarios de aceptación**:

1. **Dado** un cliente en modo servicios con equipo, **cuando** el partner abre Negocio, **entonces** Reservas enseña «Calendarios de Google» con una fila por profesional, y Equipo no enseña calendarios.
2. **Dado** un cliente en modo servicios sin equipo, **cuando** el partner abre Reservas, **entonces** el bloque de calendarios dice que primero hay que añadir a alguien al equipo y lleva a Equipo.
3. **Dado** un analista del partner, **cuando** abre Reservas, **entonces** ve los calendarios sin botones.

---

### Historia 2 — Todas las citas del negocio en un calendario (Prioridad: P2)

En Reservas, el bloque de calendarios empieza por el **calendario del centro**. El partner pulsa «Enviar enlace» y se lo manda al dueño. El dueño lo abre, entra con la cuenta de Google del negocio y elige un calendario. A los pocos minutos, cada cita por venir está en ese calendario: «Corte de pelo · Ana (con Marta)». Cuando una cita se mueve, cambia o se cancela, el calendario lo refleja.

**Por qué esta prioridad**: es la funcionalidad nueva. Depende de que el bloque esté en Reservas (historia 1).

**Prueba independiente**: con un cliente en modo servicios y tres citas futuras de dos profesionales, se conecta el calendario del centro por el enlace. Las tres citas salen en él con profesional, servicio y cliente, y los calendarios de los profesionales siguen diciendo solo «Ocupado».

**Escenarios de aceptación**:

1. **Dado** un cliente con Reservas encendido sin calendario del centro, **cuando** el partner pide el enlace, **entonces** lo ve una vez, con «Copiar» y la fecha en que caduca.
2. **Dado** un enlace vivo del centro, **cuando** el dueño lo abre, **entonces** la página dice el nombre del negocio, que ahí se verán todas las reservas con el nombre de cada cliente, que use la cuenta del negocio y cuándo caduca.
3. **Dado** el dueño que autorizó su Google, **cuando** elige un calendario, **entonces** el enlace queda usado y la fila del partner dice «Conectado» con la cuenta que entró.
4. **Dado** un calendario del centro conectado, **cuando** el agente da una cita, **entonces** aparece en ese calendario con servicio, cliente y profesional.
5. **Dado** una cita en el calendario del centro, **cuando** se cambia de profesional o de hora, **entonces** el evento dice el profesional nuevo y está a la hora nueva, sin duplicados.
6. **Dado** una cita en el calendario del centro, **cuando** se cancela, **entonces** su evento desaparece.
7. **Dado** un evento que alguien apuntó a mano en el calendario del centro, **cuando** el agente busca huecos a esa hora, **entonces** los ofrece igual.

---

### Historia 3 — El calendario del centro en aforo (Prioridad: P3)

Un restaurante en modo aforo no tiene profesionales. En Reservas, el bloque de calendarios solo tiene el calendario del centro. Conectado, cada reserva sale con el número de personas y el nombre del cliente.

**Por qué esta prioridad**: en aforo es el único calendario posible, pero las reservas no tienen profesional y necesitan su propio camino.

**Prueba independiente**: con un cliente en modo aforo y dos reservas futuras, se conecta el calendario del centro. Las dos salen con personas y nombre.

**Escenarios de aceptación**:

1. **Dado** un cliente en modo aforo, **cuando** el partner abre Reservas, **entonces** el bloque de calendarios enseña solo el calendario del centro.
2. **Dado** un calendario del centro conectado en aforo, **cuando** se crea una reserva para 4, **entonces** sale como «4 personas · Ana».
3. **Dado** un cliente con calendario del centro, **cuando** cambia de servicios a aforo, **entonces** el calendario del centro sigue conectado, y los de los profesionales se desconectan como hoy.

---

### Casos límite

- **La cuenta de Google es la misma que la de un profesional** (el dueño también atiende): se puede, pero el calendario del centro no puede ser el de ningún profesional, ni al revés. El calendario ocupado se ve sin poder elegirse, con quién lo usa.
- **El dueño autoriza y se va sin elegir calendario:** la fila dice «Elegir calendario». Elige el dueño en su página, mientras el enlace viva, o el cliente desde su consola. El partner no elige (097, 11.3).
- **Ya hay un calendario del centro que funciona y se pide el enlace:** no se crea. Primero hay que desconectar, como con los profesionales (097, 7.4).
- **La conexión se rompe** (permiso quitado, cuenta cerrada): la fila dice «Permiso perdido» y se deja de escribir. Los calendarios de los profesionales no lo notan. Al volver a conectar se conserva el calendario y se escribe lo que falte.
- **El calendario elegido se borra en Google o deja de poder escribirse:** la fila lo dice y pide elegir otro.
- **Alguien borra o mueve a mano un evento nuestro:** la pasada siguiente lo vuelve a poner a la hora de la reserva. La reserva no se mueve.
- **Alguien cambia a mano el título de un evento nuestro:** se queda así hasta que cambie la reserva.
- **Una reserva sin nombre de cliente** (una cita apuntada sin nombre): el título lleva lo demás, sin el hueco del nombre.
- **El cliente tiene el «Google del negocio» antiguo (spec 023) en la misma cuenta:** son conexiones distintas. La antigua sigue solo leyendo y no cuenta como ocupado nada del calendario del centro.
- **Se apaga Reservas con el calendario del centro conectado:** sigue escribiendo, porque las reservas por venir y sus avisos siguen vivos (043, 12.15). La sección no sale en Negocio hasta que Reservas se encienda.
- **Se borra el cliente:** su conexión del centro se revoca al confirmarse el borrado, como las de los profesionales.
- **El proveedor de calendarios no está configurado o no responde:** pedir el enlace funciona. Al pulsar «Conectar con Google», la página dice que no está disponible y el enlace sigue sin usar (097).
- **Capacidad no disponible** (constitución §V): un rol sin permiso de escritura ve la fila sin botones. Con Reservas apagado el bloque no sale, y el aviso de la 097 dice dónde se enciende.

## Requisitos *(obligatorio)*

### Requisito 1 — Los calendarios, dentro de Reservas

**Historia de usuario:** Como partner, quiero los calendarios de Google en la sección Reservas de Negocio, para encontrarlos con el resto de lo que hace que el negocio reserve.

#### Criterios de aceptación

1. WHERE el cliente tiene Reservas encendido, la sección Reservas de Negocio en la consola del partner DEBE terminar con el bloque «Calendarios de Google», y la sección Equipo NO DEBE enseñar calendarios.
2. El bloque DEBE empezar por la fila del calendario del centro, en los dos modos. WHERE el cliente está en modo servicios, DEBE seguir con una fila por profesional, con los mismos estados y las mismas acciones de hoy (097, requisitos 7 a 9). WHERE está en modo aforo, DEBE tener solo la fila del centro.
3. IF el cliente está en modo servicios y no tiene equipo THEN la parte de los profesionales DEBE decir que primero hay que añadir a alguien al equipo, y DEBE llevar a Equipo.
4. Quien solo lee Negocio (analista) DEBE ver el bloque entero sin controles para cambiarlo, y la API DEBE responder 403 a sus escrituras.
5. En la consola del cliente, Ajustes de Reservas DEBE enseñar la fila del calendario del centro en los dos modos. Los calendarios de los profesionales siguen donde están, junto al equipo.

### Requisito 2 — Qué lleva el calendario del centro

**Historia de usuario:** Como dueño, quiero ver en un solo calendario de Google cada cita del negocio, con quién la hace y para quién, para organizar el día sin abrir Auphere.

#### Criterios de aceptación

1. WHILE el calendario del centro está conectado, el sistema DEBE tener en él un evento por cada reserva viva (pendiente o confirmada) de los próximos 60 días, de cualquier profesional, en cualquier modo, sea cual sea su origen (agente, consola o app).
2. WHERE el cliente está en modo servicios, el título DEBE ser «‹servicio› · ‹cliente› (con ‹profesional›)». IF la reserva no tiene nombre de cliente THEN DEBE ser «‹servicio› (con ‹profesional›)».
3. WHERE el cliente está en modo aforo, el título DEBE ser «‹N› personas · ‹cliente›» («1 persona» si es una). IF no tiene nombre THEN DEBE ser «‹N› personas».
4. IF la reserva está pendiente de confirmar THEN el título DEBE empezar por «Por confirmar · ».
5. El evento DEBE ir de la hora de inicio a la de fin de la reserva, en la zona horaria del negocio. El título DEBE ir en español.
6. El evento NO DEBE llevar teléfono, correo, notas del cliente ni asistentes, y NO DEBE hacer que Google avise a nadie.
7. La descripción DEBE llevar solo la marca del centro, `auphere:centro:<id de la reserva>`, distinta de la de los profesionales.
8. Los calendarios de los profesionales DEBEN seguir recibiendo solo «Ocupado», sin cliente ni servicio (043, 10.3).

### Requisito 3 — Al día con Reservas

**Historia de usuario:** Como dueño, quiero que el calendario del centro diga siempre lo mismo que Reservas, para fiarme de él.

#### Criterios de aceptación

1. WHEN una reserva viva cambia de servicio, de profesional, de nombre de cliente, de número de personas o pasa de pendiente a confirmada THEN la pasada siguiente DEBE dejar su evento con el título nuevo.
2. WHEN una reserva se mueve de hora o de día THEN su evento DEBE quedar a la hora nueva, y NO DEBE quedar un evento a la hora vieja.
3. WHEN una reserva se cancela o se marca como no presentada THEN la pasada siguiente DEBE borrar su evento.
4. IF el evento de una reserva viva ya no está en el calendario, o está a otra hora THEN la pasada siguiente DEBE volver a ponerlo a la hora de la reserva (043, 13.2 y 13.3). La reserva NO DEBE moverse, y NO DEBEN acumularse eventos.
5. Un evento del calendario del centro que no es nuestro NO DEBE contar como ocupado, NO DEBE cambiar los huecos ni marcar choques, y su título NO DEBE leerse ni guardarse.
6. Lo nuestro DEBE reconocerse por la referencia que guardamos y, si se perdió, por la marca del centro de una reserva de este cliente. IF es de una reserva viva sin evento THEN DEBE adoptarse. IF es de una reserva cancelada, no presentada o que no existe THEN DEBE borrarse. El de una reserva con «Llegó» o «Hecha» se queda, como el de una pasada (decisión del 2026-12-09, en «Decisiones tomadas sin Luis»).
7. Un título cambiado a mano NO DEBE vigilarse: vuelve a escribirse cuando cambie la reserva.
8. El calendario del centro DEBE ir en la misma pasada y el mismo ciclo que los de los profesionales. Lo que falle en él NO DEBE retrasar ni romper los calendarios de los profesionales, ni a otros clientes. La pasada NO DEBE escribir en las reservas dentro de su propia transacción (043, 12.18).

### Requisito 4 — Conectarlo: el enlace y la consola

**Historia de usuario:** Como partner, quiero mandar al dueño un enlace que le sirva días después, para que conecte el calendario del negocio sin que yo tenga su contraseña.

#### Criterios de aceptación

1. WHEN el partner o el cliente pide el enlace del calendario del centro THEN el sistema DEBE crear un enlace propio, atado a ese cliente, que sirve una vez, caduca a los 7 días y se puede anular. DEBE guardar solo una huella del token y DEBE enseñar el enlace una sola vez, a quien lo pidió (097, 7.1).
2. Cada cliente DEBE tener como mucho un enlace vivo del centro. WHEN se pide otro THEN el anterior DEBE dejar de servir.
3. La fila DEBE decir «Enlace enviado · caduca en N días», con «Anular» y «Copiar de nuevo». «Copiar de nuevo» DEBE crear un enlace nuevo.
4. IF el calendario del centro ya tiene una conexión que funciona THEN la API NO DEBE crear un enlace: primero hay que desconectar. IF la conexión está rota THEN SÍ DEBE crearlo, y al conectarse DEBE conservar el calendario elegido.
5. La consola del cliente DEBE ofrecer «Copiar enlace», que da este mismo enlace, e «Ir a Google», como con los profesionales (097, 7.5). El partner no tiene «Ir a Google».
6. La autorización del proveedor DEBE crearse con una identidad propia del centro de ese cliente, distinta de la del «Google del negocio» antiguo y de la de cada profesional. Esa identidad NO DEBE salir por la API.
7. IF el proveedor de calendarios no tiene configurada la autorización THEN pedir el enlace DEBE responder 409 `calendar_unavailable` y la pantalla DEBE decirlo.

### Requisito 5 — La página del enlace

**Historia de usuario:** Como dueño, quiero abrir el enlace en mi móvil y conectar el calendario del negocio en dos pasos, sin cuenta en Auphere.

#### Criterios de aceptación

1. WHEN se abre un enlace vivo del centro THEN la página DEBE decir el nombre del negocio, que es el calendario del centro, que en él se verán todas las reservas con el nombre de cada cliente, que use la cuenta de Google del negocio, y cuándo caduca. La dirección del navegador DEBE dejar de enseñar el token.
2. WHEN se pulsa «Conectar con Google» THEN el sistema DEBE crear en ese momento la autorización del proveedor con la identidad del centro (4.6) y llevar a Google. Al volver, DEBE volver a esta página.
3. WHEN la autorización se completa THEN la página DEBE pedir que se elija uno de los calendarios de esa cuenta en los que se puede escribir, y DEBE recomendar uno solo para las reservas. NO DEBE elegir sola el principal. Un calendario que ya usa un profesional de este cliente DEBE verse sin poder elegirse, con su nombre.
4. WHEN se elige THEN el enlace DEBE quedar usado y la página DEBE decir que ya está, con la cuenta y el calendario.
5. IF el enlace está usado, anulado o caducado THEN la página DEBE decir cuál, que pida uno nuevo a quien se lo mandó, y NO DEBE llevar a Google (097, 8.5).
6. IF la autorización no se completa en su hora THEN el enlace DEBE seguir sin usar mientras no caduque, y la fila DEBE volver a como estaba (097, 8.6).
7. La página DEBE limitar los intentos por enlace, y NO DEBE enseñar nada del negocio a un token que no existe (097, 8.7).

### Requisito 6 — Qué calendario, y de nadie más

**Historia de usuario:** Como dueño que también atiende, quiero usar la misma cuenta de Google para mi calendario y para el del centro, sin que se mezclen.

#### Criterios de aceptación

1. IF se elige como calendario del centro uno que ya usa un profesional del cliente, o como calendario de un profesional el del centro THEN el sistema DEBE responder 409 `calendar_in_use`, con quién lo usa. La base DEBE impedirlo también (043, 12.4).
2. IF se elige un calendario que no es de la cuenta conectada THEN DEBE responder 422 `unknown_calendar`.
3. WHEN a un profesional se le asigna solo su calendario principal (043, 12.3) THEN NO DEBE asignársele si es el del centro: su fila DEBE pedir que elija.
4. El partner NO DEBE ver la lista de calendarios de la cuenta del centro ni elegir ninguno (097, 11.3). Elige quien conecta, en su página, o el cliente.
5. WHEN el cliente cambia el calendario del centro por otro THEN los eventos por venir DEBEN quedar en el nuevo y borrarse del anterior.

### Requisito 7 — Desconectar y ciclo de vida

**Historia de usuario:** Como dueño, quiero poder quitar el calendario del centro y que no queden mis clientes en un calendario que ya no uso.

#### Criterios de aceptación

1. WHEN el partner con permiso de escritura o el cliente desconecta el calendario del centro THEN DEBE dejar de escribirse al momento y la fila DEBE decir sin conectar. La pasada siguiente DEBE borrar del calendario los eventos de las reservas por venir y revocar la conexión. IF ya no puede borrarlos THEN DEBE revocarla igual y no volver a intentarlo (043, 12.8). Los eventos de citas pasadas se quedan.
2. La pantalla DEBE pedir confirmación antes de desconectar, con la cuenta, y decir que se quitarán las citas por venir de ese calendario.
3. WHEN el cliente cambia de modo (de servicios a aforo o al revés) THEN el calendario del centro DEBE seguir conectado, y desde ese momento las reservas DEBEN escribirse con el título del modo nuevo. Los calendarios de los profesionales se desconectan como hoy (043, 12.15).
4. WHEN se apaga el módulo de Reservas THEN el calendario del centro DEBE seguir escribiendo (043, 12.15).
5. WHEN se borra el cliente THEN la conexión del centro DEBE revocarse al confirmarse el borrado, como las de los profesionales.
6. IF Google rechaza el permiso o la conexión deja de valer THEN la fila DEBE pasar a «Permiso perdido», DEBE dejar de escribirse, y los calendarios de los profesionales NO DEBEN notarlo. Volver a conectar DEBE conservar el calendario, y la pasada siguiente DEBE escribir lo que falte.
7. IF el calendario elegido ya no existe o ya no se puede escribir en él THEN la fila DEBE decirlo, y en la consola del cliente DEBE pedir que se elija otro.

### Requisito 8 — Convivencia con el Google del negocio antiguo

**Historia de usuario:** Como Auphere, quiero que el calendario del centro no cambie nada de lo que ya funciona con la conexión de la spec 023.

#### Criterios de aceptación

1. La conexión del «Google del negocio» de la spec 023 DEBE seguir solo de lectura (043, 12.13), y NO DEBE usarse para el calendario del centro, aunque sea la misma cuenta de Google.
2. La lectura de esa conexión NO DEBE contar como ocupado ningún evento con la marca del centro.
3. En pantalla, el calendario del centro y el «Google del negocio» DEBEN tener nombres distintos. Los textos de la conexión antigua no cambian.

### Requisito 9 — Lo que se ve y quién

**Historia de usuario:** Como cliente, quiero saber qué cuenta tiene mis citas y quién la conectó, sin que mi partner vea a mis clientes.

#### Criterios de aceptación

1. La fila del calendario del centro DEBE enseñar uno de estos estados con su salida: sin conectar, enlace enviado, esperando la autorización, elegir calendario, conectado, permiso perdido, error. Conectada, DEBE decir la cuenta (en la consola del partner y en la del cliente) y el calendario (en la del cliente).
2. Quien edita Negocio en el partner (dueño, admin y constructor) DEBE poder pedir el enlace, anularlo, copiarlo de nuevo, desconectar y comprobar. El analista DEBE verlo sin controles.
3. La consola del partner NO DEBE enseñar eventos del calendario del centro ni ningún nombre o teléfono de cliente final, y las rutas nuevas NO DEBEN devolverlos (097, 11.1). El calendario del centro lleva los nombres al Google del negocio, no al partner.
4. Pedir el enlace, anularlo, usarlo (con la cuenta que entró), elegir calendario y desconectar DEBEN quedar en la auditoría del cliente, con quién lo hizo. La identidad del proveedor NO DEBE quedar en ella.

### Requisito 10 — Aislamiento

**Historia de usuario:** Como Auphere, quiero que el calendario del centro de un cliente solo toque las reservas de ese cliente.

#### Criterios de aceptación

1. El enlace del centro de un cliente DEBE dar en toda ruta del partner o de la página el mismo 404 que uno inventado cuando se usa con otro cliente, y su token NO DEBE leer ni cambiar nada de otro cliente.
2. La conexión del centro y la referencia de cada evento DEBEN ser del cliente, bajo su RLS. La referencia a la reserva DEBE ser compuesta (cliente, reserva), así que no puede apuntar a una reserva de otro cliente.
3. Una pasada del centro DEBE escribir solo reservas del cliente de esa conexión.
4. Un enlace usado, anulado o caducado NO DEBE volver a crear una autorización del proveedor.
5. Las rutas nuevas del partner DEBEN entrar en el barrido de alcance de la consola, y las de la consola lite DEBEN seguir respondiendo 403 al partner.

### Requisito 11 — Enmiendas y documentos

1. La spec 043 DEBE quedar enmendada en el mismo cambio:
   - **10.3:** el calendario del centro lleva profesional, servicio y nombre del cliente. Los de los profesionales siguen con «Ocupado».
   - **12.4:** un calendario no puede ser a la vez de un profesional y del centro.
   - **12.13:** la lectura del «Google del negocio» ignora la marca del centro, y esa conexión sigue sin escribirse.
   - **12.15:** dejar Servicios desconecta a los profesionales, no al calendario del centro.
   - **12.8:** borrar el cliente revoca también la conexión del centro.
2. La spec 097 DEBE quedar enmendada: los calendarios están en Reservas, no en Equipo (historia 3 y documentos), y 11.1 tiene la nota del calendario del centro.
3. `docs/reservas.md` y `docs/console.md` DEBEN contarlo en el mismo cambio.

### Entidades clave

- **Calendario del centro:** uno por cliente como mucho. Guarda el estado de la conexión, la cuenta y el calendario elegidos, desde cuándo, quién la empezó y la identidad del proveedor (que nunca sale por la API). Es del cliente y la alcanza la RLS por su `tenant_id`.
- **Evento del centro:** la referencia del evento de una reserva en el calendario del centro y con qué conexión se escribió. Es del cliente, bajo RLS, con referencia compuesta (cliente, reserva). Va aparte de la referencia del calendario del profesional, que no cambia.
- **Enlace del calendario del centro:** el de la spec 097, con un destino nuevo. Atado a un cliente, sin profesional. Uno vivo por cliente. Como el de la 097, no tiene RLS a propósito: la página pública solo conoce el token, y lo que se hace con él corre después bajo el ámbito del cliente del enlace.

## Criterios de éxito *(obligatorio)*

- **CE-001**: el partner encuentra los calendarios de Google en Reservas y no en Equipo, con las mismas acciones de hoy.
- **CE-002**: un dueño conecta el calendario del centro desde un enlace recibido hasta 7 días antes, en menos de dos minutos y sin escribir nada más que su cuenta de Google.
- **CE-003**: tras conectarlo, todas las reservas vivas de los próximos 60 días están en el calendario del centro en menos de 5 minutos, para un negocio con hasta 200 reservas por venir.
- **CE-004**: una reserva nueva, movida, cambiada o cancelada se ve así en el calendario del centro en menos de 5 minutos.
- **CE-005**: nada apuntado a mano en el calendario del centro cambia los huecos que ofrece el agente.
- **CE-006**: los calendarios de los profesionales siguen diciendo solo «Ocupado».
- **CE-007**: tras desconectar, no queda en el calendario del centro ningún evento nuestro de una reserva por venir, si la cuenta aún nos deja borrar.
- **CE-008**: el partner no ve ningún dato de cliente final en las pantallas nuevas.

## Fuera de alcance

- **Que el calendario del centro bloquee horas:** decisión de Luis, solo refleja.
- **Teléfono, correo y notas del cliente en el evento:** decisión de Luis.
- **Un calendario del centro por sede:** Luis pidió uno por negocio.
- **Crear el calendario en Google desde Auphere:** se elige uno que ya existe; la página recomienda uno solo para las reservas.
- **Invitar a los profesionales o al cliente final al evento:** sin asistentes y sin avisos de Google.
- **El calendario del centro en la app móvil:** la API lo devuelve, pero la app lo pinta en otra entrega.
- **Otros proveedores** (Outlook, iCal): solo Google, como hoy.
- **Retirar la conexión antigua de la spec 023:** sigue como está.
- **Que el partner elija o cambie el calendario:** 097, 11.3.
- **Cambiar de cuenta sin desconectar:** como con los profesionales del enlace (097, 7.4), primero se desconecta.

## Supuestos

- La autorización de Google en el proveedor (Composio) permite listar calendarios y crear, cambiar y borrar eventos, como ya hacen los calendarios de los profesionales. Solo puede haber una, así que el centro usa la misma.
- El proveedor tiene una acción para cambiar un evento. Si no la tuviera, cambiar el título se haría borrando y escribiendo de nuevo, sin que se note fuera.
- Cada reserva tiene servicio y profesional en modo servicios, y número de personas en modo aforo. El nombre del cliente puede faltar.
- La ventana de 60 días y el ciclo del cron son los de los calendarios de los profesionales.

## Decisiones tomadas sin Luis

- **La spec sale de `develop`.** La 097 ya está fusionada allí.
- **El bloque empieza por el calendario del centro** y sigue con los profesionales, bajo un solo título, «Calendarios de Google». En aforo solo está el centro.
- **En la consola del cliente, los calendarios de los profesionales no se mueven.** Ajustes de Reservas ya es todo Reservas, y allí están junto al equipo, que es donde se leen. Solo se añade la fila del centro.
- **El principal no se elige solo.** Con los profesionales sí (043, 12.3), pero el calendario del centro se llena con todas las citas y los nombres de los clientes. Meterlos en el calendario personal del dueño sin preguntar sería una sorpresa.
- **«Por confirmar» en el título** de las reservas pendientes. Sin eso, el calendario del centro diría lo mismo de una cita confirmada que de una que puede caerse.
- **Las no presentadas se borran**, como en los calendarios de los profesionales: el calendario dice lo que va a pasar, no el historial.
- **Desconectar borra las citas por venir y deja las pasadas.** Igual que con los profesionales. Lo pasado es historia del negocio, y está en su propia cuenta.
- **Borrar el cliente solo revoca.** Igual que con los profesionales: no se borran eventos de la cuenta de nadie al irse.
- **El calendario del centro sobrevive al cambio de modo.** A los profesionales se les desconecta porque en aforo no existen. El centro existe en los dos modos.
- **Para cambiar de cuenta hay que desconectar primero.** Igual que en la 097: así queda escrito como un acto aparte en la auditoría.
- **Un título cambiado a mano no se vigila.** Vigilarlo obligaría a leer los títulos, y la 043 evita guardar texto del proveedor.
- **El partner ve la cuenta del centro.** Es la cuenta del negocio, no de un cliente final (097, 11.4).
- **Títulos en español.** El negocio no tiene hoy un idioma propio guardado. Su ficha tiene país, zona y formato de hora, y los recordatorios de Reservas van solo en español. El idioma de la consola es de cada persona, y el calendario es del negocio. Un negocio que trabaja en inglés verá «Por confirmar · Corte · Ana (con Marta)». Si hace falta, el idioma se añade a la ficha del negocio en otra spec.
- **«Personas» en todos los tipos de aforo.** Una palabra por tipo (huéspedes, alumnos…) sería más precisa, pero cada una es un texto más que traducir y probar, y «personas» se entiende en todos.
- **Nombre en pantalla:** «Calendario del centro» (en inglés, «All-bookings calendar»), para no confundirlo con el «Google del negocio» antiguo.
- **«Llegó» y «Hecha» conservan su evento.** Una cita en curso o terminada no desaparece del calendario a media mañana; queda como las citas pasadas. Solo «Cancelada» y «No se presentó» lo borran.
- **Un evento que no se puede borrar no bloquea los demás.** Se vuelve a intentar en la pasada siguiente. En un calendario que ya no es el del centro, un permiso perdido o un calendario borrado lo dan por perdido, como la 043 (12.8). Desconectar se rinde a la hora y revoca igual.
- **Cada llamada del centro a Google tiene como tope lo que le queda de sus 90 s.** El cliente del proveedor no tiene tope propio; así una llamada colgada no tumba la pasada de los profesionales.
- **En la consola:**
  - **Una API anterior a la 100**, sin `center_calendar` en los ajustes, no enseña la fila. Así la consola puede llegar antes que la API sin romperse.
  - **En servicios**, la fila del centro es la primera de la misma lista que los profesionales: no es un bloque aparte. Sigue saliendo primera sin equipo o con el equipo sin leer. **En aforo** es su propio bloque «Calendarios de Google», el último.
  - **En la página del enlace**, cada calendario lleva su botón «Usar este» y ninguno viene elegido. Los que ya usa alguien no tienen botón y dicen «Lo usa ‹nombre›». Un aviso recomienda uno solo para las citas.
  - **En el diálogo de la consola del cliente**, son opciones sin ninguna marcada, con las ocupadas desactivadas.
  - **El título de la pestaña** de la página del enlace sigue siendo «Conectar tu calendario» para los dos tipos de enlace.
  - **La vuelta desde Google** (`calendar_return=center`) solo la atiende la consola del cliente, que es la única que manda a Google.
