# Especificación: un contacto, una forma de encontrarlo, y los pendientes de la revisión

**Rama**: `086-contactos-y-pendientes` (desde `develop` `92363166`) · **Creada**: 2026-11-29 · **Estado**: Borrador

**Entrada**: Luis, 2026-11-29, sobre el hallazgo BE-2: «Esta solución abre paso para una funcionalidad futura: que en la consola de customers haya un tab de Contactos para entender el comportamiento de sus usuarios, recordatorios personalizados, etc. Tipo CRM integrado. Esa solución completa no se va a implementar aún, así que solucionemos esto pensando en esa funcionalidad futura para que la misma solución escale y la podamos usar. Crea una spec que incluya esto y el resto de cosas que se encontraron que no se habían implementado aún.»

La spec tiene dos partes:
- **Parte A** (historias 1 a 4): BE-2, la cita que va a un contacto duplicado, resuelta de forma que sirva de cimiento a la futura pestaña Contactos.
- **Parte B** (historias 5 a 7): lo que quedó sin hacer de la revisión antes de producción del 2026-11-27, más dos cosas encontradas el 2026-11-29.

## Encabezado Auphere *(obligatorio)*

| Campo | Valor |
|---|---|
| **Superficie de confianza** | `0`: la API de la consola, el worker, la consola y la app Auphere Customers, que ya existen. Lo nuevo (buscar contactos, elegir uno al crear una cita) va por la misma API, con las mismas sesiones y permisos. |
| **Garantías de aislamiento tocadas** | **1 (RLS):** la búsqueda solo devuelve contactos del cliente, y un contacto que se manda al crear una cita tiene que ser suyo (`tests/isolation/`). **7 (el modelo solo ve su tenant):** CSO-1, la prueba que falta sobre el juez de las pruebas. **8 (el cliente final dentro del tenant):** la regla única para encontrar a una persona también decide a quién pertenece cada mensaje que entra; dos personas distintas nunca pueden acabar en el mismo contacto. Elegir un contacto es cosa de una persona del equipo en la consola, nunca un argumento de una herramienta del agente. |
| **Nota de KB que la justifica** | `[[research/2026-11-26-beta-jemma-p0-p1]]` en `/Users/lmatos/Work/Auphere/nexus/`, sección «Revisión antes de producción (2026-11-27)» (BE-2 y el resto de la tabla) |
| **Qué se mide** | Nada nuevo: no llama al modelo ni usa herramientas de pago. Los avisos al cliente final ya existen; esta spec decide a quién llegan, no cuántos salen. |

## Por qué

**BE-2.** Cuando alguien del equipo crea una cita a mano en Reservas, solo escribe el nombre y el teléfono. Para saber de quién es la cita, el sistema busca un contacto **solo por su identificador**, comparándolo con el teléfono escrito. En cambio, cuando entra un mensaje, el sistema encuentra a la persona por su BSUID, luego por su teléfono guardado o su identificador, y por último por su identificador. Son dos reglas para lo mismo, y la de la agenda es la pobre. Las consecuencias, reproducidas el 2026-11-27:

- **Instagram y Messenger.** Meta no da el teléfono de esas personas, así que buscar por teléfono no las encuentra nunca. La cita va a un contacto nuevo, duplicado.
- **WhatsApp con BSUID.** El teléfono está guardado aparte del identificador, y la agenda no lo mira.
- **México.** WhatsApp escribe `521…` donde la persona escribe `52…`, y no coinciden.
- **El freno** (spec 080) comprueba que la cita que el agente confirma existe para el contacto de la conversación. Con la cita en el duplicado, no la encuentra y **bloquea una respuesta cierta**.
- **Los avisos** (confirmación, recordatorio, oferta de un hueco) buscan a quién escribir en el teléfono de la cita o en el identificador del contacto, nunca en su teléfono guardado. Un cliente de WhatsApp con BSUID se queda sin recordatorio.
- **La lista de espera** usa la misma búsqueda que la agenda, con los mismos fallos.
- **El agente, al reservar,** saca el teléfono de la cita de las cifras del identificador del contacto. En Instagram y Messenger ese identificador es un número de Meta, no un teléfono, así que probablemente se guarda como teléfono algo que no lo es. Se confirma en el plan.

**Por qué pensarlo para Contactos.** Luis quiere, más adelante, una pestaña Contactos en la consola del cliente: entender cómo se comportan sus clientes, recordatorios personalizados, un CRM integrado. Esa pestaña necesita exactamente lo que este arreglo construye: una sola forma de saber quién es cada persona, una sola forma de saber por dónde se le puede escribir y una búsqueda de contactos. Si se arregla BE-2 con un parche en la agenda, la pestaña tendría que rehacerlo.

**Parte B.** La revisión del 2026-11-27 encontró trece cosas. Ya se arreglaron UI-1, UI-2 y BE-1, y van en el paso a producción del PR 77; BE-2 es la parte A. Quedan ocho de severidad media y una baja. Además, el 2026-11-29 salieron dos más: la regla de la cuota de canales está copiada fuera del servicio común (hoy da el mismo número, pero se separará al primer cambio), y la pasada completa del constructor del cliente no reutiliza un trabajo en marcha (un doble clic encola y paga dos). Todo se comprobó contra `develop` `92363166` el 2026-11-29: ninguno estaba arreglado.

## Clarificaciones

### Sesión 2026-11-29

- P: Un contacto de Instagram o Messenger sin teléfono tiene una cita. ¿Cómo le llega el recordatorio? → R: **Se le pide el teléfono siempre.** Crear una cita para un contacto sin teléfono obliga a escribirlo, y queda guardado en el contacto: así siempre hay WhatsApp. No se mandan avisos por Instagram ni por Messenger.
- P: ¿Vale también cuando reserva el agente? → R: **Sí.** El agente pide el teléfono antes de confirmar una cita para un contacto que no lo tiene, y queda guardado en ese contacto (criterio 4.4).
- P: La misma persona escribe por WhatsApp y por Instagram (dos contactos). ¿Se vinculan? → R: **Lo gestiona Luis.** Queda fuera de esta spec: siguen siendo un contacto por canal, como hoy.
- P: ¿Qué se hace con los contactos duplicados que BE-2 ya ha creado? → R: **Dejarlos y contarlos.** No se unen. Auphere puede saber cuántos hay por cliente, para decidir con datos más adelante.
- P: El teléfono que se pide a un contacto de Instagram o Messenger no está verificado. ¿Vincula ese contacto con su WhatsApp? → R: **Sí, siempre** (al planificar, 2026-11-29). Se guarda como teléfono del contacto, y los mensajes de WhatsApp de ese número caen en ese contacto: así se puede confirmar una cita o aceptar un hueco desde WhatsApp. **Riesgo aceptado por Luis:** un número mal escrito, o uno ajeno dado al agente a propósito, mete a otra persona en ese contacto. La memoria del agente va por canal, así que la conversación de Instagram no se cruza, pero las citas de ese contacto sí quedan al alcance de esa persona por el agente. Lo que sí se mantiene: un número que ya es de otro contacto no se le quita (2.6, 4.4), y el agente nunca dice de quién es un número.

## Escenarios de usuario y pruebas *(obligatorio)*

### Historia 1 — La cita va al contacto de verdad (Prioridad: P1) 🎯 MVP

Alguien del equipo crea una cita para una persona que ya ha escrito al negocio, por cualquier canal. Al empezar a escribir el cliente en «Nueva cita», la consola le ofrece los contactos que coinciden por nombre, teléfono o @usuario, cada uno con su canal. Elige el suyo y la cita queda en ese contacto, el mismo de su conversación. Cuando el agente le confirma la cita, el freno la encuentra.

**Por qué esta prioridad**: es el fallo que se ve (el freno bloquea respuestas buenas y aparecen contactos duplicados), y la única forma de resolverlo para Instagram y Messenger.

**Prueba independiente**: un contacto de Instagram sin teléfono con una conversación abierta. Desde «Nueva cita» se busca por su nombre, se elige y se crea la cita. La cita queda en ese contacto, no se crea otro, y la comprobación del freno para esa conversación da la cita por existente.

**Escenarios de aceptación**:

1. **Dado** un contacto de Instagram «Gali» sin teléfono, **cuando** se escribe «gal» en el cliente de «Nueva cita», **entonces** aparece «Gali» con el icono de Instagram y su @usuario.
2. **Dado** que se elige «Gali» y se crea la cita, **cuando** se mira la cita, **entonces** es del contacto de Instagram y el número de contactos del cliente no cambia.
3. **Dado** que se elige «Gali», que no tiene teléfono, **cuando** se intenta crear la cita sin escribirlo, **entonces** la consola lo pide; con él escrito, la cita se crea y el teléfono queda guardado en «Gali».
4. **Dado** que no se elige ningún contacto y se escribe el teléfono de alguien que ya existe (con BSUID, o con `521` donde se escribió `52`), **cuando** se crea la cita, **entonces** va a ese contacto y no a uno nuevo.
5. **Dado** el panel de una conversación en la Bandeja de un cliente con Reservas, **cuando** se pulsa «Crear cita», **entonces** «Nueva cita» se abre con ese contacto ya elegido.

---

### Historia 2 — Una sola regla para saber quién es cada persona (Prioridad: P1)

Recibir un mensaje, crear una cita, apuntar a alguien en la lista de espera o registrar una llegada sin cita encuentran a la persona con la misma regla. Esa regla reconoce como el mismo número las formas que WhatsApp y la persona escriben distinto.

**Por qué esta prioridad**: sin ella vuelven los duplicados por cualquier puerta que no sea «Nueva cita», y la futura pestaña Contactos heredaría los dos criterios.

**Prueba independiente**: con un contacto de WhatsApp creado con BSUID y teléfono `5215512345678`, crear una cita con el teléfono `+52 55 1234 5678`, apuntarlo en la lista de espera y registrar una llegada sin cita. Las tres van a ese contacto.

**Escenarios de aceptación**:

1. **Dado** un contacto con BSUID y su teléfono guardado aparte, **cuando** se crea una cita con ese teléfono, **entonces** va a ese contacto.
2. **Dado** un contacto creado desde la agenda con `+52 55 1234 5678`, **cuando** esa persona escribe por WhatsApp (que la identifica como `5215512345678`), **entonces** su conversación queda en ese contacto.
3. **Dado** dos contactos con números distintos que no son formas del mismo, **cuando** se busca cualquiera de los dos, **entonces** nunca se confunden.

---

### Historia 3 — Se avisa a cada persona por donde se le puede escribir (Prioridad: P2)

Los avisos de Reservas (pedir confirmación, recordar y ofrecer un hueco) llegan a la persona por WhatsApp, al teléfono que se le conoce, aunque la cita no lo lleve. Las citas nuevas siempre tienen uno, porque se pide al crearlas (historia 1).

**Por qué esta prioridad**: hoy un cliente con BSUID no recibe recordatorios aunque su teléfono esté guardado. Y los recordatorios personalizados de la futura pestaña Contactos necesitan esta misma pieza.

**Prueba independiente**: una cita sin teléfono de un contacto de WhatsApp con BSUID y teléfono guardado. El recordatorio sale a ese teléfono, en vez de quedarse sin canal.

**Escenarios de aceptación**:

1. **Dado** una cita sin teléfono de un contacto con teléfono guardado, **cuando** toca el recordatorio, **entonces** sale a ese teléfono.
2. **Dado** una cita de un contacto sin ningún canal al que escribir, **cuando** toca el recordatorio, **entonces** no sale, el historial dice por qué y la agenda lo enseña.
3. **Dado** que el agente reserva por Instagram para un contacto sin teléfono, **cuando** va a confirmar la cita, **entonces** le pide el teléfono, lo guarda en ese contacto y el recordatorio sale por WhatsApp.
4. **Dado** un contacto de Instagram o Messenger, **cuando** se decide a qué teléfono escribirle, **entonces** su identificador de Meta nunca se usa como teléfono.

---

### Historia 4 — La búsqueda de contactos, pieza del cliente (Prioridad: P2)

La búsqueda de contactos y el resumen de cada contacto (nombre, canales, teléfono, @usuario, última actividad) son del cliente, no de Reservas: la misma búsqueda sirve hoy a la agenda y a la Bandeja, y mañana a la pestaña Contactos, sin rehacerla. No hay pestaña nueva en esta spec.

**Por qué esta prioridad**: es lo que hace que este arreglo escale, que es lo que pidió Luis. Sin pantalla nueva, el valor de hoy es la historia 1.

**Prueba independiente**: la misma búsqueda, pedida desde la agenda y desde la Bandeja, devuelve los mismos contactos con la misma forma. Pedida para otro cliente, no devuelve nada de este.

**Escenarios de aceptación**:

1. **Dado** un contacto con conversaciones en WhatsApp, **cuando** se busca, **entonces** el resumen dice su canal, su teléfono, su @usuario si lo tiene y su última actividad.
2. **Dado** una persona con un contacto de WhatsApp y otro de Instagram, **cuando** se busca, **entonces** salen los dos, cada uno con su canal; si al de Instagram se le guardó el teléfono, sale además con WhatsApp entre sus canales.
3. **Dado** que ya existen contactos duplicados por BE-2, **cuando** Auphere lo consulta, **entonces** sabe cuántos hay por cliente, sin que se unan ni se enseñen a los partners.

---

### Historia 5 — Reservas y Bandeja en vivo, sin sorpresas (Prioridad: P2)

Tres fallos de la spec 082:
- **UI-3.** Con la sesión caducada o sin acceso a Reservas, la relectura de Reservas falla sin llevar a iniciar sesión, y la pestaña sigue enseñando datos viejos con un aviso, a veces durante días.
- **UI-4.** El sonido de la Bandeja no se coordina entre pestañas: suena una vez por pestaña abierta, y suena en una pestaña aunque la conversación esté abierta y a la vista en otra.
- **UI-7.** El contador en vivo espera a que paren los mensajes para actualizarse, sin un tiempo máximo: en una ráfaga continua no se mueve.

**Por qué esta prioridad**: los tres están en el paso a producción del PR 77 y los verá cualquiera que deje la consola abierta.

**Prueba independiente**: con dos pestañas de la Bandeja abiertas, un mensaje nuevo suena una sola vez. Una relectura de Reservas con la sesión caducada lleva a iniciar sesión. Con un mensaje cada medio segundo durante un minuto, el contador se actualiza durante la ráfaga.

**Escenarios de aceptación**:

1. **Dado** Reservas abierta y la sesión caducada, **cuando** toca releer, **entonces** la consola lleva a iniciar sesión y vuelve a Reservas después.
2. **Dado** Reservas abierta y el acceso a Reservas retirado, **cuando** toca releer, **entonces** la pantalla dice que ya no tiene acceso y deja de enseñar los datos.
3. **Dado** dos pestañas con la Bandeja, **cuando** entra un mensaje, **entonces** suena una sola vez.
4. **Dado** una conversación abierta y a la vista en una pestaña, **cuando** entra un mensaje en ella, **entonces** no suena en ninguna pestaña.
5. **Dado** mensajes que entran sin parar, **cuando** pasan unos segundos, **entonces** el contador se actualiza sin esperar a que paren.

---

### Historia 6 — Métricas y Consumo que dicen la verdad (Prioridad: P2)

Cinco fallos de la spec 083:
- **BE-3.** En Rendimiento, cualquier actuación del freno cuenta como «la tomó una persona», también cuando solo reintentó la respuesta o usó la de reserva y nadie del equipo intervino.
- **BE-4.** El informe decide si el cliente tiene Reservas por si existe su configuración de reservas, no por si tiene el módulo activado: un cliente sin el módulo sigue viendo Agenda y Recordatorios.
- **UI-5.** En Consumo, el selector de cliente sale de los datos de dinero: si esa lectura falla, no se puede elegir cliente, y con un cliente en la dirección el selector dice «Todos».
- **UI-6.** La dirección vieja del informe redirige desde una pantalla que exige ver clientes, y facturación acaba en el Panel en vez de en Métricas. Probablemente provoca además un error de React.
- **UI-8.** Los nombres de los días en Métricas están fijos en español, también con la consola en inglés.

**Por qué esta prioridad**: son cifras que un partner enseña a su cliente; una cifra que miente cuesta más que una que falta.

**Prueba independiente**: un cliente sin el módulo de Reservas y con su configuración de reservas guardada no ve Agenda ni Recordatorios en Métricas. Una conversación solo frenada no suma a «la tomó una persona».

**Escenarios de aceptación**:

1. **Dado** una conversación en la que el freno reintentó la respuesta y nadie del equipo intervino, **cuando** se calcula Rendimiento, **entonces** no cuenta como tomada por una persona; si el freno la pasó a una persona, sí.
2. **Dado** un cliente con el módulo de Reservas apagado, **cuando** se pinta Métricas, **entonces** no hay Agenda ni Recordatorios, aunque tenga configuración de reservas.
3. **Dado** que falla la lectura de dinero en Consumo, **cuando** se abre el selector, **entonces** se puede elegir cliente igual.
4. **Dado** Consumo con un cliente en la dirección, **cuando** se pinta, **entonces** el selector enseña ese cliente.
5. **Dado** alguien de facturación, **cuando** abre la dirección vieja del informe, **entonces** llega a donde vive ahora, sin pasar por el Panel y sin error.
6. **Dado** la consola en inglés, **cuando** se pinta Métricas, **entonces** los días salen en inglés.

---

### Historia 7 — Cerrojos y una sola cuenta (Prioridad: P3)

Tres cosas que hoy no fallan a la vista y pueden fallar mañana:
- **CSO-1.** Ninguna prueba de aislamiento garantiza que el juez de las pruebas de un agente no vea el prompt ni el conocimiento de otro agente o de otro negocio. Además, el prompt que recibe el juez se busca por la versión, sin comprobar que esa versión sea del agente que se prueba (la RLS lo deja dentro del negocio, pero no dentro del agente).
- **La cuota de canales.** La regla vive en el servicio común, pero Canales del cliente la repite a mano y la lista de canales internos está copiada en otro sitio. Hoy dan el mismo número; si la regla cambia en uno, dejarán de coincidir.
- **La pasada completa del constructor del cliente**, pedida dos veces seguidas (doble clic, dos pestañas), encola y paga dos.

**Por qué esta prioridad**: no hay fallo vivo conocido en los dos primeros. El tercero cuesta dinero solo con un doble clic.

**Prueba independiente**: la prueba de aislamiento nueva del juez pasa. Las pantallas que cuentan canales dan el mismo número que el servicio común. Dos peticiones seguidas de la pasada completa dejan un solo trabajo.

**Escenarios de aceptación**:

1. **Dado** dos negocios con agentes de prompts distintos, **cuando** el juez evalúa una prueba del negocio A, **entonces** lo que recibe no contiene nada del agente ni del negocio B.
2. **Dado** un cliente con WhatsApp, Instagram y el canal interno de pruebas, **cuando** cualquier pantalla dice cuántos números tiene, **entonces** dice lo mismo que el servicio común.
3. **Dado** una pasada completa del constructor en cola o en marcha, **cuando** se vuelve a pedir, **entonces** se devuelve esa y no se encola ni se paga otra.

---

### Casos límite

- **Un teléfono que coincide con dos contactos** (pasa hoy por los duplicados): se usa el más antiguo, como ya hace el worker, y no se unen.
- **Elegir un contacto y escribir un teléfono que ya es de otro contacto**: la cita va al elegido, con ese teléfono en la cita, pero no se le guarda al contacto (sería el de otra persona). La consola lo dice.
- **Una cita vieja de un contacto de Instagram o Messenger sin teléfono**: no hay a dónde avisar; no sale ningún aviso y la agenda lo enseña en esa cita (4.2).
- **Un contacto que se elige y entre tanto se borra** (retención de datos de Meta): crear la cita falla con un mensaje claro, sin crear nada.
- **Un contacto de otro cliente** mandado a mano a la API: se responde igual que si no existiera (garantía 8: sin oráculo de enumeración).
- **La búsqueda sin coincidencias**: se crea la cita como hoy, con nombre y teléfono, y la regla de la historia 2 decide el contacto.
- **Quien no puede ver la Bandeja del cliente** (el partner con el acceso de la spec 056, o una persona del cliente sin el módulo): no se le ofrecen contactos. El campo funciona como hoy (nombre y teléfono) y no se dice que falta nada (§V).
- **Un número que solo parece mexicano**: la equivalencia vale solo para `52` más 10 cifras frente a `521` más las mismas 10.
- **La app Auphere Customers**: crea citas con la misma API. Su pantalla no cambia en esta spec (ver Supuestos), pero la regla única la protege igual de los duplicados.

## Requisitos *(obligatorio)*

### Requisito 1 — Una sola regla para encontrar a una persona

**Historia de usuario:** Como negocio, quiero que cada persona sea un solo contacto, entre por donde entre, para que sus citas, sus conversaciones y sus avisos estén juntos.

#### Criterios de aceptación

1. El sistema DEBE encontrar a la persona con la misma regla al recibir un mensaje, al crear una cita, al apuntar en la lista de espera y al registrar una llegada sin cita: por su BSUID si lo hay; si no, por su teléfono, comparándolo con el teléfono guardado del contacto y con su identificador; si no, por su identificador; y si no la encuentra, un contacto nuevo.
2. WHEN se compara un teléfono THEN el sistema DEBE tratar como el mismo número sus formas con o sin `+`, espacios, guiones o paréntesis, y las formas `52` y `521` de un mismo móvil de México.
3. IF un teléfono coincide con más de un contacto THEN el sistema DEBE usar el más antiguo, y NO DEBE unir los contactos.
4. El sistema NO DEBE reescribir nunca el identificador de un contacto ni unir dos contactos existentes por su cuenta (spec 050, D2).
5. IF dos números no son formas del mismo según 1.2 THEN el sistema NO DEBE resolverlos al mismo contacto (garantía 8).
6. WHEN se crea un contacto nuevo desde Reservas con un teléfono THEN el sistema DEBE guardarlo también como su teléfono, además de como identificador.

### Requisito 2 — Elegir el contacto en Reservas

**Historia de usuario:** Como persona del equipo, quiero elegir al cliente entre los contactos que ya existen al crear una cita, para que la cita vaya a quien ya habla con el negocio.

#### Criterios de aceptación

1. WHERE quien crea la cita puede ver la Bandeja del cliente EL campo de cliente de «Nueva cita», de «Apuntar en la lista de espera» y de «Llegada sin cita» DEBE ofrecer, mientras se escribe, los contactos del cliente que coinciden por nombre, teléfono o @usuario, cada uno con el icono de su canal y su teléfono o @usuario, los de actividad más reciente primero, como mucho 8.
2. WHEN se elige un contacto y se crea la cita o la entrada THEN el sistema DEBE dejarla en ese contacto.
3. IF no se elige ningún contacto THEN el sistema DEBE resolver el contacto con el Requisito 1 a partir del teléfono escrito; sin teléfono, la cita queda sin contacto, como hoy.
4. IF se elige un contacto sin teléfono THEN el teléfono DEBE ser obligatorio para crear la cita o la entrada de la lista de espera, y la consola DEBE pedirlo junto al campo. En «Llegada sin cita» es opcional: la persona ya está en el local.
5. WHEN se elige un contacto sin teléfono y se escribe uno que no es de otro contacto THEN el sistema DEBE guardarlo como teléfono del contacto elegido.
6. IF se elige un contacto y el teléfono escrito ya es de otro contacto THEN el sistema DEBE dejar la cita en el elegido con ese teléfono en la cita, NO DEBE guardárselo al contacto, y la consola DEBE decirlo.
7. IF el contacto mandado no existe o no es del cliente THEN el sistema DEBE rechazar la cita con la misma respuesta en los dos casos, y NO DEBE crear nada.
8. WHERE quien crea la cita no puede ver la Bandeja del cliente EL campo DEBE funcionar como hoy, con nombre y teléfono, sin ofrecer contactos.
9. Las herramientas del agente NO DEBEN aceptar un contacto como argumento (garantía 8); elegir un contacto solo existe para las personas del equipo en la consola y la app.

### Requisito 3 — «Crear cita» desde la conversación

**Historia de usuario:** Como persona del equipo que atiende la Bandeja, quiero crear la cita desde la conversación, para no tener que buscar al cliente.

#### Criterios de aceptación

1. WHERE el cliente tiene Reservas y quien mira puede crear citas EL panel del contacto de una conversación DEBE ofrecer «Crear cita».
2. WHEN se pulsa «Crear cita» THEN la consola DEBE abrir «Nueva cita» con el contacto de esa conversación ya elegido, y el resto como en Reservas.
3. WHERE el cliente no tiene Reservas EL panel NO DEBE ofrecer «Crear cita».

### Requisito 4 — Por dónde se le escribe a cada persona

**Historia de usuario:** Como negocio, quiero que los avisos lleguen a mis clientes al teléfono que se les conoce, para que no se pierdan recordatorios.

#### Criterios de aceptación

1. El sistema DEBE decidir a qué teléfono escribir a una persona con una sola regla, la misma para todos los avisos de Reservas y para el agente al reservar: el teléfono de la cita si lo hay; si no, el teléfono guardado del contacto; si no, su identificador solo si es un teléfono de WhatsApp.
2. IF no hay por dónde escribir THEN el aviso NO DEBE salir, el historial de la cita DEBE decir que no había canal, y la agenda DEBE enseñarlo en esa cita.
3. El sistema NO DEBE usar como teléfono el identificador de Meta de un contacto de Instagram o de Messenger, ni un BSUID.
4. WHEN el agente va a confirmar una cita para el contacto del turno y ese contacto no tiene teléfono THEN DEBE pedírselo antes de confirmar, y el sistema DEBE guardarlo en ese contacto, nunca en otro (garantía 8). IF ese teléfono ya es de otro contacto THEN el sistema DEBE ponerlo solo en la cita, y el agente NO DEBE decir al cliente que el número es de otra persona (sin oráculo de enumeración).
5. Los avisos de Reservas NO DEBEN salir por Instagram ni por Messenger.

### Requisito 5 — La búsqueda de contactos, como pieza del cliente

**Historia de usuario:** Como Auphere, quiero que la búsqueda y el resumen de un contacto sean del cliente, para que la futura pestaña Contactos los use sin rehacerlos.

#### Criterios de aceptación

1. El sistema DEBE ofrecer una búsqueda de contactos del cliente, independiente de Reservas, que devuelva de cada contacto su nombre, sus canales, su teléfono, su @usuario y su última actividad.
2. La búsqueda DEBE devolver solo contactos del cliente de la sesión (garantía 1) y solo a quien puede ver su Bandeja.
3. WHEN una pantalla necesita elegir o enseñar un contacto THEN DEBE usar esa búsqueda y ese resumen, no una consulta propia.
4. WHERE una persona tiene un contacto por canal EL sistema NO DEBE unirlos; la búsqueda los enseña por separado, cada uno con sus canales. Un contacto con teléfono guardado tiene también las conversaciones de WhatsApp de ese número (aclaración del teléfono).
5. El sistema NO DEBE unir ni ocultar los contactos duplicados que ya existen.
6. Auphere DEBE poder saber, con una consulta de solo lectura, cuántos contactos de cada cliente comparten el mismo teléfono (con las equivalencias de 1.2). El resultado no se enseña a los partners.

### Requisito 6 — Reservas y Bandeja en vivo

**Historia de usuario:** Como persona del equipo que deja la consola abierta, quiero que lo que veo sea cierto y que el sonido avise una vez, para fiarme de la pantalla.

#### Criterios de aceptación

1. IF la relectura de Reservas falla porque la sesión caducó THEN la consola DEBE llevar a iniciar sesión y volver a Reservas al entrar (UI-3).
2. IF la relectura de Reservas falla porque ya no hay acceso a Reservas THEN la consola DEBE decirlo y dejar de enseñar los datos (UI-3).
3. WHEN entra un mensaje con varias pestañas de la Bandeja abiertas THEN el sonido DEBE sonar una sola vez (UI-4).
4. WHILE la conversación de un mensaje está abierta y a la vista en alguna pestaña, el sistema NO DEBE hacer sonar el aviso en ninguna (UI-4).
5. WHILE entran mensajes sin parar, el contador en vivo DEBE actualizarse como mucho cada pocos segundos, sin esperar a que paren (UI-7).

### Requisito 7 — Métricas y Consumo

**Historia de usuario:** Como partner, quiero que las cifras que enseño a mi cliente sean ciertas, para no tener que explicarlas.

#### Criterios de aceptación

1. WHEN se calcula Rendimiento THEN una actuación del freno DEBE contar como «la tomó una persona» solo si el freno pasó la conversación a una persona, y NO DEBE contar cuando solo reintentó la respuesta o usó la de reserva (BE-3).
2. El informe DEBE decidir si el cliente tiene Reservas por si tiene el módulo activado, no por si tiene configuración de reservas (BE-4).
3. IF falla la lectura de dinero en Consumo THEN el selector de cliente DEBE seguir funcionando (UI-5).
4. WHERE Consumo se abre con un cliente en la dirección EL selector DEBE enseñar ese cliente (UI-5).
5. WHEN alguien con cualquier rol que puede ver Métricas abre la dirección vieja del informe THEN DEBE llegar a Métricas sin pasar por otra pantalla y sin error (UI-6).
6. Los nombres de los días en Métricas DEBEN salir en el idioma de la consola (UI-8).

### Requisito 8 — Cerrojos y una sola cuenta

**Historia de usuario:** Como Auphere, quiero que el aislamiento del juez esté probado, que la cuota de canales se cuente en un solo sitio y que un doble clic no pague dos veces.

#### Criterios de aceptación

1. Una prueba en `tests/isolation/` DEBE comprobar que lo que recibe el juez de una prueba no contiene el prompt ni el conocimiento de otro agente ni de otro negocio (CSO-1, garantía 7).
2. El prompt que recibe el juez DEBE ser de una versión del agente que se prueba. IF la versión de una pasada no es de ese agente THEN la pasada DEBE fallar (`version_of_another_agent`) sin llamar al modelo ni al juez (CSO-1). *Enmienda del 2026-11-29, al implementar: la revisión de seguridad vio que el agente también respondería con esa versión, así que no basta con quitarle el prompt al juez.*
3. Toda pantalla o regla que cuente los números conectados de un cliente, o que decida qué canales son internos, DEBE usar el servicio común de la cuota, y DEBE dar el mismo resultado que él.
4. IF el cliente ya tiene una pasada completa del constructor en cola o en marcha THEN pedir otra DEBE devolver esa y NO DEBE encolar ni pagar otra.

### Entidades clave

- **Contacto** (hoy, `customers`): una persona que habla con el negocio, por un canal. Es del cliente: `tenant_id`, con RLS forzada. Tiene un identificador fijo y, aparte, su BSUID, su teléfono y su @usuario cuando Meta los da. Esta spec no añade tablas: decide cómo se encuentra, cómo se busca y a qué teléfono se le escribe.
- **Cita** (`reservations`) y **entrada de la lista de espera**: del cliente (`tenant_id`, RLS). Apuntan a un contacto, que tiene que ser del mismo cliente.
- **Aviso de Reservas** (el outbox): del cliente. Esta spec cambia a quién se le manda, no cuándo ni cuántos.

## Criterios de éxito *(obligatorio)*

- **CE-001**: una cita creada eligiendo un contacto de Instagram, Messenger o WhatsApp no crea ningún contacto nuevo, y el freno no bloquea la confirmación del agente para esa cita.
- **CE-002**: en staging, ninguna de cien citas creadas con teléfonos de contactos que ya existen (con BSUID, o con `52` frente a `521`) crea un contacto duplicado.
- **CE-003**: un cliente de WhatsApp con BSUID y teléfono guardado recibe el recordatorio de su cita, y toda cita nueva de un contacto de Instagram o Messenger tiene un teléfono al que avisar.
- **CE-004**: encontrar a un contacto al crear una cita lleva menos de 10 segundos y no hace falta escribir más de tres letras de su nombre o cuatro cifras de su teléfono.
- **CE-005**: con dos pestañas abiertas, cada mensaje nuevo suena una vez; con la sesión caducada, Reservas lleva a iniciar sesión en la siguiente relectura.
- **CE-006**: las cifras de Métricas de Rendimiento y del módulo de Reservas coinciden con un recuento a mano en un cliente de prueba.
- **CE-007**: la futura pestaña Contactos puede listar y buscar contactos con la búsqueda de esta spec, sin cambiarla. Se comprueba en el plan, contra una lista escrita de lo que esa pestaña va a necesitar.

## Fuera de alcance

- **La pestaña Contactos** (lista, ficha, comportamiento, segmentos, recordatorios personalizados) — lo pidió Luis para más adelante; esta spec deja la base.
- **Unir contactos**, ni automáticamente ni a mano: la automática la prohíbe la spec 050 (D2), porque dos personas distintas en un contacto son una fuga dentro del negocio (garantía 8); los duplicados de hoy se cuentan y se dejan (aclaración del 2026-11-29).
- **Vincular los contactos de la misma persona en canales distintos** — lo gestiona Luis (aclaración del 2026-11-29).
- **Avisos por Instagram o Messenger** — se decidió pedir el teléfono (aclaración del 2026-11-29).
- **Medir el sobrecoste de caché del copiloto** — es una medida, no un arreglo; va aparte.
- **Comprobar la partida «Construcción y pruebas» al gastar en vez de al encolar** — cambio de arquitectura del medidor, con su propia spec.
- **Otros países con formas distintas del mismo número** (Argentina, `54`/`549`, es la candidata) — solo México, el visto; una equivalencia equivocada junta a dos personas, así que cada país entra cuando se vea y se compruebe.
- **Avisos fuera de Reservas** (difusiones, conversiones de anuncios) — ya tienen su propia forma de elegir destinatario.

## Supuestos

- La app Auphere Customers crea citas con la misma API que la consola. **En esta spec la app no cambia** (decidido en el plan, research R8): sigue con nombre y teléfono, la regla del Requisito 1 la protege igual de los duplicados, y solo se regenera su OpenAPI.
- Quien puede ver la Bandeja de un cliente es quien ya puede hoy: las personas del cliente con el módulo de Bandeja y el equipo del partner que la tiene permitida. Esta spec no cambia permisos.
- El freno de la spec 080 no cambia: basta con que la cita esté en el contacto de la conversación.
- Los hallazgos de la parte B se comprobaron contra `develop` `92363166` el 2026-11-29. Si alguno ya está arreglado al planificar, se quita de la spec.
