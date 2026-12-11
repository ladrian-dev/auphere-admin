# Especificación: alertas en Datadog

**Rama**: `101-alertas-en-datadog` · **Creada**: 2026-12-10 · **Estado**: Borrador

**Entrada**: descripción del usuario: "Spec A3 de ADR-051. Los 18 monitores (los P1 suenan solo a Luis en la app de Datadog, nombrado por su usuario guardado en SSM; los P2 se ven sin sonar; los P3, para la revisión semanal; staging nunca pasa de P2), los 3 SLOs, los tableros Pulso, Clientes finales y agentes, y Plataforma (Producto va con RUM en la spec C), Error Tracking sobre logs y el monitor de error nuevo, todo como Terraform en `infra/terraform/50-datadog`. Después de un simulacro en staging: retirar las alarmas de CloudWatch, los temas SNS y la regla `task_failed_to_start`, Grafana de staging, `nexus-margin`, la dependencia de Langfuse, y terminar el envío doble de logs. Prod solo en el paso a `main`, con el criterio 11.2 de la 099 cumplido. Fuera de alcance: B, C y D."

## Encabezado Auphere *(obligatorio)*

| Campo | Valor |
|---|---|
| **Superficie de confianza** | `0`: ninguna superficie de agente nueva. Es configuración de Datadog, que ya consta como subencargado previsto, y avisos a una sola persona del equipo (Luis) |
| **Garantías de aislamiento tocadas** | **6, Log + trace tagging**: los monitores, objetivos y tableros pueden agrupar por negocio solo sobre logs, nunca como etiqueta de una métrica. Además, el monitor de fuga de aislamiento vigila los eventos de las garantías 1 a 7, sin cambiarlas |
| **Nota de KB que la justifica** | [[ADR-051-observabilidad-en-datadog]] en `/Users/lmatos/Work/Auphere/nexus/decisions/`; propuesta con la lista de monitores: https://claude.ai/artifact/8x2WrMrHdNXJPWtu7TE4r7 |
| **Qué se mide** | Nada del partner. El gasto propio en Datadog (series y volumen de logs) frente a lo previsto en ADR-051 |

## Contexto

Estado de `develop` aa298af7 (la 099 está en staging desde el 2026-12-09), más la rama `099-cierre`:

- **Lo que ya llega a Datadog desde staging:**
  - las métricas de AWS (ECS, Aurora, Valkey y el balanceador), por la integración;
  - los logs de Aurora, sin parámetros ni valores (comprobado el 2026-12-10);
  - las seis métricas desde logs de la 099, aunque cuatro de ellas solo cuentan prod;
  - **los logs de la app, cuando se encienda el enrutador** (099 T014, tras la revisión de las 48 h de la 096, hacia el 2026-12-11);
  - las métricas de la app solo durante la semana de verificación (099 T033, hasta el 2026-12-17). Fuera de esa semana, staging no las manda.
- **Prod no manda nada** hasta el paso a `main`, con el aviso a los clientes vencido (099, criterio 11.2). Lo da Luis.
- **Las alarmas de hoy.**
  - Hay 30 alarmas de CloudWatch (contadas el 2026-12-10): 16 en prod, que avisan por correo a una dirección personal, y 14 en staging, cuyo tema de alertas no tiene suscriptores.
  - Dos de las de prod se crearon a mano y no están en Terraform.
  - Cuatro leen los grupos de logs de CloudWatch con filtros de métricas.
  - Además, desde el 2026-12-09, una regla avisa por el tema de alertas de cada tarea que no arranca.
  - Las alarmas que crea AWS para el autoescalado no son de esta lista y se quedan.
- **Lo demás de la observabilidad de antes:** Grafana en staging, el tablero `nexus-margin` y Langfuse en modo vacío.
- **Error Tracking** no está activado en la org.
- **Staging se aparca cada noche**, de 03:00 a 09:00 (Europe/Madrid): sus servicios bajan a cero.
- **Las etiquetas no coinciden entre fuentes.** Los logs dicen `env:prod` y `service:runner`; las métricas de la app, `env:production` y `service:nexus-runner`; las de AWS, `environment:prod`.
- **No todo tiene métrica.** De las métricas desde logs, las de entrantes, salientes, modelos y herramientas solo cuentan prod, por el tope de 300 series (099, data-model §3.3). Ningún campo mide el tiempo desde que llega un mensaje hasta que sale la respuesta. `runner`, `egress` y `metering` solo escriben un log al arrancar y al parar.
- **El destinatario de los P1** está en el parámetro de SSM `/nexus/shared/datadog-p1-handle`, fuera de git (decisión de Luis del 2026-12-10).

### Lo que cambia respecto a la propuesta de ADR-051

Decidido al especificar, a revisar por Luis:

1. **El tablero Producto va con la spec C.** Sale de RUM y Product Analytics, que no existen hasta C. A3 monta tres tableros.
2. **«API caída» no usa todavía un test sintético**, porque los sintéticos son de la spec C. Hasta entonces se apoya en la proporción de 5xx del balanceador y en los destinos sin salud. Cuando C añada el test de `/health/ready`, entra en este monitor.
3. **Staging nunca suena.** Sus monitores llegan como mucho a P2 y no nombran a nadie. El simulacro de staging demuestra que los monitores saltan. El aviso en el teléfono se demuestra en prod con la notificación de prueba de Datadog sobre cada P1, sin provocar un incidente.
4. **Los monitores van por entorno, como el envío.** Primero staging; prod entra en el paso a `main`, con el criterio 11.2 de la 099.
5. **El gasto se vigila en unidades, no en dólares.** Datadog no da el coste estimado como métrica. Hay un P3 si las series pasan de 300 y otro si los logs indexados de un día pasan del 80 % de la cuota de su índice. El aviso al 80 % del techo en dólares de ADR-051 rige desde el mes 13: pasa a la revisión del mes 10.
6. **Los monitores de staging se silencian mientras staging está aparcado**, de 03:00 a 09:00 (Europe/Madrid). Si no, los de ausencia saltarían cada noche.
7. **La regla de tareas que no arrancan se sustituye por dos monitores:** «Servicio sin logs» y uno nuevo, de P2, que salta si un servicio pasa 10 minutos con menos tareas en marcha de las que pide.
8. **«Contesta a tiempo» mide el turno, no la espera.** Ningún campo mide desde la llegada del mensaje hasta la respuesta. El objetivo usa el tiempo del turno (p95 por debajo de 30 s en el 95 % de los intervalos de 5 minutos). La espera en la cola la vigila «Cola de entrada atascada». Medir de punta a punta pide un campo nuevo en el código, y queda para cuando haga falta.
9. **«Servicio sin logs» vigila `api` y `scheduler`**, los dos que escriben siempre. Para `runner`, `egress` y `metering`, que no escriben si no hay trabajo, el mismo P1 salta con el aviso de worker sin latido del vigilante de la plataforma.
10. **«Proveedor LLM caído» cuenta fallos, no porcentajes.** No hay una métrica de llamadas totales, y crearla por proveedor y entorno rompería el tope de 300 series.
11. **Los monitores leen una métrica cuando hay una que cuenta los dos entornos, y si no, los logs indexados.** Así staging y prod tienen el mismo monitor, y el simulacro de staging prueba lo que correrá en prod. Si prod llena su cuota diaria de logs, los monitores de logs dejan de ver: el P3 de gasto avisa al 80 % de la cuota, antes de que pase.

## Escenarios de usuario y pruebas *(obligatorio)*

### Historia 1: lo que no puede esperar suena en el teléfono de Luis (Prioridad: P1)

Cuando un cliente final se queda sin respuesta, o hay riesgo para los datos o el dinero, Luis recibe un aviso en la app de Datadog a cualquier hora. El aviso dice qué pasa, cuál es el primer paso y dónde mirar.

**Por qué esta prioridad**: es lo que hoy no existe. Los 5xx del webhook de Meta pasan sin aviso, y Meta desactiva un webhook que falla.

**Prueba independiente**: en staging, el simulacro (una clave de modelo inválida) pone en alerta «Proveedor LLM caído» en menos de 10 minutos, y vuelve a OK al arreglarla. En prod, la notificación de prueba de cada P1 llega al teléfono de Luis.

**Escenarios de aceptación**:

1. **Dado** que entran 10 mensajes que el agente debe contestar en 30 minutos, **cuando** no sale ninguna respuesta, **entonces** salta «Agentes en silencio».
2. **Dado** un proveedor de modelos que falla, **cuando** 3 turnos agotan sus intentos en 10 minutos, **entonces** salta «Proveedor LLM caído» con el proveedor en el aviso.
3. **Dado** el webhook de Meta, **cuando** responde 3 veces con 5xx en 10 minutos, **entonces** salta «Webhook de Meta con errores».
4. **Dado** cualquier evento de fuga de aislamiento, **cuando** aparece una sola vez, **entonces** salta «Fuga de aislamiento».
5. **Dado** un servicio de la lista, **cuando** pasa 10 minutos sin escribir un log, **entonces** salta «Servicio sin logs» con el servicio en el aviso.
6. **Dado** staging, **cuando** salta cualquiera de los anteriores, **entonces** no suena en ningún teléfono.

---

### Historia 2: lo que se degrada se ve sin sonar (Prioridad: P2)

Lo que empeora, o le pasa a un cliente concreto, aparece en la app de Datadog sin sonar: cobros, rechazos de Meta, mensajes muertos, tareas periódicas que no corren, errores de la consola, negocios sin saldo, respuestas más lentas, datos al límite, servicios con menos tareas de las pedidas y errores nuevos.

**Por qué esta prioridad**: sustituye a la mayoría de las alarmas de CloudWatch. Sin ella, no se pueden retirar.

**Prueba independiente**: cada monitor P2 tiene en staging una consulta que devuelve datos, o queda marcado como solo de prod con su razón, y la tabla de sustitución cubre cada alarma de CloudWatch.

**Escenarios de aceptación**:

1. **Dado** un negocio, **cuando** acumula 5 mensajes descartados por saldo en una hora, **entonces** salta «Cliente sin saldo» para ese negocio, sin datos del cliente final.
2. **Dado** la cola de mensajes muertos, **cuando** crece, **entonces** salta «Mensajes muertos nuevos». Si se queda igual de llena, no salta.
3. **Dado** una tarea periódica crítica, **cuando** pasan dos periodos sin que acabe una pasada, **entonces** salta «Cron crítico sin correr» con su nombre.
4. **Dado** un error que no se había visto, **cuando** aparece en los logs, **entonces** Error Tracking lo agrupa y salta «Error nuevo».

---

### Historia 3: tres objetivos y tres tableros responden «¿va todo bien?» (Prioridad: P2)

Luis abre Pulso en el teléfono cada mañana y durante un incidente, y ve si todo contesta. Los objetivos de servicio dicen cuánto margen queda en el mes.

**Por qué esta prioridad**: los monitores avisan; los tableros explican. Sin tableros, un aviso obliga a construir la consulta en el momento.

**Prueba independiente**: los tres tableros y los tres objetivos existen, cargan con datos de staging donde los hay, y ningún panel agrupa una métrica por negocio.

**Escenarios de aceptación**:

1. **Dado** Pulso, **cuando** se abre en el teléfono, **entonces** muestra respondidos frente a elegibles en 24 h, el p95 de respuesta, los 5xx y los fallos de modelo de la última hora, los monitores en alerta y los despliegues.
2. **Dado** «El agente contesta», **cuando** termina un mes, **entonces** dice qué parte de los mensajes elegibles tuvo respuesta, frente a una meta del 99 %.

---

### Historia 4: tendencias y gasto para la revisión semanal (Prioridad: P3)

La caché de prompts baja y el gasto de la herramienta se ven en la revisión semanal, sin sonar.

**Por qué esta prioridad**: solo cuesta dinero, y el año 1 lo cubren los créditos.

**Prueba independiente**: los dos P3 existen y tienen datos en staging.

**Escenarios de aceptación**:

1. **Dado** las series de métricas de la org, **cuando** pasan de 300, **entonces** salta «Gasto de Datadog».

---

### Historia 5: se retira lo de antes (Prioridad: P3)

Con los monitores probados, desaparecen las alarmas de CloudWatch, los temas SNS, la regla de tareas que no arrancan, Grafana de staging, `nexus-margin`, Langfuse y el envío doble de logs.

**Por qué esta prioridad**: ahorra unos 10 US$ al mes en AWS y deja un solo sitio donde mirar. Hecho antes de tiempo, deja ciego a prod.

**Prueba independiente**: tras la retirada de staging, no queda en staging ninguna alarma de CloudWatch salvo las del autoescalado. Los monitores de Datadog siguen en OK, o saltan cuando deben.

**Escenarios de aceptación**:

1. **Dado** una alarma de CloudWatch, **cuando** se retira, **entonces** su sustituto ya existe en Datadog y ha pasado el simulacro.
2. **Dado** prod, **cuando** no se cumple el criterio 11.2 de la 099 o sus monitores no llevan una semana en marcha, **entonces** no se retira nada de prod.

---

### Casos límite

- **Staging se aparca cada noche.** Sin silencio, «Servicio sin logs» saltaría todas las noches a las 03:00.
- **Staging tiene poco tráfico.** Un monitor de proporción con un denominador pequeño dispararía en falso: cada monitor de proporción exige un volumen mínimo.
- **Un monitor sin datos.** «Servicio sin logs» salta precisamente cuando faltan datos. El resto no salta por falta de datos, para no avisar cuando staging está parado.
- **El enrutador de logs se cae.** «Servicio sin logs» salta en todos los servicios a la vez: el aviso dice que puede ser el envío, no el servicio.
- **Un monitor de prod antes de que prod mande.** No existe: prod entra en el paso a `main`.
- **El destinatario de los P1 cambia.** Se cambia el parámetro de SSM y se aplica, sin tocar el código.
- **Datadog no está disponible.** Los avisos no llegan. Mientras dura el envío doble, CloudWatch sigue teniendo los logs. Después, se acepta como riesgo de un único proveedor (ADR-051).

## Requisitos *(obligatorio)*

### Requisito 1: los P1 suenan solo a Luis y solo en prod

**Historia de usuario:** Como responsable de Auphere, quiero que lo urgente me suene en el teléfono y nada más me suene, para actuar a tiempo sin acostumbrarme a ignorar avisos.

#### Criterios de aceptación

1. WHERE un monitor es P1 y su entorno es prod EL sistema DEBE notificar al usuario de Datadog guardado en `/nexus/shared/datadog-p1-handle`, y a nadie más.
2. WHERE el entorno es staging EL sistema NO DEBE notificar a nadie, y la prioridad de sus monitores NO DEBE ser mayor que P2.
3. WHERE un monitor es P2 o P3 EL sistema NO DEBE notificar a nadie: se ve en la app de Datadog y en su lista de monitores.
4. El sistema NO DEBE guardar en el repositorio el usuario de Datadog de los P1.
5. Cada monitor DEBE decir en su mensaje qué significa, cuál es el primer paso y dónde mirar, y NO DEBE incluir datos del cliente final: solo el entorno, el servicio, el proveedor, la tarea periódica o el `tenant_id`.

### Requisito 2: los siete P1

**Historia de usuario:** Como responsable de Auphere, quiero un aviso cuando un cliente final deja de recibir respuesta o hay riesgo para los datos, para enterarme antes que el cliente.

#### Criterios de aceptación

1. WHEN en 30 minutos entran 10 o más mensajes que el agente debe contestar y no sale ninguna respuesta THEN el sistema DEBE poner en alerta «Agentes en silencio».
2. WHEN en 10 minutos 3 o más llamadas al modelo de un mismo proveedor agotan sus intentos o fallan THEN el sistema DEBE poner en alerta «Proveedor LLM caído», por proveedor.
3. WHEN la ruta del webhook de Meta responde 3 o más veces con 5xx en 10 minutos THEN el sistema DEBE poner en alerta «Webhook de Meta con errores».
4. WHEN más del 5 % de las peticiones al balanceador acaban en 5xx en 5 minutos, con un mínimo de 20 peticiones, o el balanceador tiene algún destino sin salud durante 5 minutos, THEN el sistema DEBE poner en alerta «API caída».
5. WHEN el mensaje más antiguo de la cola de entrada lleva más de 120 s durante 10 minutos THEN el sistema DEBE poner en alerta «Cola de entrada atascada».
6. WHEN `api` o `scheduler` pasa 10 minutos sin escribir un log, o el vigilante de la plataforma avisa de que `runner`, `egress` o `metering` dejó de latir, THEN el sistema DEBE poner en alerta «Servicio sin logs» para ese servicio.
7. WHEN aparece un evento de fuga de aislamiento (un aviso de aislamiento o una herramienta fuera de la lista blanca) THEN el sistema DEBE poner en alerta «Fuga de aislamiento» en el primer evento.

### Requisito 3: los P2

**Historia de usuario:** Como operador, quiero ver lo que se degrada sin que me suene, para revisarlo a tiempo.

#### Criterios de aceptación

1. WHEN el webhook de cobros responde con 5xx, o se registra un evento de cobro muerto, un débito o un cargo fallido, THEN el sistema DEBE poner en alerta «Cobro roto».
2. WHEN Meta rechaza 20 o más envíos con el mismo código en 10 minutos THEN el sistema DEBE poner en alerta «Meta rechaza envíos», por código.
3. WHEN un mensaje pasa a una cola de mensajes muertos THEN el sistema DEBE poner en alerta «Mensajes muertos nuevos». Una cola que sigue igual de llena NO DEBE hacerlo saltar.
4. WHEN una tarea periódica crítica (cobranza, renovación de saldo, recibos y retención) pasa dos periodos sin terminar una pasada THEN el sistema DEBE poner en alerta «Cron crítico sin correr», por tarea.
5. WHEN la consola responde más de 10 veces con 5xx en 15 minutos THEN el sistema DEBE poner en alerta «Errores en la consola».
6. WHEN un negocio acumula 5 o más mensajes descartados por saldo en una hora THEN el sistema DEBE poner en alerta «Cliente sin saldo», por negocio.
7. WHEN el p95 del tiempo de respuesta dobla el de la semana anterior durante 30 minutos THEN el sistema DEBE poner en alerta «Respuesta más lenta».
8. WHEN Aurora pasa del 90 % de su capacidad o del 80 % de sus conexiones, o Valkey del 75 % de su memoria, durante 10 minutos, THEN el sistema DEBE poner en alerta «Datos al límite».
9. WHEN Error Tracking abre un problema nuevo o reabre uno resuelto THEN el sistema DEBE poner en alerta «Error nuevo».
10. WHEN un servicio pasa 10 minutos con menos tareas en marcha de las que pide THEN el sistema DEBE poner en alerta «Servicio por debajo de lo pedido».
11. WHEN Aurora rechaza un acceso por contraseña o el líder del scheduler falla al renovar su turno THEN el sistema DEBE poner en alerta, por separado, «Acceso a la base rechazado» y «Líder del scheduler caído» (las dos alarmas creadas a mano).
12. WHEN se registra un aviso interno de plataforma o de conciliación de Meta THEN el sistema DEBE poner en alerta «Aviso de plataforma», por tipo (las alarmas que hoy leen los grupos de CloudWatch). Los tipos que ya cubre un P1 (cola atascada, worker sin latido) no se repiten aquí.

### Requisito 4: los P3

**Historia de usuario:** Como responsable de Auphere, quiero ver en la revisión semanal lo que solo cuesta dinero.

#### Criterios de aceptación

1. WHEN la proporción de lectura de la caché de prompts baja de 0,3 durante una hora, con un mínimo de 20 llamadas, THEN el sistema DEBE poner en alerta «Caché de prompts baja».
2. WHEN las series de métricas propias de la org pasan de 300, o los logs indexados de un día pasan del 80 % de la cuota de su índice, THEN el sistema DEBE poner en alerta «Gasto de Datadog».

### Requisito 5: objetivos y tableros

**Historia de usuario:** Como responsable de Auphere, quiero saber cuánto margen queda en el mes y ver el estado en una pantalla, para decidir sin construir consultas.

#### Criterios de aceptación

1. El sistema DEBE tener tres objetivos a 30 días:
   - «El agente contesta», con una meta del 99 %: turnos que acaban con respuesta o con un paso a persona por diseño, frente a todos los turnos. Cuentan como malos los que fallan por el modelo y los que se rompen.
   - «Contesta a tiempo», con una meta del 95 %: intervalos de 5 minutos en que el p95 del turno está por debajo de 30 s.
   - «Los webhooks y la API responden», con una meta del 99,9 %: peticiones sin 5xx en los webhooks y la consola.
2. El sistema DEBE tener los tableros Pulso, «Clientes finales y agentes» y Plataforma, con los paneles de la propuesta de ADR-051.
3. Ningún objetivo ni panel DEBE agrupar una métrica por negocio. El desglose por negocio sale de consultas de logs.
4. WHERE un objetivo o un panel necesita una señal que solo existe en prod EL sistema DEBE decirlo en el propio panel, en lugar de mostrarlo vacío sin explicación.

### Requisito 6: Error Tracking

**Historia de usuario:** Como operador, quiero los errores agrupados por causa, para ver lo nuevo después de cada despliegue.

#### Criterios de aceptación

1. El sistema DEBE agrupar en Error Tracking los logs de error de los servicios de la app de los entornos que mandan.
2. El sistema NO DEBE mandar a Error Tracking nada que no pase por la cadena de logs de la 096 y por el escáner de la 099.

### Requisito 7: todo como código, por entorno

**Historia de usuario:** Como operador, quiero cada monitor, objetivo y tablero en el repositorio, para revisarlo en un PR y recrearlo si se borra.

#### Criterios de aceptación

1. El sistema DEBE definir los monitores, objetivos y tableros en `50-datadog`, y nadie DEBE crearlos a mano en Datadog.
2. WHERE un entorno no está en la lista de entornos que mandan EL sistema NO DEBE tener monitores de ese entorno.
3. Cada monitor DEBE llevar las etiquetas de entorno, prioridad y servicio, y su prioridad DEBE ser coherente con el criterio 1.2.
4. Las series propias de la org NO DEBEN pasar de 300, contando las métricas desde logs que A3 añada.
5. WHILE staging está aparcado EL sistema NO DEBE evaluar como alerta sus monitores.

### Requisito 8: la retirada

**Historia de usuario:** Como responsable de Auphere, quiero quitar lo que Datadog sustituye, para pagar y mirar un solo sitio.

#### Criterios de aceptación

1. El sistema NO DEBE retirar una alarma de CloudWatch hasta que su sustituto exista en Datadog y haya pasado el simulacro del entorno.
2. WHEN pasa el simulacro de staging THEN el sistema DEBE retirar de staging:
   - sus alarmas de CloudWatch, salvo las del autoescalado;
   - su tema de alertas y la regla de tareas que no arrancan;
   - Grafana;
   - la salida a CloudWatch del enrutador de logs de los servicios que mandan a Datadog.
   Sus grupos de logs se borran al acabar su retención.
3. WHEN se cumple el criterio 11.2 de la 099 y los monitores de prod llevan una semana en marcha THEN el sistema DEBE retirar lo mismo de prod, más `nexus-margin` y las dos alarmas creadas a mano.
4. El sistema DEBE dejar de depender de Langfuse: sin cliente, sin variables de configuración y sin la dependencia.
5. El sistema NO DEBE retirar el grupo de logs de un servicio que no manda a Datadog (`litellm`).

### Requisito 9: pruebas que lo sostienen

**Historia de usuario:** Como revisor, quiero que lo anterior se compruebe antes de fusionar.

#### Criterios de aceptación

1. Una prueba estática DEBE comprobar que cada monitor de la lista existe con su prioridad, sus etiquetas, su mensaje y su entorno, y que los de staging no notifican.
2. Una prueba de aislamiento DEBE comprobar que ningún monitor, objetivo o panel agrupa una métrica por negocio ni lleva un campo del cliente final.
3. Una prueba DEBE comprobar que cada alarma de CloudWatch tiene su sustituto en la tabla de sustitución.

### Entidades clave

No toca datos de negocio ni tablas. La configuración vive en Datadog, definida en Terraform:

- **Monitor**: nombre, consulta, umbral, prioridad, entorno, servicio y mensaje con el primer paso.
- **Objetivo de servicio**: señal buena, señal total, meta y ventana.
- **Tablero**: paneles con sus consultas.

## Criterios de éxito *(obligatorio)*

- **CE-001**: en el simulacro de staging (una clave de modelo inválida), «Proveedor LLM caído» salta en menos de 10 minutos y vuelve a OK en menos de 15 tras arreglarla.
- **CE-002**: las 30 alarmas de CloudWatch y la regla de tareas que no arrancan tienen su sustituto en Datadog antes de retirarse, sin excepciones.
- **CE-003**: en prod, la notificación de prueba de cada P1 llega al teléfono de Luis en menos de un minuto.
- **CE-004**: en las dos primeras semanas de prod, ningún P1 salta dos veces sin que haya algo que hacer. Si pasa, se revisa su umbral.
- **CE-005**: tras la retirada de staging, no queda en staging ninguna alarma de CloudWatch, tema SNS ni Grafana, salvo las alarmas del autoescalado.
- **CE-006**: Pulso responde en una sola pantalla de teléfono si todo contesta: respondidos, tiempo del turno (p95, o la media mientras no haya percentiles: research R9), 5xx, fallos de modelo y monitores en alerta.

## Fuera de alcance

- **El panel de administración (spec B)**: el contador de alertas, el estado y los errores en el admin leen lo que A3 crea.
- **RUM, Product Analytics, sintéticos, la app móvil y el tablero Producto (spec C)**: dependen del SDK de RUM.
- **El rediseño del admin (spec D).**
- **El aviso en dólares al 80 % del techo**: rige desde el mes 13 y pasa a la revisión del mes 10.
- **On-Call, guardias o PagerDuty**: los P1 suenan a una sola persona.
- **Agent y APM**: descartados en ADR-051.

## Supuestos

- Luis tiene la app de Datadog en su teléfono, con los avisos permitidos, y su usuario de Datadog es el del parámetro de SSM.
- Error Tracking sobre logs se activa una vez en la org. Si no se puede por API, lo activa Luis desde la página de Error Tracking, y queda anotado.
- Los logs de la app de staging llegan a Datadog (099 T014) antes de aplicar los monitores que los leen.
- Staging tiene poco tráfico: los umbrales de la propuesta son los de prod, y los de proporción llevan un volumen mínimo para no saltar en falso.
