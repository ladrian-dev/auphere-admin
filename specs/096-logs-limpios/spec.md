# Especificación: logs limpios

**Rama**: `096-logs-limpios` · **Creada**: 2026-12-06 · **Estado**: Aprobada por Luis el 2026-12-07 («Continua con la implementación»)

**Entrada**: descripción del usuario: "Spec A1 de ADR-051. Logs limpios y útiles en todos los servicios, sirva o no Datadog: el teléfono, `user_id` y `thread_id` nunca en claro; `tenant_id` en todo log del worker durante un turno; un evento por petición HTTP con la ruta como plantilla y sin health checks; campos de error; la versión en todos los logs; pgbouncer sin ruido; eventos nuevos de entrada, respuesta, herramienta, cron y LLM. Tests de aislamiento: ningún log lleva un teléfono, todo log de un turno lleva `tenant_id`."

## Encabezado Auphere *(obligatorio)*

| Campo | Valor |
|---|---|
| **Superficie de confianza** | `0`: ninguna nueva. Es un cambio interno del backend (servicios de las imágenes `api` y `worker`, y pgbouncer): no abre ninguna frontera ni cambia lo que ve un partner |
| **Garantías de aislamiento tocadas** | **6, Log + trace tagging** (`tenant_id` y `channel_id` en todo log). Además, privacidad del cliente final: su identificador de canal deja de aparecer en claro, y ningún log lleva texto de mensajes |
| **Nota de KB que la justifica** | [[ADR-051-observabilidad-en-datadog]] en `/Users/lmatos/Work/Auphere/nexus/decisions/` |
| **Qué se mide** | Nada: no consume modelo, reloj de máquina ni herramientas de pago |

## Contexto

Medido en producción del 6 de noviembre al 6 de diciembre de 2026 (CloudWatch) y leído en el código de `develop` c64d2439:

- El número de WhatsApp del cliente final aparece en claro en `thread_id` en 896 de los 899 turnos del mes (`pipeline.run.start`). Y va también, codificado en base64, dentro del identificador que Meta da a cada mensaje (`wamid.…`), que se registra al enviar.
- El 68 % de las líneas de la API son health checks, y pgbouncer escribe 680.000 líneas de conexiones y estadísticas.
- Las peticiones HTTP se registran con la línea de acceso en texto de uvicorn, sin la ruta como plantilla: no se puede contar cuántos 5xx tuvo `/webhook/meta`. La API sí pone en el contexto de cada log de una petición su método y su ruta concreta, sin tokens.
- Un error deja la traza en un único campo de texto: no se puede agrupar por tipo.
- Solo la imagen de la API conoce su commit, y no lo escribe en los logs.
- **El worker no pone nada en el contexto de sus logs.** Su configuración de logs dice que el dispatcher fija `tenant_id`, `channel_id` y `request_id`, pero ningún módulo del worker lo hace: un log lleva `tenant_id` solo si quien lo escribe lo pasa, y lo pasan 213 de sus 503 llamadas (contando como buenas las que pasan argumentos sueltos). La API sí lo hace, al resolver el negocio.
- **El cierre de cada paso está repartido en eventos sueltos**, con nombres y campos distintos:
  - el descarte de un mensaje entrante, en `pipeline.skipped.*`: tres con nombre fijo (saldo, proxy del modelo, negocio desconocido) y los de la puerta de admisión, con el motivo pegado al nombre del evento (`pipeline.skipped.<motivo>`);
  - el final de un envío, en trece eventos de `outbound.dispatcher.*` (enviado, fallo permanente con y sin reintento, ventana de Meta cerrada, bloqueado por baja, por membresía…); dos finales no dejan ningún rastro, uno no lleva el negocio, y el de la baja escribe el teléfono del cliente en claro;
  - una herramienta solo deja rastro si falla (`tool.error`), y entonces escribe el texto de la excepción, que puede repetir sus argumentos (un error de validación cita el valor recibido);
  - de las más de 40 tareas periódicas del scheduler (los crons y unos pocos vigilantes), solo 7 cierran una pasada buena con un evento a su nombre (`<cron>.tick` o `<cron>.swept`, cada uno con sus campos) y un octavo lo hace en debug; los demás, como mucho, escriben `<cron>.tick_failed` cuando la pasada falla, o eventos de detalle con nombres propios. No hay un bucle común: cada una tiene el suyo. Doce corren cada 2 minutos o menos, y una cada segundo: un evento por pasada serían más de tres millones y medio de líneas al mes;
  - `llm.call_complete` existe, pero sale una vez por cada intento que sale bien, sin proveedor, sin resultado y sin número de intentos; cuando se agotan los intentos no sale, y el fallo final es otro evento (`llm.all_attempts_exhausted`). Cinco llamadas al modelo no lo escriben nunca.

  Vigilar un fallo que no lanza excepción obliga hoy a una consulta por motivo o por cron.
- Un barrido de las llamadas de log encontró pocos campos que puedan llevar texto libre (la etiqueta cruda de la clasificación, el cuerpo de la respuesta de error del correo), pero ningún test impide que entre el texto de un mensaje.

Esta spec arregla los logs en origen. Sirve aunque no hubiera Datadog: hoy se leen en CloudWatch, y mañana lo que se mande fuera ya saldrá limpio. Es requisito previo de la spec A2, que no envía nada a un tercero hasta que esta esté en prod.

## Escenarios de usuario y pruebas *(obligatorio)*

### Historia 1: ningún log lleva el identificador ni las palabras del cliente final (Prioridad: P1)

Quien opera Auphere lee los logs para diagnosticar un turno sin ver el teléfono de nadie ni lo que escribió. Puede seguir todos los turnos de una misma persona porque su identificador aparece siempre con el mismo seudónimo, pero el seudónimo no permite recuperar el número.

**Por qué esta prioridad**: es dato personal de clientes de nuestros clientes, hoy está en 896 de cada 899 turnos, y es la condición para que los logs puedan salir a un subencargado (ADR-051, punto 12; el DPA de Datadog prohíbe además los datos de categorías especiales, que solo pueden llegar en el texto de un mensaje).

**Prueba independiente**: se procesa un turno de WhatsApp de prueba y se recorren todos los logs que generó: ninguno contiene el número ni el texto del mensaje, y todos los que identifican a la persona llevan el mismo seudónimo.

**Escenarios de aceptación**:

1. **Dado** un mensaje de WhatsApp de un número de prueba, **cuando** el worker procesa el turno, **entonces** ningún log del turno contiene ese número, ni entero ni sin prefijo.
2. **Dado** dos turnos de la misma persona en días distintos, **cuando** se buscan sus logs, **entonces** los dos llevan el mismo seudónimo.
3. **Dado** dos personas distintas del mismo negocio, **cuando** se comparan sus logs, **entonces** sus seudónimos son distintos.
4. **Dado** un mensaje entrante con un texto reconocible, **cuando** el worker procesa el turno y el agente responde, **entonces** ningún log contiene ese texto ni el de la respuesta.

---

### Historia 2: todo log de un turno dice de qué negocio es (Prioridad: P1)

Quien investiga un fallo filtra por un negocio y ve todos los logs de sus turnos, sin huecos y sin logs de otro negocio.

**Por qué esta prioridad**: es la garantía 6 de aislamiento, y el worker no la cumple: no pone el negocio en el contexto de sus logs y depende de que cada llamada lo pase, cosa que hacen menos de la mitad.

**Prueba independiente**: se procesan turnos de dos negocios intercalados y se comprueba que todo log emitido durante cada turno lleva el `tenant_id` correcto.

**Escenarios de aceptación**:

1. **Dado** un turno del negocio A, **cuando** cualquier módulo escribe un log durante ese turno, **entonces** el log lleva el `tenant_id` de A y el `channel_id` del turno, aunque quien lo escribe no los haya pasado.
2. **Dado** un turno del negocio A seguido de uno del negocio B en el mismo proceso, **cuando** se leen los logs del turno de B, **entonces** ninguno lleva el `tenant_id` de A.

---

### Historia 3: una línea por petición, con su ruta, y sin el ruido de los health checks (Prioridad: P2)

Quien opera ve una línea estructurada por cada petición a la API, con método, ruta como plantilla, estado y duración, y puede contar los 5xx de cada ruta. Las comprobaciones de salud que salen bien no se registran.

**Por qué esta prioridad**: los 48 errores 5xx del webhook de Meta de noviembre no se podían contar por ruta, y los health checks son 7 de cada 10 líneas de la API.

**Prueba independiente**: se hacen peticiones a una ruta con parámetro y a `/health`, y se comprueba qué líneas quedan.

**Escenarios de aceptación**:

1. **Dado** una petición `GET` a una ruta con un identificador en la URL, **cuando** responde, **entonces** queda una línea con la ruta como plantilla (el identificador sustituido por el nombre del parámetro), el método, el estado y la duración.
2. **Dado** una comprobación de salud que responde bien, **cuando** termina, **entonces** no queda ninguna línea de esa petición.
3. **Dado** una comprobación de salud que falla, **cuando** termina, **entonces** queda su línea, como la de cualquier otra petición.

---

### Historia 4: los errores se pueden agrupar y se sabe de qué versión son (Prioridad: P2)

Quien opera ve en cada error su tipo, su mensaje y su traza en campos separados, y en cada log la versión del código que lo escribió, para saber si un error empezó con un despliegue.

**Por qué esta prioridad**: sin tipo no hay agrupación de errores (Error Tracking, en la spec A3), y sin versión no se puede relacionar un error con un despliegue.

**Prueba independiente**: se provoca una excepción registrada y se comprueba la forma del log y que lleva la versión.

**Escenarios de aceptación**:

1. **Dado** una excepción capturada y registrada, **cuando** se escribe el log, **entonces** lleva el tipo de la excepción, su mensaje y su traza en tres campos distintos.
2. **Dado** una imagen construida desde un commit, **cuando** cualquiera de sus servicios escribe un log, **entonces** el log lleva ese commit como versión.

---

### Historia 5: un evento de cierre por cada cosa que importa (Prioridad: P3)

Quien opera puede saber cómo acabó cada mensaje que entró, cada mensaje que salió, cada llamada a una herramienta o a un modelo, y cada pasada de un cron, aunque no haya habido excepción, y lo sabe con un solo evento por concepto en lugar de uno por motivo.

**Por qué esta prioridad**: los fallos más caros de 2026 no lanzaron excepción: agentes en silencio, un proveedor sin créditos durante cuatro días, un cron que no corrió. Sin un evento de cierre por concepto, cada monitor de la spec A3 tendría que enumerar motivos y crons, y se quedaría corto el día que se añada uno.

**Prueba independiente**: se recorre un turno completo y una pasada de cron, y se comprueba que cada paso deja un único evento de cierre con su resultado.

**Escenarios de aceptación**:

1. **Dado** un mensaje entrante que se descarta por falta de saldo, **cuando** termina su procesamiento, **entonces** queda un evento de resultado que dice que se descartó y por qué.
2. **Dado** un mensaje saliente que el canal rechaza, **cuando** termina el envío, **entonces** queda un evento de resultado con el fallo y el código que devolvió el canal.
3. **Dado** una pasada de un cron que termina con error, **cuando** acaba, **entonces** queda su evento de cierre con el resultado fallido y la duración.
4. **Dado** una llamada al modelo que agota sus intentos, **cuando** termina, **entonces** queda el mismo evento de cierre que cuando sale bien, con el resultado fallido y el número de intentos.

---

### Historia 6: pgbouncer solo escribe lo que importa (Prioridad: P3)

pgbouncer deja de escribir una línea por conexión y estadísticas periódicas; solo quedan avisos y errores.

**Por qué esta prioridad**: son 680.000 líneas al mes que no lee nadie y que, al indexarlas fuera, costarían dinero.

**Prueba independiente**: se abren y cierran conexiones contra pgbouncer y se cuenta lo que escribe.

**Escenarios de aceptación**:

1. **Dado** pgbouncer en marcha, **cuando** se abren y cierran 100 conexiones, **entonces** no escribe ninguna línea por ellas.
2. **Dado** pgbouncer en marcha, **cuando** falla un login contra la base, **entonces** lo registra.

---

### Casos límite

- **Logs antes de saber el negocio** (la entrada del webhook, antes de resolver el canal): no llevan `tenant_id`, y eso es correcto. No se rellena con un valor inventado; en cuanto el negocio se resuelve, todo lo que sigue lo lleva.
- **Un teléfono dentro de un texto libre** (el mensaje de una excepción, la respuesta de error de Meta que repite el número): lo sustituye la red del criterio 1.5. Una secuencia que solo parece un identificador (un número de pedido largo, el identificador de una página de Meta dentro de un mensaje de error) también se sustituye: es el falso positivo elegido a sabiendas, porque el falso negativo es el número de alguien.
- **Falta la clave del seudónimo** en staging o prod: el servicio no arranca. En local se usa una clave fija de desarrollo.
- **Rotar la clave del seudónimo**: los seudónimos cambian desde ese momento y no se pueden relacionar con los anteriores. Es aceptable y queda escrito.
- **Instagram y Messenger**: el identificador de la persona no es un teléfono, pero identifica a alguien: recibe el mismo trato.
- **Una llamada al modelo con reintentos**: un solo evento de cierre por llamada, con el número de intentos y el resultado final. Los intentos fallidos siguen dejando su propio evento, como hoy.
- **Un envío que se reintenta**: cada reintento sigue dejando su evento intermedio; el de resultado sale una vez, cuando el mensaje queda enviado o falla para siempre.
- **Un cron cuyo proceso muere a mitad**: no deja evento de cierre. Esa ausencia es justo lo que vigilará un monitor en la spec A3.
- **Un cron que corre cada pocos segundos**: sus pasadas buenas se cuentan juntas cada 5 minutos (criterio 7.5); una pasada fallida tiene su propio evento en el momento.
- **Una herramienta o un modelo que fallan con un mensaje que repite lo que recibieron**: el log se queda con el tipo de error y los marcos de la traza, sin ningún mensaje de excepción (criterio 4.4).
- **Una persona que escribe a dos negocios**: lleva el mismo seudónimo en los dos, porque la clave es del entorno y no del negocio. Se elige así porque los logs de la entrada se escriben antes de saber el negocio, y un seudónimo por negocio daría dos valores a la misma persona dentro del mismo turno. Los logs solo los lee el equipo de Auphere.
- **Excepción sin traza** (registrada a mano con un tipo de error y sin excepción viva): lleva tipo y mensaje, y la traza vacía.

## Requisitos *(obligatorio)*

### Requisito 1: seudónimo del cliente final y nada de su texto

**Historia de usuario:** Como operador de Auphere, quiero seguir a una persona en los logs sin ver su número ni lo que escribió, para diagnosticar sin manejar datos personales.

#### Criterios de aceptación

1. El sistema DEBE sustituir en todo log el identificador de canal del cliente final (teléfono de WhatsApp, identificador de Instagram o de Messenger) por un seudónimo derivado con una clave propia, y NO DEBE escribirlo en claro.
2. El sistema DEBE escribir cualquier identificador que contenga el del cliente final (como `thread_id`) con la parte del cliente sustituida por su seudónimo.
3. WHEN se deriva el seudónimo de un mismo identificador en cualquier servicio del mismo entorno THEN el sistema DEBE obtener el mismo valor.
4. El sistema NO DEBE escribir en ningún log la clave del seudónimo.
5. IF el valor de texto de un campo de un log contiene una secuencia de 8 a 20 dígitos seguidos, con o sin `+` delante, que no está pegada a una letra, otro dígito, un guion ni un guion bajo THEN el sistema DEBE sustituirla por el seudónimo de sus dígitos (sin el `+`) antes de escribir el log. Si va precedida del prefijo de país de un BSUID de WhatsApp (`ES.`), se sustituye el BSUID entero por su seudónimo, para que dé el mismo valor que ese BSUID en un campo (criterio 1.3). Quedan fuera de esta red los valores numéricos (cuentas de tokens, duraciones, importes, marcas de tiempo) y una lista cerrada de campos con identificadores técnicos del propio negocio en Meta (su número, su página, su cuenta), que fija el contrato de esta spec.
6. IF falta la clave del seudónimo en staging o en producción THEN el servicio DEBE negarse a arrancar y decir por qué.
7. El sistema NO DEBE escribir en ningún log el texto de un mensaje del cliente final, el de una respuesta del agente, ni los argumentos o la respuesta de una herramienta.
8. El sistema DEBE tratar como el identificador del cliente final cualquier identificador del proveedor que lo contenga, aunque sea codificado (como el `wamid` de un mensaje de WhatsApp).

### Requisito 2: `tenant_id` en todo log de un turno

**Historia de usuario:** Como operador, quiero que todo log de un turno diga de qué negocio y canal es, para filtrar sin huecos.

#### Criterios de aceptación

1. WHILE el worker procesa un turno el sistema DEBE añadir a todo log el `tenant_id` y el `channel_id` del turno, aunque quien escribe el log no los pase.
2. WHEN termina un turno THEN el sistema DEBE dejar de añadir su `tenant_id` y su `channel_id`, y NO DEBE añadirlos a logs de turnos posteriores.
3. WHILE una tarea de fondo del worker trabaja para un único negocio (fuera de un turno) el sistema DEBE añadir su `tenant_id` a todo log de esa tarea.

### Requisito 3: una línea por petición HTTP

**Historia de usuario:** Como operador, quiero una línea estructurada por petición, para contar errores por ruta.

#### Criterios de aceptación

1. WHEN la API responde a una petición THEN el sistema DEBE escribir un evento `http.request` con método, ruta como plantilla, estado y duración en milisegundos.
2. El sistema NO DEBE escribir en `http.request` los valores de la ruta, la cadena de consulta, cabeceras ni cuerpo, tampoco heredados del contexto que la API pone en cada log de la petición.
3. WHEN una comprobación de salud responde con éxito THEN el sistema NO DEBE escribir ninguna línea de esa petición.
4. WHEN una comprobación de salud responde con error THEN el sistema DEBE escribir su `http.request`.
5. El sistema NO DEBE escribir además una segunda línea de acceso en texto por la misma petición.
6. WHEN una petición acaba en una excepción no controlada THEN el sistema DEBE escribir su `http.request` con estado 500.
7. WHEN una petición no corresponde a ninguna ruta THEN el sistema DEBE escribir su `http.request` con una plantilla fija que diga que no hubo coincidencia, y NO DEBE escribir la ruta pedida.

### Requisito 4: campos de error

**Historia de usuario:** Como operador, quiero el tipo, el mensaje y la traza de cada error en campos separados, para agruparlos.

#### Criterios de aceptación

1. WHEN se registra un log con una excepción THEN el sistema DEBE escribir `error.kind` (el tipo), `error.message` (el mensaje) y `error.stack` (la traza).
2. WHEN se registra un error sin excepción viva THEN el sistema DEBE escribir `error.kind` y `error.message`, y `error.stack` vacío.
3. El sistema DEBE aplicar el Requisito 1 también a `error.message` y `error.stack`.
4. WHILE se ejecuta una herramienta, se validan sus argumentos o se llama a un modelo el sistema DEBE escribir en los logs de error solo `error.kind`, el código de error del proveedor si lo da y los marcos de la traza, y NO DEBE escribir ningún mensaje de excepción, ni en `error.message` ni dentro de `error.stack` (tampoco el de las excepciones encadenadas). Lo mismo vale para cualquier log posterior que registre esa excepción, o una que la encadene, aunque ya esté fuera de la herramienta o de la llamada.

### Requisito 5: versión en todos los logs

**Historia de usuario:** Como operador, quiero saber qué versión escribió cada log, para relacionar errores con despliegues.

#### Criterios de aceptación

1. El sistema DEBE escribir en todo log de las imágenes `api` y `worker` el commit desde el que se construyó la imagen, en el campo `version`.
2. WHERE la imagen se construye sin commit conocido (en local) EL sistema DEBE escribir `version` con el valor `unknown`.

### Requisito 6: pgbouncer sin ruido

**Historia de usuario:** Como operador, quiero que pgbouncer escriba solo avisos y errores, para no pagar por ruido.

#### Criterios de aceptación

1. pgbouncer NO DEBE escribir una línea por cada conexión que se abre o se cierra.
2. pgbouncer NO DEBE escribir estadísticas periódicas.
3. IF falla la autenticación o la conexión con la base THEN pgbouncer DEBE registrarlo.

### Requisito 7: un evento de cierre por concepto

**Historia de usuario:** Como operador, quiero un único evento de cierre por cada paso que importa, con su resultado en un campo, para detectar fallos que no lanzan excepción sin enumerar motivos.

Cada evento de este requisito **sustituye** a los eventos de cierre sueltos que hoy cubren el mismo concepto (un flujo por concepto): no se escribe al lado de ellos. Los eventos intermedios (cada reintento, cada intento fallido, el aviso de una plantilla, el arranque y la parada de un cron) se quedan como están. El resultado va siempre en el campo `outcome`: la garantía 6 prohíbe llamarlo `result`.

#### Criterios de aceptación

1. WHEN termina el procesamiento de un mensaje entrante THEN el sistema DEBE escribir un evento `inbound.outcome` con el canal y el resultado (pasó a turno, duplicado, descartado por saldo, descartado por el proxy del modelo, negocio desconocido, descartado por la puerta de admisión, o guardado sin turno por una baja o una reacción), con el motivo de la puerta en un campo y no en el nombre, en lugar de los eventos `pipeline.skipped.*` y de `inbound.persisted`.
2. WHEN un mensaje saliente queda enviado o falla para siempre THEN el sistema DEBE escribir un evento `outbound.outcome` con el canal, el tipo de mensaje y el resultado (enviado, fallo permanente, ventana cerrada, bloqueado por baja, bloqueado por membresía) y, si falló, el código que devolvió el canal, en lugar de los eventos finales de `outbound.dispatcher.*`, también en los dos finales que hoy no dejan rastro.
3. WHEN termina una llamada a una herramienta THEN el sistema DEBE escribir un evento `tool.call_complete` con el nombre de la herramienta, el resultado y la duración, en lugar de `tool.error`, y NO DEBE escribir sus argumentos ni su respuesta.
4. WHEN termina una pasada de un cron (toda tarea periódica del `scheduler`) THEN el sistema DEBE escribir un evento `cron.run_complete` con el nombre del cron (el de su tarea en el arranque del worker, el mismo que comprueba su contrato de nombres), el resultado, la duración y los recuentos que hoy lleva su evento propio, en lugar de `<cron>.tick`, `<cron>.swept` y `<cron>.tick_failed`.
5. WHERE un cron corre más a menudo que cada 5 minutos EL sistema DEBE escribir un solo `cron.run_complete` cada 5 minutos para sus pasadas buenas, con cuántas fueron y la suma de sus recuentos, y uno aparte por cada pasada fallida en cuanto falla, de modo que cada pasada cuente una sola vez.
6. WHEN termina una llamada al modelo, salga bien, salga con el modelo de reserva o agote sus intentos, THEN el sistema DEBE escribir el evento `llm.call_complete` que ya existe, con sus campos actuales más el proveedor, el resultado final y el número de intentos, en lugar de `llm.all_attempts_exhausted`, y NO DEBE escribir el prompt ni la respuesta.
7. El sistema DEBE escribir los eventos de este requisito con el `tenant_id` del negocio como argumento explícito cuando lo haya, y declararlos con sus campos en un catálogo de esta spec que una prueba barre con las mismas reglas que el de la garantía 6 (`specs/047-la-fabrica-de-agentes/contracts/events.md` §5): nombre literal, sin campos sin declarar, ninguno de texto. No entran en el de la 047 porque ese exige negocio en toda emisión, y una pasada de cron que recorre todos los negocios no lo tiene.

**Decisión sobre el nombre de salida.** La descripción pedía `reply.delivered`. Se llama `outbound.outcome` porque por el mismo camino salen respuestas, plantillas y recordatorios, no solo respuestas; porque «entregado» mentiría (Meta confirma la entrega más tarde, por webhook), y para que se lea en pareja con `inbound.outcome`.

**Decisión sobre `continuous_eval_cron.run_complete`.** Se queda como está: cuenta una evaluación de un agente, con su porcentaje de aciertos, no una pasada del cron.

### Requisito 8: tests de aislamiento que barren

**Historia de usuario:** Como responsable del aislamiento, quiero que los tests barran todos los logs y no enumeren sitios conocidos, para que el defecto no vuelva por donde no se miró (constitución §I).

#### Criterios de aceptación

1. El sistema DEBE tener un test de aislamiento que procese turnos de prueba de WhatsApp, Instagram y Messenger y falle si algún log de todo el recorrido contiene el identificador del cliente final en claro.
2. El sistema DEBE tener un test de aislamiento que procese turnos intercalados de dos negocios y falle si algún log emitido durante un turno no lleva el `tenant_id` de ese turno o lleva el del otro.
3. El sistema DEBE tener un test de aislamiento que procese un turno cuyo mensaje entrante, respuesta del agente y argumentos de herramienta llevan un texto centinela único, con una herramienta y una llamada al modelo que fallan con una excepción cuyo mensaje lleva ese texto, y falle si algún log del recorrido lo contiene, incluidos los que registran ese fallo más arriba, fuera de la herramienta o de la llamada.
4. IF alguno de estos tests está en rojo THEN el cambio NO DEBE fusionarse.

### Requisito 9: lo que ya lee los logs sigue funcionando

**Historia de usuario:** Como operador, quiero que las alarmas y los tests que hoy leen los logs sigan funcionando, para no quedarme a ciegas mientras llega la spec A3.

#### Criterios de aceptación

1. El sistema DEBE seguir escribiendo lo que lee cualquier filtro de métricas de CloudWatch que exista hoy en staging o prod, esté o no en Terraform (algunas alarmas de prod nacieron por CLI). Los conocidos en Terraform son los eventos `platform_alert`, `ops.meta_reconciliation` y `leader.term_failed`, con su nombre actual, y el texto `password authentication failed` en la línea del log cuando falla la autenticación contra la base.
2. WHEN un evento de esta spec sustituye a otros THEN el sistema DEBE adaptar los tests que los nombran (hoy `test_78_otp_code_never_logged.py`, sobre `outbound.dispatcher.blocked_membership`) a la nueva forma, sin debilitar lo que comprueban.

### Entidades clave

- **Seudónimo del cliente final**: valor estable que sustituye al identificador de canal de una persona en los logs. Pertenece al entorno (staging y prod tienen claves distintas), no se guarda en ninguna tabla y no permite recuperar el identificador.
- **Clave del seudónimo**: secreto propio por entorno, distinto de cualquier otra clave. Rotarla rompe la continuidad de los seudónimos.

## Criterios de éxito *(obligatorio)*

- **CE-001**: en un día de logs de staging con tráfico de prueba por los tres canales, cero apariciones del identificador en claro de ningún cliente final.
- **CE-002**: el 100 % de los logs emitidos durante un turno llevan `tenant_id`.
- **CE-003**: las líneas de la API bajan al menos un 60 % con el mismo tráfico.
- **CE-004**: los 5xx de cualquier ruta se pueden contar por ruta y por estado con una sola consulta.
- **CE-005**: todo error registrado se puede agrupar por tipo, y todo log dice de qué versión es.
- **CE-006**: toda pasada de un cron que acaba queda contada en exactamente un evento de cierre, una sola consulta cuenta las fallidas de todos los crons, y los eventos de cierre de los crons no pasan de 200.000 líneas al mes por entorno.
- **CE-007**: las líneas de pgbouncer bajan al menos un 95 %.

## Fuera de alcance

- Mandar los logs a Datadog, FireLens y la integración con AWS: spec A2.
- Sensitive Data Scanner, la red del lado de Datadog que pide ADR-051: se configura con el transporte (A2) y los monitores (A3).
- Monitores, objetivos de servicio, tableros y Error Tracking: spec A3. Retirar las alarmas de CloudWatch, también.
- El panel de admin: spec B. RUM y Product Analytics: spec C.
- Los logs de `renderer` y `litellm`: tienen poco volumen y no tocan turnos; se revisan en A2 al decidir qué se envía.
- El `thread_id` que se guarda en la base para el checkpointer: es dato, no log, y cambiarlo rompería las conversaciones en curso.
- Las apps Next.js (consola y panel): no están entre los servicios de ECS de este alcance (`api`, `runner`, `scheduler`, `egress` y `metering`); sus logs se deciden en la spec C.
- Renombrar los eventos intermedios que el Requisito 7 deja como están.
- Los descartes del webhook antes de encolar un mensaje (duplicados que Meta reenvía, canal sin resolver): son del webhook, no del mensaje, y siguen con sus eventos `webhook.*`.
- Los envíos que no pasan por el despachador de salida (pruebas de envío del panel y de la consola, el canal del dueño, los avisos a operadores): no van a clientes finales.
- Las herramientas de Companion: tiene sus propios eventos y lo sustituye el asistente Auphi.
- La retención y el borrado de logs: se decide con el transporte (A2).

## Supuestos

- La clave del seudónimo es un secreto nuevo por entorno, compartido por todos los servicios del entorno para que el mismo número dé el mismo seudónimo en la API y en el worker.
- La clave se carga en staging antes de fusionar en `develop`, y en prod antes de que el código llegue a prod: cada fusión despliega sola, y sin clave el servicio no arranca (criterio 1.6). Cómo se hace en prod sin romper la regla de no tocar prod antes de `main` lo decide Luis (plan, «Orden de despliegue», paso 5). Tiene que llegar a toda tarea que use las dos imágenes, también a la de migración, que bloquea el despliegue.
- Las reglas del catálogo de la garantía 6 valen también para el de esta spec: ningún `**kwargs` (hoy `llm.call_complete` pasa así sus recuentos de tokens) y ningún campo `result` ni de texto. Los recuentos de tokens conservan sus nombres de hoy.
- Los despliegues de staging y prod ya construyen las imágenes desde un commit conocido y pueden pasárselo a las dos imágenes.
- Los nombres de campo siguen los atributos estándar de Datadog donde existen (`error.kind`, `error.message`, `error.stack`, `version`, `http.method`, `http.status_code`), para que A2 no tenga que traducirlos; en CloudWatch se leen igual. Los nombres de evento y de campo son el contrato que leerán los monitores de A3.
- Las comprobaciones de salud son las rutas `/health` y las que cuelgan de ella.
- Los tests de aislamiento existentes sobre logs (garantía 6, códigos OTP, tarjetas, tokens, eventos de la 047) siguen en verde y no se sustituyen.
