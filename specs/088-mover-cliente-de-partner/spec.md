# Especificación: Mover un cliente de partner

**Rama**: `088-mover-cliente-de-partner` · **Creada**: 2026-12-02 · **Estado**: Aprobada por Luis el 2026-12-03, incluidas las decisiones de Clarifications. Enmendada el mismo día por su decisión sobre las personas del cliente (3.2, 3.3 y el escenario 3 de la historia 1; `research.md` I23)

**Entrada**: Luis, 2026-12-02, tras la reunión con Elias (Amacrux): Mouna tiene que pasar de «Amacrux - DEMO» a «amacrux» y consumir de la bolsa que amacrux le asigne. Sus palabras: «tu de hacer la migración a amacrux de forma efectiva» y «asegurate que no se pierda ningun dato del cliente en el traspaso». Hoy no existe una forma de mover un cliente de partner.

## Encabezado Auphere *(obligatorio)*

| Campo | Valor |
|---|---|
| **Superficie de confianza** | `0`: el panel de operadores y la API que ya usa (la pestaña Facturación del cliente). No abre ninguna superficie: arregla un campo que ya existe y hoy deja el cliente a medias. |
| **Garantías de aislamiento tocadas** | **1 (RLS), en su eje de partner.** El traslado cambia qué partner alcanza al cliente. Desde el traslado, la consola, las claves de API, las máquinas emparejadas y el Companion del partner de origen pierden al cliente, y los del destino lo ganan. La prueba barre todas las rutas de la consola con los dos partners, en vez de enumerar las conocidas. **2 (lista blanca de herramientas), rozada:** tras el traslado, los conectores que el agente puede usar los decide el destino (spec 060), que solo puede quitar. La vista previa lo avisa antes. **8 (cliente final dentro del tenant): no se toca.** Ningún dato cambia de tenant; las personas del cliente siguen viendo solo su negocio. |
| **Nota de KB que la justifica** | `[[research/2026-12-02-mover-cliente-de-partner]]` en `/Users/lmatos/Work/Auphere/nexus/` |
| **Qué se mide** | **Nada nuevo.** No hay llamadas al modelo ni herramientas de pago. Cambia **quién paga**: desde el traslado, el destino. |

## Por qué

Mouna («Amigable Cobro») cuelga hoy del partner de pruebas «Amacrux - DEMO». Su dueño real es «amacrux», que la gestionará y le pagará el consumo desde su bolsa. Al preparar el traslado aparecieron tres cosas:

1. **No hay forma de hacerlo.** El campo «Partner» de Facturación solo cambia uno de los dos registros que dicen de quién es un cliente. El vínculo con un partner se puede crear, pero no quitar.
2. **Cada parte del sistema pregunta distinto.** El saldo del turno, la medición que cobra y los conectores por partner consultan esos dos registros en órdenes distintos, y la medición además lo recuerda sin caducidad. Con el campo cambiado a medias, el turno mira un partner, el cobro va a otro y los conectores obedecen a un tercero.
3. **Un cambio solo de los dos registros rompe más de lo que arregla.** Comprobado en el código:
   - la puerta del turno solo ve la bolsa si la bolsa lleva el partner nuevo, así que el agente se calla; según el barrido, la consola enseña el saldo igualmente;
   - las personas del propio cliente pierden el acceso;
   - quitar el vínculo viejo borra en cascada los flujos de trabajo del partner de origen sobre ese cliente;
   - las claves de API del origen ligadas al cliente siguen pudiendo enviar mensajes.

   Y el alta de un cliente desde el panel ya deja hoy un cliente a medias: escribe el partner en el cliente, pero no crea el vínculo.

   El inventario completo, con lo leído y lo solo buscado, está en la sección «Barrido» de la nota de KB. El plan lo verifica antes de apoyarse en él.

El campo «Partner» de Facturación es el flujo que ya existe para este concepto. Esta spec lo convierte en un traslado completo, sin abrir una pantalla nueva.

## Clarifications

### Session 2026-12-02

Decisiones de Luis:

- P: ¿Adónde va Mouna? → R: A amacrux, en minúscula. Hay tres partners con nombres parecidos; el id está en la nota de la KB del traslado.
- P: ¿Qué pasa con el consumo y la suscripción anteriores al traslado? → R: Los cobra Luis por fuera. El traslado no recalcula ni mueve nada del pasado.
- P: ¿Se mueven a amacrux el saldo de DEMO (62,67) y la asignación de 12,00? → R: No. Los puso Auphere y se quedan en DEMO.
- P: ¿Sigue el plan de 75 $/mes? → R: No. Mouna paga su consumo con la bolsa que le asigne amacrux. El plan se quita con el campo «Plan» de la misma pestaña, el día del traslado.
- P: ¿Qué no puede perderse? → R: Ningún dato del cliente.
- P: ¿Con qué modelo queda el agente? → R: Al trasladarla pasa a Haiku 5.5, el modelo por defecto, y las pruebas se hacen con ese modelo. Se cambia con el ajuste de modelo del agente que ya existe. No es un requisito de esta spec: es un paso del procedimiento (`quickstart.md`).

Tomadas con criterio y confirmadas por Luis al aprobar la spec (2026-12-03):

- P: ¿Se puede dejar sin partner a un cliente que tiene uno? → R: No desde este flujo, y la pantalla dice por qué. Un cliente directo no tiene bolsa de la que cobrar, y no hay ningún caso que lo pida.
- P: ¿Y si el destino todavía cobra con las asignaciones antiguas en vez de bolsas? → R: Se rechaza. Crear una asignación en el destino puede devolver a todos sus clientes al cobro antiguo.
- P: ¿Las claves de API del origen ligadas al cliente se mueven o se revocan? → R: Se revocan. Son credenciales del origen; el destino crea las suyas.
- P: ¿Qué referencia lleva el cliente en el destino? → R: La misma que en el origen. Si está ocupada, el operador escribe otra en la vista previa.
- P: ¿Quién emite el recibo del mes del traslado? → R: El destino, entero, el día 1 del mes siguiente. Para Mouna: el de diciembre lo emite amacrux el 1 de enero. No se prorratea.
- P: ¿Se puede anular un pago manual anterior al traslado? → R: No, después del traslado ya no. Cualquier corrección de un pago del pasado se hace antes de trasladar.
- P: ¿Qué pasa con el alta de un cliente desde el panel? → R: Pasa a escribir los dos registros. Los clientes nuevos de un partner aparecen en su consola, y hoy no aparecen.
- P: ¿Quién paga el turno que está en curso al confirmar? → R: El destino.
- P: ¿Qué se rechaza en vez de construirse? → R: Los paquetes de flujos de trabajo del origen sobre el cliente y una membresía de servicio pagada desde la cartera del partner. Hay que quitarlos antes del traslado.
- P: ¿Entra el aviso al apagar el consumo ilimitado con saldo cero (requisito 8)? → R: Sí. Es alcance añadido, pequeño: lo que dejó a Mouna sin responder en septiembre.

### Session 2026-12-03

Decisión de Luis tras `/cso` (su hallazgo MEDIUM: las personas que invitó el equipo del origen seguían entrando por el destino):

- P: ¿Quién entra al cliente tras el traslado? → R: «Solo el partner y los usuarios del partner pueden entrar al cliente, sigue la misma logica que existe».
- P: «Ninguna persona del cliente entra tras el traslado; amacrux tiene que volver a invitar a la gente de Mouna. Se enmiendan 3.2 y 3.3». → R: «Todas fuera, se reinvitan». Las personas, sus invitaciones pendientes y sus teléfonos de la app se cierran, y sus sesiones también. El destino las vuelve a invitar por la vía que ya existe (la pestaña Acceso del cliente en su consola). Lo demás viaja igual: los datos, el historial de avisos y la configuración de la consola del cliente.

### Session 2026-12-04

- P: «¿Confirmas que una persona retirada se puede reinvitar a su mismo cliente?» → R: «Sí, confirmo». Criterio 3.7: vale también fuera del traslado; al aceptar, la persona recupera el acceso.

## Escenarios de usuario y pruebas *(obligatorio)*

### Historia 1 — Trasladar un cliente sin perder nada (Prioridad: P1)

Un operador abre la Facturación de Mouna, elige «amacrux» en «Partner» y ve la vista previa:
- qué viaja con el cliente y qué se cierra en DEMO;
- cuántas personas de Mouna pierden el acceso y tendrá que volver a invitar amacrux;
- que el agente seguirá respondiendo porque tiene el consumo ilimitado encendido;
- los conectores o modelos que amacrux no permite, si los hay.

Confirma, y Mouna queda en amacrux en una sola operación. Las conversaciones, los contactos, el agente, los canales y el conector siguen igual. La gente de amacrux ve a Mouna en su consola y la de DEMO deja de verla.

**Por qué esta prioridad**: sin esto no hay traslado. Es lo que Luis pidió.

**Prueba independiente**: dos casos.
- Un origen que cobra de bolsas y un cliente con conversaciones, personas, clave de API y bolsa con saldo.
- Un origen que cobra con asignaciones antiguas y un cliente sin bolsa, que es el caso de Mouna.

En los dos:
- se traslada a un destino que cobra de bolsas;
- se comprueba que los recuentos del cliente no cambian;
- la consola del origen no lo encuentra y la del destino sí;
- la clave del origen ya no envía;
- el saldo volvió al origen.

**Escenarios de aceptación**:

1. **Dado** un cliente de A con 500 conversaciones, **cuando** el operador lo traslada a B, **entonces** el cliente sigue teniendo 500 conversaciones, los mismos agentes, canales y conectores, y su historial de auditoría añade una línea con quién, desde qué partner, a cuál y cuándo.
2. **Dado** un cliente con bolsa de 20,00 en A, **cuando** se traslada a B, **entonces** A recupera 20,00 en su cuenta con su movimiento, y la bolsa del cliente queda en B a cero.
3. **Dado** un cliente cuyas personas entran en su consola y en la app móvil, **cuando** se traslada, **entonces** ninguna sigue entrando: sus sesiones y sus teléfonos se cierran y sus invitaciones pendientes dejan de servir. **Cuando** el destino invita a una por la vía de siempre y ella acepta, **entonces** entra y ve los avisos que ya tenía. *(Enmendado el 2026-12-03 por decisión de Luis: «Solo el partner y los usuarios del partner pueden entrar al cliente, sigue la misma logica que existe»; «Todas fuera, se reinvitan». Antes decía que seguían entrando sin una invitación nueva.)*
4. **Dado** que A tenía una clave de API ligada al cliente, **cuando** se traslada, **entonces** esa clave deja de funcionar.
5. **Dado** un cliente sin bolsa cuyo origen cobra con asignaciones antiguas, **cuando** se traslada, **entonces** la asignación del origen queda como estaba, el destino puede asignarle saldo desde su consola y la puerta del turno lee esa bolsa.
6. **Dado** un fallo a mitad del traslado, **cuando** el operador vuelve a la pestaña, **entonces** el cliente está exactamente como antes y la pantalla dijo por qué falló.

---

### Historia 2 — El cliente consume de la bolsa del destino (Prioridad: P1)

Tras el traslado, el destino asigna saldo a la bolsa del cliente desde su consola. El operador apaga el consumo ilimitado. Desde ese turno, cada respuesta del agente descuenta de la bolsa en el destino, y el partner de origen no recibe ningún cargo.

**Por qué esta prioridad**: es el objetivo de negocio («consuma de la bolsa directa de amacrux»).

**Prueba independiente**: tras trasladar un cliente, se procesa uso suyo y se comprueba dónde se apunta:
- con el consumo ilimitado encendido, como absorbido en el destino;
- apagado, como descuento de la bolsa en el destino;
- en ningún caso en el origen, aunque el proceso que mide estuviera en marcha desde antes del traslado.

**Escenarios de aceptación**:

1. **Dado** un cliente recién trasladado con consumo ilimitado, **cuando** el agente responde, **entonces** el consumo queda como absorbido en el destino y el libro del origen no recibe nada.
2. **Dado** que el destino asignó 10,00 a la bolsa y el operador apagó el ilimitado, **cuando** el agente responde, **entonces** la bolsa del destino baja y el turno no se bloquea.
3. **Dado** un cliente con el ilimitado encendido y la bolsa a cero, **cuando** el operador va a apagar el ilimitado, **entonces** el panel le avisa de que el agente dejará de responder y le pide confirmación.

---

### Historia 3 — Lo que no se puede trasladar se dice antes (Prioridad: P2)

Si el traslado no es posible, la vista previa lo dice con el motivo y no ofrece confirmar. Pasa, por ejemplo, cuando el origen tiene flujos de trabajo sobre el cliente o cuando el destino aún no cobra de bolsas.

**Por qué esta prioridad**: protege los datos del partner de origen y el cobro del destino. En el caso de Mouna se espera que no salte ninguno.

**Prueba independiente**: un caso por motivo de rechazo. En cada uno, nada cambia y la pantalla nombra el motivo.

**Escenarios de aceptación**:

1. **Dado** que A tiene un paquete de flujos de trabajo sobre el cliente, **cuando** el operador elige B, **entonces** la vista previa dice que hay que quitar antes ese paquete y no deja confirmar.
2. **Dado** un destino que cobra con asignaciones antiguas, **cuando** el operador lo elige, **entonces** la vista previa lo rechaza con el motivo.
3. **Dado** un cliente con partner, **cuando** el operador elige «Auphere (directo, sin partner)», **entonces** el panel lo rechaza con el motivo.

---

### Casos límite

- **El cliente parte de un estado incoherente.** Pasa cuando los registros apuntan a partners distintos, o cuando solo existe el partner del cliente sin vínculo, como deja hoy el alta desde el panel. El traslado lo deja coherente con el destino, y la vista previa nombra la incoherencia que corrige. Guardar Facturación con el mismo partner también la repara.
- **La referencia del cliente ya existe en el destino.** La vista previa pide otra y no deja confirmar hasta tenerla.
- **El destino está en su tope de clientes.** Se rechaza con el motivo.
- **Un turno del agente está en curso al confirmar.** Su consumo lo paga el destino. Nada que se mida después de confirmar se cobra al origen.
- **Un pago manual registrado antes del traslado se intenta anular después.** Se rechaza con el motivo: hoy se revertiría contra el destino.
- **El cliente tiene una membresía de servicio pagada desde la cartera del partner.** Se rechaza: el cobro de la membresía saltaría al destino a mitad de periodo.
- **Un aviso de saldo bajo del cliente ya salió este mes desde el origen.** El del destino sale igualmente.
- **El origen vuelve a crear un cliente con la misma referencia.** Funciona, o falla con un mensaje claro. Nunca deja un cliente a medias.
- **Una persona del cliente es también miembro de un partner.** La invariante lo impide al invitar, pero los datos pueden traerlo. El traslado cierra su acceso de persona del cliente y no su sesión del partner.
- **La capacidad no existe para quien no puede editar Facturación.** El campo no aparece; no hay botón apagado (constitución §V).

## Requisitos *(obligatorio)*

### Requisito 1 — Un solo flujo: el campo «Partner» de Facturación

**Historia de usuario:** Como operador de Auphere, quiero cambiar el partner de un cliente desde el campo que ya uso, para no dejarlo nunca a medias.

#### Criterios de aceptación

1. WHEN un operador elige otro partner para un cliente que ya tiene uno THEN el sistema DEBE mostrar la vista previa del traslado (requisito 6), y NO DEBE aplicar nada hasta que el operador la confirme.
2. WHEN se asigna partner a un cliente que no tiene ninguno, incluido el alta de un cliente THEN el sistema DEBE dejarlo vinculado al partner de forma completa, con los dos registros de pertenencia y una referencia propuesta a partir del cliente. El operador puede cambiar la referencia en Facturación; en el alta se usa la propuesta. A la asignación solo se le aplican los rechazos 7.3 y 7.5: un partner que aún cobra con asignaciones antiguas puede recibir clientes nuevos.
3. IF un operador intenta dejar sin partner a un cliente que tiene uno THEN el sistema DEBE rechazarlo con el motivo, y NO DEBE cambiar nada.
4. IF se intenta vincular a un segundo partner un cliente que ya tiene uno, por cualquier camino THEN el sistema DEBE rechazarlo e indicar que se use el traslado.
5. El sistema DEBE permitir el traslado solo a quien puede editar la Facturación del cliente.
6. WHEN se confirma un traslado THEN el sistema DEBE añadir al historial de auditoría del cliente quién lo hizo, desde qué partner, a cuál y cuándo.

### Requisito 2 — Todo o nada, y un solo partner

**Historia de usuario:** Como operador, quiero que el traslado sea una operación entera, para que el cliente nunca quede repartido entre dos partners.

#### Criterios de aceptación

1. WHEN se confirma un traslado THEN el sistema DEBE aplicar juntos todos los cambios de los requisitos 3 y 4, o ninguno.
2. IF el traslado falla en cualquier paso THEN el cliente DEBE quedar exactamente como estaba, y el operador DEBE ver el motivo.
3. El sistema DEBE dejar al cliente, tras un traslado o una asignación, perteneciendo a un solo partner. Da igual quién lo pregunte: el turno del agente, la medición, los conectores, la consola del partner o la de las personas del cliente.
4. WHERE el cliente parte de un estado incoherente EL sistema DEBE dejarlo coherente con el destino y nombrar en la vista previa la incoherencia que corrige. Es incoherente cuando:
   - los registros de pertenencia nombran a partners distintos;
   - o existe el partner del cliente sin ningún vínculo.

   Un cliente con solo el vínculo se cobra y se ve bien, así que no cuenta como incoherente.
5. WHEN un operador guarda Facturación con el mismo partner en un cliente incoherente THEN el sistema DEBE completar o corregir sus registros como en una asignación, y decir qué ha reparado.

### Requisito 3 — Lo que viaja con el cliente: ningún dato se pierde

**Historia de usuario:** Como Luis, quiero que el traslado no pierda nada del cliente, para que su negocio siga igual al día siguiente.

#### Criterios de aceptación

1. WHEN se traslada un cliente THEN sus conversaciones, contactos, canales, agentes y su configuración, conectores y credenciales, conocimiento, reservas, datos del negocio e historial de auditoría DEBEN quedar intactos, con los mismos recuentos antes y después.
2. WHEN se traslada un cliente THEN ninguna de sus personas DEBE seguir entrando, ni en la consola ni en la app móvil: sus accesos, sus sesiones y sus teléfonos se cierran, y sus invitaciones pendientes dejan de servir. El destino las vuelve a invitar por la vía que ya existe; la configuración de la consola del cliente viaja con él. *(Enmendado el 2026-12-03, decisión de Luis: «Solo el partner y los usuarios del partner pueden entrar al cliente, sigue la misma logica que existe»; «Todas fuera, se reinvitan». Antes: «DEBEN seguir entrando a través del destino sin una invitación nueva».)*
3. WHEN una persona del cliente trasladado vuelve a entrar por una invitación del destino THEN los avisos que el cliente ya había recibido DEBEN seguir en su campana. *(Enmendado el 2026-12-03 con 3.2: los avisos viajan con el cliente y se ven al volver a entrar.)*
4. WHEN se traslada un cliente que tiene bolsa THEN la bolsa DEBE pasar al destino con saldo cero. Si no tiene, el destino DEBE poder crearle una al asignarle saldo, y la puerta del turno DEBE leerla.
5. WHEN se traslada un cliente THEN su referencia en el destino DEBE ser la que tenía en el origen, o la que el operador escriba en la vista previa si esa está ocupada.
6. El traslado NO DEBE cambiar el consumo ilimitado del cliente.
7. WHEN el partner que tiene hoy un cliente invita a una persona retirada de ese mismo cliente, por un traslado o a mano, THEN la invitación DEBE poder enviarse y, al aceptarla con su cuenta de siempre, esa persona DEBE volver a entrar. Siguen rechazados, como antes, una persona activa, una de otro cliente y un miembro de un partner. *(Añadido el 2026-12-03 al aplicar I23 y confirmado por Luis el 2026-12-04: a «¿Confirmas que una persona retirada se puede reinvitar a su mismo cliente?» respondió «Sí, confirmo». Vale también fuera del traslado. Sin esta regla nadie podría volver a invitar a la gente de Mouna: antes, una persona retirada daba `already_member`.)*

### Requisito 4 — Lo que se queda con el origen o se cierra

**Historia de usuario:** Como partner de origen, quiero conservar lo que es mío y que nadie use después mis credenciales sobre un cliente que ya no gestiono.

#### Criterios de aceptación

1. WHEN se traslada un cliente con saldo en su bolsa THEN ese saldo DEBE volver a la cuenta del origen, con su movimiento en el libro del origen.
2. WHEN se traslada un cliente THEN la asignación antigua del origen para ese cliente, si existe, NO DEBE tocarse, y NO DEBE crearse ninguna en el destino.
3. WHEN se traslada un cliente THEN el historial de consumo, los movimientos, los recibos, los tickets y las conversaciones del Companion del origen DEBEN quedarse con el origen.
4. WHEN se traslada un cliente THEN las claves de API del origen ligadas a ese cliente DEBEN quedar revocadas.
5. WHEN se traslada un cliente THEN las máquinas emparejadas del origen DEBEN dejar de estar enlazadas con él.
6. WHEN se ha trasladado un cliente THEN la consola, las claves de API, las máquinas y el Companion del origen NO DEBEN poder ver ni actuar sobre él, y los del destino SÍ DEBEN poder.

### Requisito 5 — El cobro sigue al cliente

**Historia de usuario:** Como partner de destino, quiero que el consumo del cliente salga de mi bolsa desde el traslado, y como partner de origen, no pagar nada de después.

#### Criterios de aceptación

1. WHEN se confirma un traslado THEN todo uso del cliente que la medición procese desde ese momento DEBE apuntarse en el destino, y nada en el origen.
2. WHILE el cliente tenga el consumo ilimitado encendido, su uso DEBE apuntarse como absorbido en el destino.
3. WHILE el cliente no tenga el consumo ilimitado, cada turno DEBE descontar de su bolsa en el destino, y la puerta del turno DEBE leer esa misma bolsa.
4. IF se intenta anular un pago manual registrado antes del traslado THEN el sistema DEBE rechazarlo con el motivo.

### Requisito 6 — Una vista previa que no miente

**Historia de usuario:** Como operador, quiero ver antes de confirmar qué va a pasar, sobre todo si el agente seguirá respondiendo.

#### Criterios de aceptación

1. Antes de confirmar, el sistema DEBE mostrar:
   - el origen, el destino y la referencia;
   - lo que viaja con el cliente;
   - lo que se cierra: cuántas claves y máquinas, cuántas personas, invitaciones pendientes y teléfonos de la app pierden el acceso (3.2), y el saldo que vuelve al origen;
   - si el agente seguirá respondiendo tras el traslado: sí, por el consumo ilimitado; o no hasta que el destino asigne saldo.
2. La vista previa DEBE listar lo que el destino no permite y el cliente usa hoy: conectores, modelos de sus agentes y betas de canal. No bloquea.
3. La vista previa DEBE decir que el recibo del mes en curso lo emitirá el destino.
4. IF hay un motivo de rechazo (requisito 7) THEN la vista previa DEBE mostrarlo, y NO DEBE ofrecer confirmar.

### Requisito 7 — Lo que se rechaza, con su motivo

**Historia de usuario:** Como operador, quiero que lo que no se puede trasladar sin romper algo se diga antes, en vez de romperse.

#### Criterios de aceptación

1. IF el origen tiene flujos de trabajo sobre el cliente THEN el sistema DEBE rechazar el traslado hasta que se quiten.
2. IF el destino no cobra de bolsas THEN el sistema DEBE rechazar el traslado.
3. IF la referencia está ocupada en el destino y el operador no da otra, o el destino está en su tope de clientes THEN el sistema DEBE rechazar el traslado.
4. IF el cliente tiene una membresía de servicio pagada desde la cartera de su partner THEN el sistema DEBE rechazar el traslado.
5. IF el destino no está activo o el cliente está archivado THEN el sistema DEBE rechazar el traslado.

### Requisito 8 — Que el agente no se calle sin que nadie lo sepa

**Historia de usuario:** Como operador, quiero que apagar el consumo ilimitado con la bolsa vacía no deje mudo al agente por sorpresa, como pasó con Mouna en septiembre.

#### Criterios de aceptación

1. WHEN un operador va a apagar el consumo ilimitado de un cliente cuyo saldo disponible es cero THEN el panel DEBE avisar de que el agente dejará de responder y pedir confirmación.
2. WHEN se ha trasladado un cliente THEN sus avisos de saldo bajo y saldo agotado DEBEN llegar al equipo del destino, también dentro del mes o del día del traslado.

### Entidades clave

- **Pertenencia del cliente**: de qué partner es un cliente y con qué referencia lo conoce ese partner. Hoy vive en dos registros. Tras esta spec, nunca nombra a dos partners distintos.
- **Bolsa del cliente**: el saldo del que se cobra su consumo. Una por cliente, alojada en un partner. Viaja vacía; su saldo vuelve al origen.
- **Personas del cliente**: los accesos de consola, los teléfonos de la app y las invitaciones del propio negocio. **Ya no viajan** (2026-12-03, decisión de Luis: «Todas fuera, se reinvitan»). Se cierran en el traslado y el destino las vuelve a invitar; sus filas se quedan, y al aceptar se reactiva la de cada persona.
- **Traslado**: el hecho auditado de que un cliente pasó de un partner a otro, con quién, cuándo y qué se cerró. Pertenece al cliente.

Lo demás del cliente (conversaciones, agentes, canales, conectores, conocimiento, reservas) se alcanza por el cliente y no por el partner, así que no se toca.

## Criterios de éxito *(obligatorio)*

- **CE-001**: Mouna queda en amacrux con los mismos recuentos de conversaciones, contactos, agentes, canales y conectores que tenía en DEMO.
- **CE-002**: Desde el traslado, el libro de DEMO no recibe ningún apunte de Mouna. El primer turno con el ilimitado apagado descuenta de la bolsa que asignó amacrux.
- **CE-003**: Un operador traslada un cliente desde la pestaña Facturación en menos de dos minutos, sin tocar la base de datos ni pedir ayuda.
- **CE-004**: En el ensayo en staging, tras el traslado, ninguna ruta de la consola del origen devuelve datos del cliente, y todas las del destino lo encuentran.
- **CE-005**: Tras el despliegue se cuentan en producción los clientes incoherentes (criterio 2.4), y el número queda anotado. Cuáles se reparan, guardando Facturación con su partner (criterio 2.5), lo decide Luis con esa lista.

## Fuera de alcance

- **Prorratear el recibo del mes del traslado.** Lo emite el destino, y la vista previa lo dice.
- **Unificar las decenas de sitios que preguntan de quién es un cliente.** Con un solo partner por cliente todos responden lo mismo. Unificarlos es un refactor aparte.
- **Dejar sin partner a un cliente** (pasarlo a cliente directo de Auphere): no hay caso.
- **Traslados en lote.**
- **Cambiar el identificador interno o la URL del cliente.**
- **El conector Amigable Cobro v2 y las mejoras del agente de Mouna.** Van en otra spec y en la configuración del agente, según el plan del 2026-12-02.
- **Cambiar el modelo del agente.** Se hace con el ajuste que ya existe; es un paso del procedimiento.

## Supuestos

- amacrux cobra de bolsas. Se comprueba en producción antes del traslado.
- Mouna no tiene flujos de trabajo de DEMO ni una membresía de servicio pagada desde la cartera. Se comprueba en producción; si los tuviera, el traslado lo diría.
- El recibo de noviembre ya se emitió el 1 de diciembre a nombre de DEMO. Lo anterior al traslado lo cobra Luis por fuera.
- **El traslado es lo último** (Luis, 2026-12-02). Primero va el conector Amigable Cobro v2 (spec 089): en producción y comprobado con el agente de Mouna. Solo después se traslada, para que el cliente no pase tiempo sin poder usar el agente.
- El traslado de Mouna se ensaya antes en staging con un cliente de prueba. En producción se hace desde el panel, después de fusionar a `main`, con el consumo ilimitado encendido hasta que amacrux asigne saldo.
