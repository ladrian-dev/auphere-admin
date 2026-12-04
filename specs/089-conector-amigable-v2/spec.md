# Especificación: Conector Amigable Cobro v2

**Rama**: `089-conector-amigable-v2` · **Creada**: 2026-12-02 · **Estado**: Aprobada (Luis, 2026-12-02) · **Enmienda 2026-12-03, pendiente de aprobación de Luis**: el saldo de un cliente sin ceros mudos y una traza por llamada (requisitos 2.4, 2.5 y 7), en la rama `089-enmienda-saldo-y-trazas`. El requisito 7 responde a lo que pidió Luis («asegúrate que podamos ver en los logs si algo sale mal»); 2.4 y 2.5 se decidieron con criterio y están abajo, en «Tomadas con criterio».

**Entrada**: reunión con Elias (Amacrux), 2026-12-01. El agente de Mouna da totales de cartera equivocados: 11.532 de pendiente frente a 10.165 en el dashboard. Tampoco sabe dar el facturado histórico. Leo, de Amigable, creó ese día un resumen oficial «para que el agente no tenga que sumar». Luis, 2026-12-02: «primero debemos hacerle las mejoras al conector, garantizar que funciona como está y por ultimo es que lo vamos a mover» (el traslado es la spec 088).

## Encabezado Auphere *(obligatorio)*

| Campo | Valor |
|---|---|
| **Superficie de confianza** | `0`: las herramientas `billing.*` del agente sobre la API de Amigable Cobro, que ya existen. No se abre ninguna superficie: se usan tres recursos nuevos de la misma API, con la misma conexión. |
| **Garantías de aislamiento tocadas** | **2 (lista blanca de herramientas):** las herramientas nuevas solo llegan a un agente que las tenga en su lista. La de escritura no llega nunca a un administrador de solo lectura; se prueba. **1 (RLS), rozada:** el negocio consultado sale siempre de la conexión del cliente y nunca de un argumento de la herramienta, aunque la API lo acepte como parámetro. **8 (eje de persona), enmienda del plan:** dos herramientas nuevas buscan a un deudor del negocio por teléfono o documento, como `find_client`. Son de operador (semillas `admin_only`) y entran razonadas en el inventario de `test_51` (research D10). |
| **Nota de KB que la justifica** | `[[research/2026-12-02-conector-amigable-v2]]` en `/Users/lmatos/Work/Auphere/nexus/` |
| **Qué se mide** | **Nada nuevo.** No hay llamadas nuevas al modelo. Una pregunta de totales pasa de unas 9 llamadas a la herramienta, con hasta 26.000 tokens de entrada, a una sola, así que el consumo por turno baja. La API de Amigable no se cobra. |

## Por qué

En el turno del 26 de noviembre, el agente:
- pidió 9 páginas del listado de cuentas y las sumó él mismo;
- recibió 13 cuentas repetidas y le faltaron otras, porque Amigable ordena el listado por fecha de creación y muchas cuentas comparten la medianoche;
- a Crisalida le faltaron las cuentas #453 y #400, justo los 103 de diferencia;
- se equivocó además en la suma: los datos sin repetir daban 10.202,50 y dijo 11.532,25.

Y el «facturado» no lo puede calcular, porque el conector descarta las cuentas pagadas.

Amigable ya ofrece tres recursos que resuelven esto:
- un resumen con los totales y el ranking por deudor, calculado igual que su dashboard;
- indicadores por periodo, con lo emitido y lo cobrado;
- un abono que se reparte solo entre las cuentas de un cliente.

El conector no usa ninguno. Además, apunta por defecto a un dominio que ya no vale, y reconectarlo desde la consola borra el dominio bueno.

## Clarifications

### Session 2026-12-02

Decisiones de Luis:

- P: ¿Qué va primero, el conector o el traslado a amacrux? → R: El conector, comprobado con el agente de Mouna funcionando donde está hoy. El traslado (spec 088) va al final, para que el cliente no pase tiempo sin agente.
- P: ¿Con qué modelo se acepta? → R: Con el que tenga el agente cuando salga el conector. La pasada con Haiku 5.5 es un paso del traslado.

Tomadas con criterio (plan del 2026-12-02), pendientes de que Luis las confirme al aprobar:

- P: ¿Entra el campo de dominio con lista de permitidos que pide Autofit? → R: No. Abre una entrada no confiable y pasaría por `/cso` antes de Mouna. Va en una spec propia cuando llegue Autofit. Aquí solo se corrige el dominio por defecto y se conserva el guardado al reconectar.
- P: ¿Entran agrupar recordatorios por deudor y avisar de los barridos fallidos? → R: No. Cambian lo que reciben los deudores, y la causa del bajo volumen de recordatorios aún es una hipótesis que tiene que contestar Leo.
- P: ¿Se marca el recorte de resultados en el runtime de todos los agentes? → R: No. Toca a todos los agentes. Las herramientas nuevas caben en el tope por diseño y dicen cuándo recortan.
- P: ¿Se quitan las herramientas antiguas del agente? → R: No. Se conservan, y las reglas del prompt dicen cuándo usar cada una.

### Session 2026-12-03 (enmienda)

Luis, 2026-12-03: «pasemos a producción […] asegúrate que podamos ver en los logs si algo sale mal». Sus respuestas:

- P: No hay credenciales del negocio de muestra. ¿Cómo se hace T060? → R: Leyendo a Mouna desde prod, solo lectura, con su conexión guardada.
- P: ¿La versión de Mouna lleva el abono global? → R: Sí, desde el principio. Sustituye al supuesto de esperar a probarlo en el negocio de muestra.
- P: ¿El traslado a amacrux? → R: Después de que Luis pruebe el conector con el cliente donde está hoy. La spec 088 queda aprobada.
- P: ¿Qué va a `main`? → R: Todo `develop`.

Hallazgo del 2026-12-03 (nota de KB `research/2026-12-03-t060-amigable-mouna`): desde nuestras dos IP de salida de AWS no se completa la conexión TCP con el servidor de Amigable, y desde fuera sí. El agente de Mouna falla en prod desde las 00:11 UTC. T060 sigue pendiente y bloquea `main` hasta que Amigable acepte esas IP. Nadie lo vio hasta que se buscó a mano, porque las llamadas a Amigable solo dejan rastro cuando fallan con excepción y no dicen el motivo de red. De ahí el requisito 7.

Tomadas con criterio en la enmienda:

- P: Si el resumen no trae al deudor pero el listado tiene cuentas suyas pendientes, ¿qué devuelve la consulta por teléfono? → R: Un error que dice que no sabe el saldo, no un 0. Un saldo «desconocido» cambiaría el esquema de salida que guarda el catálogo, y eso pide una migración que chocaría con la 088. El error deja al agente sin cifra, que es lo que pide el caso límite de «Amigable no responde».
- P: ¿Cómo se busca a un cliente por teléfono o documento sin saber todavía cómo filtra Amigable (T060 no pudo contestar)? → R: Contra el ranking completo del resumen sin filtro, si trae a todos los deudores. Si no los trae, con el filtro de Amigable, como hasta ahora. Así no depende de cómo compare Amigable los formatos. Queda sin verificar contra la API real hasta T060.

## Escenarios de usuario y pruebas *(obligatorio)*

### Historia 1 — Totales que coinciden con el dashboard (Prioridad: P1)

Un administrador de Mouna pregunta por WhatsApp: «¿cuánto me deben en total?», «¿quién me debe más?» o «¿cuánto he facturado este mes?». El agente contesta con una llamada, con las cifras de Amigable y sin sumar nada él.

**Por qué esta prioridad**: es la queja del cliente y lo que el traslado espera.

**Prueba independiente**: con respuestas sintéticas de Amigable, se comprueba que:
- la herramienta devuelve el resumen sin tocarlo;
- los totales van primero y el ranking recortado dice cuántos deudores hay en total;
- el periodo pedido llega a los indicadores.

Contra la API real, la cifra coincide con el resumen pedido en el mismo momento.

**Escenarios de aceptación**:

1. **Dado** que Amigable dice que el pendiente es X, **cuando** el administrador pregunta el total, **entonces** el agente dice X con una sola llamada a la herramienta en ese turno.
2. **Dado** una cartera de 41 deudores, **cuando** pregunta quién debe más, **entonces** el agente da el ranking en el orden de Amigable. Si lo recorta, dice cuántos son en total.
3. **Dado** que pregunta cuánto facturó en el año, **cuando** el agente responde, **entonces** la cifra es la que da Amigable para ese periodo.
4. **Dado** que pregunta por algo que Amigable no ofrece (por ejemplo, el facturado de un mes concreto pasado), **cuando** el agente responde, **entonces** dice qué periodos tiene y no calcula nada él.

---

### Historia 2 — El saldo de un cliente, completo (Prioridad: P1)

«¿Cuánto debe Crisalida?» El agente da el pendiente que Amigable calcula para ese cliente y cuántas cuentas lo forman. Si el nombre coincide con varios clientes, da cada uno por separado y pregunta cuál es.

**Por qué esta prioridad**: es la otra pregunta que falló el 26 de noviembre.

**Prueba independiente**: una búsqueda con varias coincidencias devuelve cada cliente separado y nunca un total mezclado. Una búsqueda por teléfono devuelve un solo cliente.

**Escenarios de aceptación**:

1. **Dado** un cliente con 8 cuentas pendientes, incluidas la #453 y la #400, **cuando** se pregunta su saldo, **entonces** el total incluye las 8.
2. **Dado** un nombre que coincide con dos clientes, **cuando** se pregunta, **entonces** el agente da los dos saldos por separado y pregunta a cuál se refiere.

---

### Historia 3 — El listado de cuentas dice cuándo no está completo (Prioridad: P1)

Cuando el agente necesita ver cuentas una a una (para registrar un abono, buscar un cliente antes de crear otro o localizar a un deudor por teléfono), el listado:
- no devuelve repetidas;
- incluye las vencidas;
- avisa si lo que recorrió no cuadra con el número de cuentas pendientes que da Amigable.

**Por qué esta prioridad**: de este listado dependen la comprobación de duplicados antes de crear una cuenta y la búsqueda por teléfono. Un listado incompleto hace que el agente cree un cliente que ya existe.

**Prueba independiente**: con dos páginas sintéticas que repiten cuentas y se dejan otras, la herramienta devuelve cada cuenta una sola vez y avisa de que el recuento no cuadra.

**Escenarios de aceptación**:

1. **Dado** que dos páginas devuelven la misma cuenta, **cuando** el agente las recorre, **entonces** la cuenta aparece una vez.
2. **Dado** que lo recorrido no llega al número de pendientes del resumen, **cuando** el agente usa el listado, **entonces** la herramienta lo dice, y el agente no da por hecho que el cliente no existe.
3. **Dado** una cuenta vencida (OVERDUE) con saldo, **cuando** se listan las pendientes, **entonces** aparece.

---

### Historia 4 — El conector apunta siempre al dominio bueno (Prioridad: P1)

Una conexión nueva usa el dominio actual de Amigable. Reconectar desde la consola (cambiar el token, por ejemplo) conserva el dominio guardado.

**Por qué esta prioridad**: el 24 y el 25 de noviembre el barrido de recordatorios de Mouna falló con «Credenciales inválidas». Fue por el dominio.

**Prueba independiente**: una conexión sin dominio usa el actual; una reconexión que no lo trae conserva el anterior.

**Escenarios de aceptación**:

1. **Dado** una conexión sin dominio guardado, **cuando** el agente llama a Amigable, **entonces** usa el dominio actual.
2. **Dado** una conexión con dominio guardado, **cuando** alguien reconecta desde la consola cambiando solo el token, **entonces** el dominio sigue igual.

---

### Historia 5 — Llega al agente de Mouna sin interrumpirlo (Prioridad: P1)

El agente de Mouna recibe las herramientas nuevas y reglas claras en una versión nueva de su configuración, sin perder las que ya tiene. Si algo va mal, se vuelve a la versión anterior. Se acepta en el modelo que tiene hoy, repitiendo las preguntas del 26 de noviembre y las que sus administradores hacen de verdad.

**Por qué esta prioridad**: es «garantizar que funciona como está» antes del traslado.

**Prueba independiente**: en el Playground del agente de Mouna, con la versión nueva y sin publicar, se comprueba que:
- las preguntas de aceptación dan las cifras del resumen pedido en ese momento;
- el agente no da ninguna cifra sin una llamada a herramienta en ese turno.

**Escenarios de aceptación**:

1. **Dado** la versión nueva en el Playground, **cuando** se repite «¿cuál es el total pendiente?», **entonces** la cifra es la del resumen pedido en ese momento.
2. **Dado** que Crisalida tiene las cuentas #453 y #400, **cuando** se pregunta su saldo, **entonces** las incluye.
3. **Dado** que se pregunta el facturado, **cuando** el agente responde, **entonces** la cifra sale de los indicadores.
4. **Dado** que la versión nueva falla en producción, **cuando** el operador vuelve a la anterior, **entonces** el agente responde como antes.

---

### Historia 6 — Un abono que se reparte solo (Prioridad: P2)

«Crisalida abonó 350 en efectivo». El agente resume a qué cuentas irá el abono y pide confirmación. Al confirmar, lo registra una vez y dice:
- qué cuentas quedaron pagadas o reducidas;
- la deuda que queda;
- lo que no se pudo aplicar, si sobró.

**Por qué esta prioridad**: ahorra registrar el abono cuenta por cuenta, pero el traslado no lo necesita.

**Prueba independiente**: con respuestas sintéticas, el abono solo sale tras la confirmación y no llega a un administrador de solo lectura. Contra la API real, se prueba solo en el negocio de muestra, nunca en Mouna.

**Escenarios de aceptación**:

1. **Dado** un abono mayor que la deuda, **cuando** se registra, **entonces** el agente dice lo que sobró sin aplicar.
2. **Dado** un administrador de solo lectura, **cuando** pide registrar un abono, **entonces** el agente no tiene la herramienta y se lo dice.

---

### Casos límite

- **Amigable no responde o rechaza las credenciales.** El agente dice que no pudo consultar Amigable y no da cifras de memoria.
- **El resumen tarda o falla, pero el listado funciona.** El agente no suma el listado para dar un total: dice que el total no está disponible ahora.
- **El cliente buscado no aparece en el resumen.** El agente dice que no tiene deuda pendiente registrada. No lo da por inexistente si el listado avisó de que estaba incompleto.
- **Un abono identifica a un cliente por un nombre parcial que coincide con varios.** No se registra: el agente pregunta cuál.
- **La herramienta de abono no está disponible para el agente** (otro partner, otra lista de herramientas). No aparece ni se menciona.
- **El resumen no trae a un deudor que el listado sí tiene con cuentas pendientes.** La consulta por teléfono no da un saldo de 0: dice que no sabe el saldo y deja una traza.
- **Amigable no acepta la conexión.** Como cuando no responde, pero la traza lo dice con ese nombre, para que se vea sin leer un traceback.

## Requisitos *(obligatorio)*

### Requisito 1 — Totales y ranking del resumen oficial

**Historia de usuario:** Como administrador de un negocio, quiero los totales de mi cartera tal como los calcula Amigable, para no recibir cifras inventadas.

#### Criterios de aceptación

1. WHEN el agente necesita el total pendiente, el número de deudores, lo emitido, lo cobrado, la tasa de cobro o el ranking de deudores THEN el sistema DEBE ofrecerle una herramienta que los devuelve tal como los calcula Amigable en su resumen, sin recalcularlos.
2. La herramienta DEBE devolver primero los totales y después el ranking. WHEN el ranking no cabe entero en el resultado THEN DEBE recortarlo y decir cuántos deudores devuelve de cuántos.
3. La herramienta NO DEBE devolver teléfono ni documento de los deudores del ranking, salvo cuando se busca un cliente concreto.
4. WHEN el agente necesita lo emitido, lo cobrado o la tasa de un periodo THEN el sistema DEBE ofrecerle una herramienta con los indicadores de Amigable para los periodos que Amigable admite (hoy, esta semana, este mes, este año, todo).
5. El sistema DEBE tomar siempre el negocio consultado de la conexión del cliente, y NO DEBE aceptarlo como argumento de ninguna herramienta.

### Requisito 2 — El saldo de un cliente

**Historia de usuario:** Como administrador, quiero el saldo completo de un cliente sin que el agente recorra páginas.

#### Criterios de aceptación

1. WHEN el agente pregunta por un cliente por nombre, teléfono o documento THEN el sistema DEBE devolver el pendiente, lo emitido, lo pagado y el número de cuentas pendientes de ese cliente, tal como los calcula Amigable.
2. IF la búsqueda coincide con varios clientes THEN el sistema DEBE devolverlos por separado, y NO DEBE sumarlos.
3. Las herramientas que hoy buscan a un deudor por teléfono DEBEN usar esta misma consulta en lugar de recorrer el listado.
4. WHEN se busca a un cliente por teléfono o por documento AND el ranking del resumen sin filtro trae a todos los deudores THEN el sistema DEBE buscarlo en ese ranking: el teléfono por sus últimos dígitos y en cualquier formato, el documento exacto. IF el ranking no trae a todos los deudores THEN DEBE usar el filtro de Amigable y comparar igual lo que devuelva. *(Enmienda 2026-12-03)*
5. IF el resumen no trae ningún deudor con un teléfono AND el listado tiene cuentas pendientes con ese teléfono THEN la consulta por teléfono NO DEBE devolver un saldo de 0: DEBE fallar diciendo que no sabe el saldo, para que el agente no dé cifra, y la traza del requisito 7 DEBE decirlo. *(Enmienda 2026-12-03)*

### Requisito 3 — Un listado que no miente

**Historia de usuario:** Como administrador, quiero que el agente no crea que un cliente no existe solo porque el listado de Amigable se saltó una página.

#### Criterios de aceptación

1. WHEN el conector recorre el listado de cuentas THEN DEBE devolver cada cuenta una sola vez.
2. WHEN se piden las cuentas pendientes THEN el listado DEBE incluir las vencidas (OVERDUE) con saldo, y NO DEBE incluir las pagadas ni las canceladas.
3. WHEN el conector recorre el listado completo THEN DEBE comparar las cuentas pendientes encontradas con el número de cuentas pendientes del resumen. IF no cuadran THEN el resultado DEBE decir que el listado puede estar incompleto.
4. IF la comprobación de duplicados antes de crear una cuenta recorrió un listado incompleto THEN el resultado DEBE decirlo, para que el agente pregunte en vez de crear.

### Requisito 4 — El dominio de Amigable

**Historia de usuario:** Como operador, quiero que el conector siga funcionando cuando un cliente reconecta.

#### Criterios de aceptación

1. WHERE una conexión no tiene dominio guardado EL conector DEBE usar el dominio actual de Amigable.
2. WHEN alguien reconecta Amigable Cobro desde la consola sin dar un dominio THEN el sistema DEBE conservar el dominio que la conexión tenía.
3. La ficha del conector DEBE describir sus herramientas tal como son, con las de escritura, y enlazar a las URLs actuales de Amigable.

### Requisito 5 — El agente de Mouna recibe el cambio sin cortes

**Historia de usuario:** Como Luis, quiero que el agente de Mouna mejore sin dejar de funcionar, y poder volver atrás.

#### Criterios de aceptación

1. El cambio DEBE llegar al agente de Mouna como una versión nueva de su configuración. Esa versión:
   - añade las herramientas nuevas a su lista;
   - conserva las que ya tenía;
   - añade a su prompt las reglas del criterio 5.2.
2. Las reglas del prompt DEBEN decir:
   - los totales, el ranking y el saldo de un cliente salen solo del resumen;
   - lo emitido y lo cobrado por periodo, solo de los indicadores;
   - el agente nunca suma páginas del listado para dar un total;
   - ninguna cifra sin una llamada a herramienta en ese mismo turno.
3. La versión nueva DEBE aceptarse en el Playground antes de publicarse, con el modelo que el agente tenga en ese momento:
   - las preguntas del 26 de noviembre;
   - las preguntas reales de sus administradores.
4. IF la versión nueva falla en producción THEN el operador DEBE poder volver a la versión anterior sin perder conversaciones.
5. La plantilla del vertical de cobranza DEBE llevar las mismas herramientas y reglas, para los clientes nuevos.

### Requisito 6 — Abono global con confirmación

**Historia de usuario:** Como administrador, quiero registrar de una vez un abono que cubre varias cuentas de un cliente.

#### Criterios de aceptación

1. WHEN el administrador pide registrar un abono a un cliente THEN el agente DEBE resumir el monto, el cliente y el método, y pedir confirmación antes de registrarlo.
2. WHEN el administrador confirma THEN el sistema DEBE registrar el abono una sola vez, aunque la llamada se repita. Después DEBE devolver las cuentas afectadas, la deuda restante y lo que no se aplicó.
3. IF el cliente se identifica por un nombre que coincide con varios THEN el sistema NO DEBE registrar el abono.
4. La herramienta de abono DEBE estar marcada como de escritura, y un administrador de solo lectura NO DEBE recibirla nunca.
5. Las herramientas de consulta nuevas DEBEN estar marcadas como de solo lectura.

### Requisito 7 — Una traza por llamada a Amigable *(enmienda 2026-12-03)*

**Historia de usuario:** Como operador, quiero ver en los logs cuándo y por qué falla el conector de un cliente, sin reproducirlo a mano.

#### Criterios de aceptación

1. WHEN una herramienta `billing.*` termina, bien, con error o cortada a medias porque el turno se canceló, THEN el sistema DEBE dejar una sola línea de log con:
   - la herramienta y el cliente (`tenant_id`);
   - el resultado y la duración;
   - el host de Amigable;
   - las peticiones hechas a Amigable, por recurso y con su desenlace.
2. WHEN la herramienta recorre el listado o lee el resumen THEN la línea DEBE llevar además lo que sirve para juzgar el resultado:
   - las páginas leídas, las repetidas y si llegó al final;
   - las cuentas encontradas frente a las esperadas;
   - los deudores del ranking frente a `debtors_count`;
   - cuántos clientes coinciden, y si un abono se repitió o quedó incierto.
3. WHEN una petición a Amigable falla sin respuesta THEN la traza DEBE nombrar el fallo de red (conexión agotada, conexión rechazada, lectura agotada). Un error con estado HTTP DEBE llevar el estado. Así, «Amigable no contesta a este cliente desde tal hora» es una sola consulta.
4. La traza NO DEBE llevar nombres, teléfonos, documentos, importes ni el texto de los errores de Amigable.
5. WHEN el resultado no es el bueno (error, llamada cortada, listado incompleto, saldo desconocido, ningún cliente o varios) THEN la línea DEBE salir como aviso, no como información. Una llamada cortada NUNCA DEBE salir como buena.

### Entidades clave

- **Resumen de cartera**: totales y ranking por deudor de un negocio en Amigable. Es de un cliente de Auphere y se alcanza por la conexión de ese cliente.
- **Indicadores por periodo**: lo emitido, lo cobrado, el pendiente y la tasa de un negocio en un periodo.
- **Abono global**: un pago de un deudor que Amigable reparte entre sus cuentas pendientes.
- **Conexión de Amigable Cobro**: las credenciales, el negocio y el dominio de un cliente. No cambia de forma, solo se conserva el dominio al reconectar.

## Criterios de éxito *(obligatorio)*

- **CE-001**: El total pendiente que da el agente de Mouna coincide al céntimo con el resumen de Amigable pedido en el mismo momento.
- **CE-002**: El saldo de Crisalida incluye las cuentas #453 y #400.
- **CE-003**: Una pregunta de totales se responde con una sola llamada a herramienta. Hoy son 9.
- **CE-004**: En la primera semana con la versión nueva, ningún turno da una cifra de la cartera sin una llamada a herramienta en ese turno. Se comprueba en las trazas.
- **CE-005**: El barrido de recordatorios no vuelve a fallar por el dominio.

## Fuera de alcance

- **Campo de dominio con lista de permitidos para otros clientes (Autofit).** Spec propia, con `/cso`.
- **Agrupar recordatorios por deudor y avisar de los barridos fallidos.** Esperan la respuesta de Leo sobre los teléfonos y las fechas.
- **Marcar el recorte de resultados en el runtime de todos los agentes.**
- **El desempate del listado por id.** Lo hace Amigable; aquí solo se detecta y se avisa.
- **El traslado de Mouna a amacrux y el cambio a Haiku 5.5.** Spec 088, después de esta.
- **Contestar a los deudores en la línea de avisos.** Es una pregunta para Elias.

## Supuestos

- `/resumen`, `/analytics/kpis` y `/abono-global` funcionan como dicen las docs públicas de Amigable. Nadie los ha llamado todavía. **Enmienda del plan (2026-12-02):** se comprueban contra la API real en una tarea que bloquea el PR a `main` y el despliegue a Mouna (T060), no antes del plan. **2026-12-03:** T060 se intentó desde prod y no pudo conectar (ver Clarifications); sigue pendiente.
- Qué cuenta el resumen como pendiente lo confirma Leo o, si no contesta, la misma comprobación de T060. De eso depende la comparación del requisito 3.3; la definición vive en un solo sitio para cambiarla sin tocar nada más.
- ~~Hay credenciales de prueba del negocio de muestra de Amigable.~~ No las hay (2026-12-03). T060 lee Mouna desde prod con el OK de Luis, y el abono entra en su versión desde el principio por decisión de Luis.
- Las fixtures son sintéticas: el ejemplo de las docs lleva datos reales de deudores de Mouna.
- Las reglas del requisito 5.2 se añaden al prompt vigente de Mouna, que es propio de ese cliente, no solo a la plantilla. Para hacerlo, y para sacar las preguntas reales de sus administradores, hace falta leer el panel.
