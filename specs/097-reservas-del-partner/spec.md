# Especificación: el partner deja las reservas del cliente listas

**Rama**: `097-reservas-del-partner` (sale de `fix/tickets-au-consola`; se fusiona después de ella) · **Creada**: 2026-12-08 · **Estado**: Aclarada. Las cuatro decisiones de Luis están en «Clarificaciones». Lo que se decidió sin él está en «Decisiones tomadas sin Luis».

**Entrada**: el ticket AU-7 de Auphere Internal Partner (2026-12-04) pide que el partner configure las reservas de un cliente desde su consola. Luis, el 2026-12-07: «dejemoslo de ultimo… necesitaremos un diseño». El diseño: https://claude.ai/artifact/F7iNCVWiB59dLbRP8f1EQ2. Luis, el 2026-12-08: «en base a las decisiones pendientes de la AU 7 l 1,2 y 3 acepto la recomendación, de la 4 elijo la opción 2 Sí, como el cliente».

## Encabezado Auphere *(obligatorio)*

| Campo | Valor |
|---|---|
| **Superficie de confianza** | `1`, la misma página pública de las specs 040 y 085. La abre alguien sin cuenta, el profesional. La autoriza un token de un solo uso que caduca y se puede anular. La API solo la atiende con la credencial de servicio de la consola. No se abre una superficie nueva: se añaden a esa página las llamadas del calendario, protegidas por el mismo token. Lo demás es la API de la consola (`0`). |
| **Garantías de aislamiento tocadas** | **1 (RLS).** Las rutas nuevas del partner sacan el cliente de su referencia, por la membresía del partner, como todas las de `/console/clients/{ref}`. El enlace del calendario queda atado a un cliente y a un profesional de ese cliente, por una referencia compuesta. Un profesional de otro cliente da el mismo 404 que uno inventado. El token de un cliente no toca a otro. Un enlace usado o anulado no vuelve a abrir Google. Cada garantía lleva su prueba en `tests/isolation/`, y las rutas nuevas entran en el barrido de `test_console_scope.py`. |
| **Nota de KB que la justifica** | `[[research/2026-12-08-reservas-del-partner]]` en `/Users/lmatos/Work/Auphere/nexus/` |
| **Qué se mide** | **Nada nuevo.** Configurar no gasta. Los mensajes que Reservas envía ya entran en el medidor de mensajes del cliente (spec 043). |

## Clarificaciones

### Sesión 2026-12-08 (Luis, sobre el diseño publicado)

- P: ¿Dónde vive en la consola del partner? → R: **Dentro de Negocio**, con dos secciones nuevas: **Equipo** y **Reservas** (requisito 1).
- P: ¿Quién del partner puede configurarlo? → R: **Quien ya edita Negocio**: dueño, admin y constructor. El analista lo ve en lectura (requisito 1.3).
- P: ¿A quién llega el enlace del calendario? → R: **El partner lo copia y se lo manda** al profesional (requisito 7).
- P: ¿Puede el partner desconectar el calendario de un profesional? → R: **Sí, como el cliente** (requisito 9).
  - La opción elegida añadía solo desconectar. Por eso **elegir calendario sigue siendo cosa del profesional en su página, o del cliente**, y el partner no ve la lista de calendarios de la cuenta de nadie (requisito 11.3).

### Sesión 2026-12-09 (Luis, tras el `/cso` de la implementación)

- P: ¿Se acepta que el enlace sirva a quien tenga la dirección mientras el profesional no ha elegido calendario? → R: **Se acepta.**
  - Si el profesional autoriza su Google con el enlace y se va sin elegir calendario, quien tenga la URL ve la lista de calendarios de esa cuenta y puede elegir uno hasta que el enlace caduque o se anule.
  - Viene de la decisión 3: el partner copia el enlace y lo manda. El `/cso` ya acotó el resto: el enlace solo lista y elige en la conexión que empezó él (`contracts/calendar-link.md`, enmienda T045). No hay tarea que lo cierre.

## Por qué

- **Un partner monta el agente de un cliente antes de que el cliente entre.** Puede dejar listos los servicios, los precios y el horario. Pero si el agente da citas, sin profesionales ni ajustes de Reservas no puede dar ninguna. El cliente tiene que entrar a completarlo, y muchas veces no entra.
- **La API del partner ya acepta quién hace cada servicio**, pero su pantalla no lo envía.
- **El enlace del calendario de hoy no sirve para mandarlo:**
  - es el crudo del proveedor y caduca en una hora;
  - no se puede anular;
  - lo usa quien lo tenga.

  Un partner que se lo manda por WhatsApp a un profesional que lo abre al día siguiente le da un enlace muerto.
- **El patrón para un enlace que se manda ya existe.** Es el de la spec 085 para Instagram y Messenger: token nuestro, un uso, 7 días y se puede anular.

## Escenarios de usuario y pruebas *(obligatorio)*

### Historia 1 — El equipo y quién hace cada servicio (Prioridad: P1)

El partner abre el cliente, va a Negocio › Equipo y da de alta a los profesionales con su horario semanal. En el editor de servicios elige quién hace cada uno. Cuando el cliente entra por primera vez, su equipo ya está, y el agente ya puede dar citas.

**Por qué esta prioridad**: sin profesionales, un negocio en modo servicios no tiene huecos. Es lo que más bloquea al agente.

**Prueba independiente**: con Reservas encendido en modo servicios y sin equipo, el partner da de alta un profesional con horario y lo asigna a un servicio. El agente encuentra huecos de ese servicio.

**Escenarios de aceptación**:

1. **Dado** un cliente en modo servicios sin equipo, **cuando** el partner abre Negocio, **entonces** ve Equipo vacío, con «Añadir profesional» y por qué hace falta.
2. **Dado** un profesional dado de alta por el partner, **cuando** el cliente abre su consola o la app, **entonces** lo ve igual, con su horario.
3. **Dado** un servicio, **cuando** el partner elige quién lo hace y nadie lo hace, **entonces** el editor avisa de que ese servicio no se podrá reservar.
4. **Dado** un profesional con reservas futuras, **cuando** el partner lo archiva, **entonces** se le dice cuántas tiene y no se archiva.
5. **Dado** un analista del partner, **cuando** abre Equipo, **entonces** lo ve todo y no tiene botones para cambiarlo.

---

### Historia 2 — Los ajustes de Reservas (Prioridad: P1)

En Negocio › Reservas, el partner ajusta lo mismo que el cliente: recordatorios, horas sin avisos, lista de espera, confirmación y antelación del agente. En modo mesas también ajusta capacidad, turnos y bloqueos. Ve en qué estado están las plantillas de Reservas en Meta.

**Por qué esta prioridad**: es lo segundo que el cliente tendría que entrar a hacer, y no depende del calendario.

**Prueba independiente**: el partner cambia la hora del recordatorio, y el cliente la ve cambiada en su consola. En modo mesas, el partner fija la capacidad y el agente ofrece mesas.

**Escenarios de aceptación**:

1. **Dado** un cliente con Reservas encendido, **cuando** el partner cambia un ajuste, **entonces** el cliente lo ve igual en su consola y en la app.
2. **Dado** que el cliente cambió el mismo ajuste un momento antes, **cuando** el partner guarda, **entonces** se le dice que alguien lo cambió y que recargue, y no se pisa el cambio del cliente.
3. **Dado** un cliente en modo mesas, **cuando** el partner abre Negocio, **entonces** no ve Equipo, y Reservas le enseña capacidad, turnos y bloqueos.
4. **Dado** un cliente sin Reservas encendido, **cuando** el partner abre Negocio, **entonces** no ve Equipo ni Reservas, y un aviso le dice que se enciende en Acceso.

---

### Historia 3 — El calendario de cada profesional, por un enlace que se manda (Prioridad: P2)

En la fila de un profesional sin calendario, el partner pulsa «Enviar enlace», lo copia y se lo manda. El profesional lo abre en su móvil, cuando sea dentro de 7 días: la página dice para quién es y le pide su cuenta personal de Google. Conecta, elige calendario si hace falta, y la fila del partner pasa a «conectado» con la cuenta que entró. El cliente usa el mismo enlace desde su consola. El partner y el cliente pueden desconectar el calendario de un profesional.

> **Enmienda del 2026-12-09 ([spec 100](../100-calendario-del-centro/spec.md), requisito 1):** las filas de calendario de los profesionales ya no están en Negocio › Equipo. Están al final de Negocio › Reservas, en el bloque «Calendarios de Google», con los mismos estados y acciones. Sin equipo, el bloque lleva a Equipo. En la consola del cliente siguen junto al equipo.

**Por qué esta prioridad**: el agente da citas sin calendario conectado. El calendario evita choques con lo que el profesional tiene fuera de Reservas.

**Prueba independiente**: el partner crea el enlace de un profesional. Abierto en otro navegador sin sesión, conecta una cuenta de Google y la fila del partner dice qué cuenta es. Abierto otra vez, dice que ya se usó.

**Escenarios de aceptación**:

1. **Dado** un profesional sin calendario, **cuando** el partner pide el enlace, **entonces** lo ve una vez, con «Copiar» y la fecha en que caduca.
2. **Dado** un enlace vivo, **cuando** el partner pide otro, **entonces** el primero deja de servir.
3. **Dado** un enlace enviado, **cuando** el profesional lo abre a los tres días, **entonces** puede conectar su Google.
4. **Dado** un enlace usado, anulado o caducado, **cuando** alguien lo abre, **entonces** la página dice cuál de las tres cosas pasó y no lleva a Google.
5. **Dado** un profesional conectado, **cuando** el partner desconecta, **entonces** su ocupado deja de bloquear al momento y la fila pasa a sin calendario, como cuando desconecta el cliente.
6. **Dado** un profesional cuyo permiso se perdió, **cuando** el partner abre su fila, **entonces** ve el motivo en palabras y puede mandar un enlace nuevo.

---

### Historia 4 — Los avisos llevan a lo que falta (Prioridad: P3)

La tarjeta «Agenda (Reservas)» del agente dice hoy que el cliente completa en Reservas lo que falta, sin enlace. Pasa a llevar al partner a la sección de Negocio que lo arregla.

**Por qué esta prioridad**: sin esto todo funciona, pero el partner no sabe que puede hacerlo él.

**Prueba independiente**: con un cliente en modo servicios sin equipo, la tarjeta del agente enlaza a Negocio › Equipo.

**Escenarios de aceptación**:

1. **Dado** un cliente en modo servicios sin profesionales, **cuando** el partner ve la tarjeta del agente, **entonces** enlaza a Negocio › Equipo.
2. **Dado** un cliente en modo mesas sin capacidad, **cuando** el partner ve la tarjeta del agente, **entonces** enlaza a Negocio › Reservas.

---

### Casos límite

- **El partner y el cliente cambian lo mismo a la vez:** el segundo en guardar recibe «alguien lo cambió, recarga». Nadie pisa a nadie en silencio.
- **Se cambia el modo en Acceso con equipo y calendarios:** pasa lo mismo que hoy (todos se desconectan). Negocio enseña las secciones del modo nuevo al recargar.
- **Se archiva un profesional conectado:** su calendario se desconecta y se revoca, como hoy en la consola del cliente. Su enlace vivo, si lo tenía, deja de servir.
- **Se borra el cliente:** las conexiones se revocan al confirmarse el borrado (043, 12.8), y los enlaces vivos dejan de servir.
- **El partner abre el enlace que él mismo creó y conecta su Google:** se puede. Lo frenan la cuenta visible en las dos consolas y en la app, la auditoría y el uso único. Es el riesgo que se acepta (nota de KB).
- **El proveedor de calendarios no está configurado o no responde:** «Enviar enlace» funciona; al pulsar «Conectar con Google», la página dice que no está disponible y el enlace sigue sin usar.
- **El profesional autoriza y no vuelve a la página:** la conexión se completa igual en la pasada siguiente (043, 12.3), y el enlace queda usado.
- **Capacidad no disponible** (constitución §V): un rol sin permiso de escritura ve los datos sin botones. Con Reservas apagado, las secciones no salen, y un aviso dice dónde se enciende y quién puede encenderlo.

## Requisitos *(obligatorio)*

### Requisito 1 — Dónde vive y quién puede

**Historia de usuario:** Como partner, quiero configurar Reservas en la ficha de Negocio del cliente, para dejarlo todo en un solo sitio.

#### Criterios de aceptación

1. WHERE el cliente tiene Reservas encendido EL sistema DEBE enseñar en la pestaña Negocio de la consola del partner la sección Reservas y, en modo servicios, la sección Equipo.
2. IF el cliente no tiene Reservas encendido THEN Negocio NO DEBE enseñar Equipo ni Reservas, y DEBE decir que se enciende en Acceso y quién del partner puede encenderlo.
3. Quien edita Negocio hoy (dueño, admin y constructor del partner) DEBE poder cambiar Equipo y Reservas. Quien solo lo lee (analista) DEBE verlo entero sin controles para cambiarlo, y la API DEBE responder 403 a sus escrituras.
4. Las pantallas de Equipo y Reservas del partner DEBEN ser las mismas piezas que usa el cliente, con las mismas reglas de validación y los mismos mensajes.
5. El modo (servicios o mesas) y el encendido de Reservas DEBEN seguir en Acceso. Negocio NO DEBE cambiarlos.

### Requisito 2 — Equipo

**Historia de usuario:** Como partner, quiero dar de alta a los profesionales del cliente con su horario, para que el agente tenga huecos.

#### Criterios de aceptación

1. El partner DEBE poder crear, editar y archivar profesionales con las mismas reglas que el cliente (043, requisito 3.1, 3.3 y 3.4): nombre, correo opcional y horario semanal con hasta dos tramos por día.
2. IF se archiva un profesional con reservas futuras vivas THEN el sistema DEBE responder 409 con su número, como al cliente.
3. WHEN se archiva un profesional THEN su calendario DEBE desconectarse y revocarse como hoy, y su enlace vivo, si lo tiene, DEBE dejar de servir.
4. WHEN el partner crea un profesional con la misma clave de reintento que una petición anterior THEN el sistema DEBE devolver el mismo resultado sin crear un segundo profesional.

### Requisito 3 — Quién hace cada servicio

**Historia de usuario:** Como partner, quiero elegir quién hace cada servicio, para que el agente no ofrezca un servicio que nadie hace.

#### Criterios de aceptación

1. WHERE el cliente está en modo servicios, el editor de servicios de Negocio DEBE dejar elegir quién hace cada servicio: todo el equipo o una lista de profesionales.
2. IF un servicio queda sin nadie que lo haga, o su duración no cabe en el horario de nadie que lo hace THEN el editor DEBE avisarlo con el mismo texto que ve el cliente, y DEBE dejar guardarlo.
3. IF se elige un profesional archivado o de otro cliente THEN la API DEBE responder 422 con el campo.

### Requisito 4 — Ajustes de Reservas

**Historia de usuario:** Como partner, quiero dejar los ajustes de Reservas del cliente hechos, para que el agente reserve como el negocio quiere desde el primer día.

#### Criterios de aceptación

1. El partner DEBE poder leer y cambiar los mismos ajustes que el cliente, con los mismos rangos:
   - recordatorios y horas sin avisos (091, requisito 5);
   - confirmación;
   - lista de espera y antelación para avisar (043, requisito 2.6);
   - antelación del agente (064, requisito 1).
2. Valores fuera de rango DEBEN dar 422 con el campo, como al cliente (043, 2.7).
3. IF el ajuste cambió desde que el partner lo leyó THEN el sistema DEBE responder 412 y la pantalla DEBE decir que alguien lo cambió y ofrecer recargar, sin perder lo que el partner escribió.
4. Lo que el partner cambia DEBE verse igual en la consola del cliente y en la app, sin pasos de más.

### Requisito 5 — Modo mesas

**Historia de usuario:** Como partner de un restaurante, quiero fijar la capacidad, los turnos y los bloqueos, para que el agente ofrezca mesas.

#### Criterios de aceptación

1. WHERE el cliente está en modo mesas, Reservas DEBE dejar cambiar capacidad, estancia, máximo por reserva, plazas guardadas, turnos o franjas con su paso, confirmación y «liberar si no confirman», con las reglas de 043, 2.4 y 2.7.
2. El partner DEBE poder crear y quitar bloqueos de fechas u horas, con las reglas del cliente.
3. WHERE el cliente está en modo mesas, Negocio NO DEBE enseñar Equipo.

### Requisito 6 — Estado de las plantillas de Reservas

**Historia de usuario:** Como partner, quiero ver si las plantillas de Reservas están aprobadas, para saber si saldrán los recordatorios.

#### Criterios de aceptación

1. Reservas DEBE enseñar, en lectura, el estado en Meta de cada plantilla que Reservas necesita (043, requisito 15) y solo esas, no la lista entera de la cuenta.
2. IF el cliente no tiene un número de WhatsApp de Meta THEN DEBE decir que las plantillas se crean al conectarlo.

### Requisito 7 — El enlace del calendario

**Historia de usuario:** Como partner, quiero mandar a cada profesional un enlace que le sirva días después, para que conecte su calendario sin que yo tenga su contraseña.

#### Criterios de aceptación

1. WHEN el partner o el cliente pide el enlace de un profesional THEN el sistema DEBE crear un enlace propio, atado a ese cliente y a ese profesional, que sirve una vez, caduca a los 7 días y se puede anular. DEBE guardar solo una huella del token y DEBE enseñar el enlace una sola vez, a quien lo pidió.
2. Cada profesional DEBE tener como mucho un enlace vivo. WHEN se pide otro THEN el anterior DEBE dejar de servir.
3. La fila del profesional DEBE decir «Enlace enviado · caduca en N días», con «Anular» y «Copiar de nuevo». «Copiar de nuevo» DEBE crear un enlace nuevo, porque el token no se vuelve a enseñar.
4. IF el profesional ya tiene una conexión que funciona THEN la API NO DEBE crear un enlace: primero hay que desconectar (requisito 9). IF la conexión está rota (permiso perdido o error) THEN SÍ DEBE crearlo, y al conectarse DEBE conservar el calendario elegido (043, 12.7).
5. «Copiar enlace» de la consola del cliente DEBE dar este mismo enlace. El enlace crudo del proveedor, de una hora, NO DEBE volver a entregarse para mandarlo. «Ir a Google», que usa quien está en la consola del cliente en ese momento, sigue como hoy. El partner no tiene «Ir a Google».
6. IF el proveedor de calendarios no tiene configurada la autorización THEN pedir el enlace DEBE responder 409 `calendar_unavailable` y la pantalla DEBE decirlo (043, 12.10).

### Requisito 8 — La página del profesional

**Historia de usuario:** Como profesional, quiero abrir el enlace en mi móvil y conectar mi calendario en dos pasos, sin cuenta en Auphere.

#### Criterios de aceptación

1. WHEN se abre un enlace vivo THEN la página DEBE decir el nombre del negocio y del profesional, para qué es, que use su cuenta personal y no la del negocio, y cuándo caduca. La dirección del navegador DEBE dejar de enseñar el token.
2. WHEN el profesional pulsa «Conectar con Google» THEN el sistema DEBE crear en ese momento la autorización del proveedor para ese profesional, con su identidad propia (043, 12.2), y llevarle a Google. Al volver, DEBE volver a esta página.
3. WHEN la autorización se completa THEN DEBE aplicarse 043, 12.3: si el calendario principal se puede usar, entra solo; si no, la página DEBE dejar elegir uno entre los de esa cuenta, con las reglas 12.4 y 12.5.
4. WHEN el profesional termina THEN el enlace DEBE quedar usado y la página DEBE decir que ya está, con la cuenta y el calendario.
5. IF el enlace está usado, anulado o caducado THEN la página DEBE decir cuál, que pida uno nuevo a quien se lo mandó, y NO DEBE llevar a Google.
6. IF la autorización del proveedor no se completa en su hora THEN el enlace DEBE seguir sin usar mientras no caduque, y la fila DEBE volver a como estaba (043, 12.9).
7. La página DEBE limitar los intentos por enlace, y NO DEBE enseñar nada del negocio a un token que no existe.

### Requisito 9 — Desconectar

**Historia de usuario:** Como partner, quiero poder desconectar el calendario de un profesional, como el cliente, para corregir una conexión equivocada.

#### Criterios de aceptación

1. WHEN el partner con permiso de escritura desconecta el calendario de un profesional THEN el sistema DEBE hacer exactamente lo que hace cuando desconecta el cliente (043, 12.8): su ocupado deja de bloquear al momento, la fila dice sin calendario, y la pasada siguiente quita sus eventos futuros y revoca la conexión.
2. La pantalla DEBE pedir confirmación, con el nombre del profesional y la cuenta, y decir que sus citas dejarán de apuntarse en ese calendario.
3. El partner NO DEBE poder elegir ni cambiar el calendario de un profesional. Eso lo hace el profesional en su página o el cliente.

### Requisito 10 — Queda dicho quién

**Historia de usuario:** Como dueño del negocio, quiero saber quién pidió cada enlace, quién desconectó y qué cuenta entró, para detectar una conexión que no es de mi equipo.

#### Criterios de aceptación

1. Cada cambio del partner en Equipo y Reservas DEBE quedar en la auditoría del cliente con el actor `console:<correo>`, como los demás cambios del partner.
2. Pedir un enlace, anularlo, usarlo (con la cuenta que entró) y desconectar DEBEN quedar en la auditoría, con quién lo hizo.
3. La fila de cada profesional conectado DEBE enseñar la cuenta conectada en la consola del partner, en la del cliente y en la app.

### Requisito 11 — Lo que el partner no ve

**Historia de usuario:** Como cliente, quiero que mi partner configure mi negocio sin ver a mis clientes.

#### Criterios de aceptación

1. La consola del partner NO DEBE enseñar la agenda, las reservas, las entradas de la lista de espera ni ningún nombre o teléfono de cliente final. Las rutas nuevas NO DEBEN devolverlos.
2. La identidad del proveedor de calendarios NO DEBE salir por la API (043, 12.11).
3. La API NO DEBE dar al partner la lista de calendarios de la cuenta de un profesional.
4. La cuenta conectada (el correo del profesional) SÍ DEBE verse: es del equipo del cliente, no un cliente final.

> **Enmienda del 2026-12-09 ([spec 100](../100-calendario-del-centro/spec.md), requisitos 6 y 11.2).** 11.1 sigue en pie: el partner no ve nombres de clientes. El **calendario del centro** los lleva a un Google del negocio, no al partner. El partner puede mandar el enlace para conectarlo, anularlo, comprobarlo y desconectarlo. No ve la lista de calendarios de esa cuenta ni el nombre del calendario elegido (11.3), pero sí la cuenta, como la de un profesional (11.4). Riesgo aceptado por Luis: quien abra el enlace podría conectar una cuenta que no es del negocio y ver allí los nombres de los clientes.

### Requisito 12 — Los avisos llevan a la sección

**Historia de usuario:** Como partner, quiero que el aviso de lo que falta me lleve a donde se arregla.

#### Criterios de aceptación

1. WHEN a Reservas le falta algo para dar citas (sin profesionales, sin capacidad) THEN la tarjeta «Agenda (Reservas)» del agente DEBE llevar al partner a la sección de Negocio que lo arregla, y DEBE dejar de decir que lo completa el cliente.
2. La consola del cliente y la app NO DEBEN cambiar sus avisos.
3. «Necesita tu atención» no tiene hoy avisos de Reservas, y esta spec no los añade.

### Requisito 13 — Aislamiento

**Historia de usuario:** Como Auphere, quiero que un partner solo toque los clientes que lleva, y un enlace solo su profesional.

#### Criterios de aceptación

1. Un profesional, un bloqueo o un enlace de otro cliente DEBE dar en toda ruta nueva el mismo 404 que uno inventado.
2. El token de un cliente NO DEBE leer ni cambiar nada de otro cliente.
3. Un enlace usado, anulado o caducado NO DEBE volver a crear una autorización del proveedor.
4. Las rutas de la consola lite DEBEN seguir respondiendo 403 al partner.

### Requisito 14 — Enmiendas

1. La spec 043 DEBE quedar enmendada en el mismo cambio:
   - **12.2:** el enlace es el de esta spec, de 7 días y un uso, y lo pide el cliente o el partner.
   - **12.8:** también desconecta el partner.
   - **12.9:** la hora es la de la autorización del proveedor, que se crea al abrir el enlace.
   - **9.2:** la consola del partner configura Reservas en Negocio; la agenda sigue fuera.
2. La decisión 24 del plan de la 048 DEBE quedar enmendada: la vista del partner existe solo para configurar; la agenda sigue fuera.
3. `docs/reservas.md` y `docs/canales.md` DEBEN contar el enlace nuevo en el mismo cambio.

### Entidades clave

- **Enlace de conexión del calendario:** pertenece a un cliente y a un profesional de ese cliente. Guarda la huella del token, cuándo caduca, si se usó o se anuló, y quién lo pidió. Es el enlace de la spec 085, con un destino nuevo. Como el de la 040, **no tiene RLS, a propósito**: la página pública solo conoce el token. Todo lo que se hace con él corre después bajo el ámbito del cliente del enlace. La referencia al profesional es compuesta (cliente, profesional), así que un enlace no puede apuntar a un profesional de otro cliente.
- **Profesional, servicio, ajustes y bloqueos:** los de la spec 043, sin cambios de forma. Ahora los escribe también el partner.

## Criterios de éxito *(obligatorio)*

- **CE-001**: un partner deja un cliente nuevo en modo servicios listo para dar citas sin que el cliente entre: equipo con horario, servicios asignados y ajustes. Lo hace en menos de 10 minutos para un negocio de tres profesionales.
- **CE-002**: un profesional conecta su calendario desde un enlace recibido hasta 7 días antes, en menos de dos minutos y sin escribir nada más que su cuenta de Google.
- **CE-003**: ningún enlace usado, anulado o caducado abre Google.
- **CE-004**: el partner no ve ningún dato de cliente final en las pantallas nuevas.
- **CE-005**: el dueño ve en la fila de cada profesional qué cuenta está conectada, y en la auditoría quién pidió el enlace y quién desconectó.

## Fuera de alcance

- **La agenda, las reservas, los walk-ins y la lista de espera con sus entradas:** llevan datos de clientes finales.
- **Que el partner elija o cambie el calendario de un profesional:** decisión 4; lo hace el profesional o el cliente.
- **Mandar el enlace por correo desde Auphere:** decisión 3; el partner lo copia.
- **Cambiar el modo o encender Reservas desde Negocio:** sigue en Acceso.
- **El paso de los huecos y los días por delante:** la API los admite, pero ninguna pantalla los enseña hoy. Siguen sin pantalla.
- **Calendly y otros calendarios:** solo Google, como hoy.
- **Que el cliente use el editor de servicios de Negocio:** el cliente sigue con el suyo. Un único editor para los dos queda para después.

## Supuestos

- El partner tiene la membresía del cliente por `tenants.partner_id` o `partner_tenants`, como en la spec 060.
- El cliente ya tiene Reservas encendido cuando el partner configura. Encenderlo prepara un borrador del agente con la agenda (057, 5.1) y no publica nada.
- La app móvil lee los mismos datos: lo que configura el partner se ve allí sin cambiar la app. Lo único que cambia en la app es que la fila del profesional enseña la cuenta conectada (requisito 10.3). Si la app pide hoy el enlace crudo del proveedor, pasa a recibir el enlace nuevo, que se abre en el navegador igual.
- El proveedor de calendarios (Composio) sigue siendo el mismo, con la autorización de una hora que crea al abrir el enlace.

## Decisiones tomadas sin Luis

- **La spec sale de la rama de los tickets AU, no de `develop`.** Así hereda `settleAction` y su regla de lint, que obligan a toda acción nueva del navegador. Se fusiona después de esa rama.
- **El enlace del cliente cambia también** (requisito 7.5). Es lo que proponía el diseño: un solo camino. Si no, el cliente seguiría mandando enlaces de una hora.
- **Con una conexión sana no se crea enlace** (requisito 7.4). Para sustituir a alguien, hay que desconectar primero. Así queda escrito como un acto aparte en la auditoría.
- **«Copiar de nuevo» crea un enlace nuevo.** No guardamos el token, solo su huella.
- **La app enseña la cuenta conectada** (requisito 10.3). Hoy solo enseña el estado, aunque la API ya manda la cuenta. El riesgo aceptado de la decisión 4 se frena en parte porque el dueño ve qué cuenta entró, y el dueño mira sobre todo la app. Es un cambio pequeño que sale por OTA.
