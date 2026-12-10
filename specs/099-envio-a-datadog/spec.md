# Especificación: envío a Datadog

**Rama**: `099-envio-a-datadog` · **Creada**: 2026-12-09 · **Estado**: Borrador

**Entrada**: descripción del usuario: "Spec A2 de ADR-051 (el transporte). Los logs de los servicios van a Datadog por FireLens. Las métricas de la app, por OTLP directo. Las dos métricas del autoescalado, por `PutMetricData`. Los logs de Aurora, por Firehose. La integración con AWS es de solo lectura, en eu-south-2 y con cuatro espacios. El módulo `50-datadog` lleva pipelines, índices con cuota, exclusiones, el escáner, el archivo en S3 y las métricas desde logs. Primero una semana de envío doble; después se retiran ADOT, X-Ray, EMF y los grupos de logs."

## Encabezado Auphere *(obligatorio)*

| Campo | Valor |
|---|---|
| **Superficie de confianza** | `0`: ninguna superficie de agente nueva. Pero **los datos de operación salen a un tercero**: Datadog (EU1, Alemania) es un subencargado nuevo. Además, una cuenta de AWS ajena (la de Datadog) asume un rol de solo lectura en la nuestra. Por eso pasa por `/cso` y por una lectura de RGPD |
| **Garantías de aislamiento tocadas** | **6, Log + trace tagging**: `tenant_id` y `channel_id` viajan a Datadog como atributos de log y nunca como etiqueta de métrica. Además: privacidad del cliente final en un tercero (la red del escáner) y mínimo privilegio del rol que asume Datadog |
| **Nota de KB que la justifica** | [[ADR-051-observabilidad-en-datadog]] en `/Users/lmatos/Work/Auphere/nexus/decisions/` |
| **Qué se mide** | Nada del partner. El gasto propio en Datadog (uso estimado) y en AWS (Firehose, `PutMetricData`) se mide frente al techo de ADR-051 |

## Contexto

Estado de `develop` 5bb7db55 (la spec 096 ya está en staging):

- **Logs.** Cada contenedor de ECS escribe en su grupo de CloudWatch (`/nexus/<entorno>/<servicio>`), con 90 días de retención en prod y 30 en staging:
  - los cinco servicios de la app: `api`, `runner`, `scheduler`, `egress` y `metering`;
  - `pgbouncer` y `migrate`;
  - `litellm` (solo staging);
  - `renderer` (apagado);
  - `grafana` (solo staging).

  Desde la 096, las líneas de las imágenes `api` y `worker` son JSON limpio: seudónimo del cliente final, `tenant_id`, `version` y `error.*`. Quedan tres excepciones conocidas:
  - unas 14 líneas por worker al arrancar, que se saltan `logging`: LiteLLM imprime «Provider List» y LangGraph un aviso de deprecación;
  - `alembic env.py` en la migración;
  - dos eventos (`media_fetch.failed` y `webhook.tiktok.media_download_failed`) que escriben la URL firmada del adjunto en el CDN de Meta.
- **Métricas de la app.** Las tareas de la app llevan un contenedor ADOT que recibe OTLP y lo publica en CloudWatch como EMF (espacio `Nexus`, grupo `/nexus/<entorno>/emf`).
  - Son 11 instrumentos.
  - Dos llevan **la etiqueta del negocio**: `turn_latency_ms` y `turn_errors_total`.
  - Dos de ellos mueven el autoescalado:
    - `queue_oldest_pending_seconds`, con la dimensión `stream`, escala `runner` y lo lee también la alarma `runner-queue-stalled`;
    - `outbound_pending_messages`, sin dimensiones, escala `egress`.
  - ADOT exporta también a X-Ray, pero las trazas están apagadas desde el 11 de noviembre.
- **Alarmas que leen logs.** Cuatro filtros de métricas sobre los grupos de CloudWatch alimentan alarmas de prod:
  - `platform_alert`;
  - `ops.meta_reconciliation`;
  - `password authentication failed`, en varios grupos;
  - `leader.term_failed`.

  Si un grupo desaparece, su alarma se queda sin datos.
- **Aurora** exporta sus logs de Postgres a CloudWatch (`enabled_cloudwatch_logs_exports = ["postgresql"]`), con las consultas de más de 2 s. Esos logs no pasan por la cadena de la 096, y llevan datos:
  - en una semana de staging, 3 de sus 39 líneas traen los parámetros de la consulta (`DETAIL: parameters: …`), y Postgres repite en `DETAIL` la fila de un error;
  - sus grupos, en staging y en prod, no caducan nunca.
- **Paso 0 de ADR-051, hecho el 2026-12-06.** Existen las claves `nexus-staging` y `nexus-prod` en los secretos `nexus/staging/datadog` y `nexus/prod/datadog`. La cuenta de servicio `nexus-terraform` tiene su clave de aplicación en `nexus/shared/datadog-terraform`. Los tres secretos están fuera de Terraform.
- **Créditos.** Datadog puede sacar a Auphere de su programa para startups tras tres meses sin uso: **staging tiene que mandar datos antes del 2027-02-11**.

### Lo que cambia respecto a la propuesta de ADR-051

Decidido al especificar, a revisar por Luis:

1. **Los grupos de logs de CloudWatch no se retiran en esta spec.** Cuatro alarmas de prod los leen, y las alarmas se retiran en A3, cuando sus monitores las sustituyen. A2 termina con el **envío doble** en marcha; la retirada de los grupos pasa a A3. ADOT, EMF y X-Ray sí se retiran aquí, en cuanto el autoescalado y `runner-queue-stalled` lean la métrica nueva.
2. **Staging no manda métricas de la app a Datadog, salvo mientras se verifica** que la entrada OTLP sin Agent no cobra por tarea. La verificación tiene un plazo cerrado y después se apaga. Así se resuelve la contradicción de la propuesta entre «staging no envía métricas» y «se comprueba en staging».
3. **Las métricas pierden la etiqueta del negocio.** Lo pide el criterio «por negocio, nunca como etiqueta». Lo que se mira por negocio sale de los logs.
4. **No se envían los logs de `litellm`.** Es un proxy solo de staging que lleva tráfico de modelos y puede llevar prompts. Se queda en CloudWatch hasta que se decida su futuro. `renderer` está apagado: si se enciende, se decide entonces. `grafana` se retira en A3.
5. **Hasta `main`, la integración con AWS solo recoge métricas de recursos de staging**, filtradas por la etiqueta `Environment`. La cuenta de AWS y la org de Datadog son una sola para los dos entornos: así, aplicar A2 en staging no saca a Datadog nada de prod antes de tiempo.
6. **Staging empieza a mandar sin esperar al aviso a los clientes**, que solo frena prod. Se apoya en que staging lleva tráfico de prueba y no datos de clientes reales. Es una lectura legal y la decide Luis: si en staging hay pruebas con personas reales (equipos de un partner, sus clientes), staging espera al aviso igual que prod. **Respuesta de Luis (2026-12-09): las pruebas de staging las ha hecho solo el equipo de Auphere.** Staging manda sin esperar al aviso.
7. **Los logs de Aurora solo salen limpios.** Postgres deja de escribir los parámetros y el detalle de los errores, y sus grupos pasan a 1 día de retención. Hasta entonces, no se envían.

## Escenarios de usuario y pruebas *(obligatorio)*

### Historia 1: los logs de staging se leen en Datadog (Prioridad: P1)

Como operador de Auphere, quiero leer en Datadog los logs de los servicios de staging, separados por servicio, entorno y versión, para dejar de abrir CloudWatch y no perder los créditos por falta de uso.

**Por qué esta prioridad**: sola cumple el plazo de los créditos y es la base de A3, la B y la C. Mientras dura el envío doble, CloudWatch sigue igual: si algo falla en Datadog, no se pierde nada.

**Prueba independiente**: tras el despliegue en staging, cada servicio de la lista aparece en Datadog con su `service`, su `env:staging` y su `version`. El recuento de líneas de 24 h en Datadog coincide con el de CloudWatch.

**Escenarios de aceptación**:

1. **Dado** staging con A2 desplegada, **cuando** `api` escribe un `http.request`, **entonces** Datadog la recibe con `service:api`, `env:staging`, la `version` del commit y el `status` sacado de su nivel, **y** CloudWatch recibe la misma línea.
2. **Dado** un worker que arranca, **cuando** escribe sus líneas de arranque, **entonces** todas llegan como JSON de la cadena de la 096. Ninguna llega como texto suelto sin versión.
3. **Dado** el despliegue que lanza la tarea `migrate`, **cuando** termina, **entonces** sus últimas líneas están en Datadog y en CloudWatch, aunque la tarea viva segundos.
4. **Dado** `litellm` en marcha en staging, **cuando** escribe, **entonces** su línea va a CloudWatch y no a Datadog.

---

### Historia 2: Datadog guarda lo justo y tapa lo que se cuele (Prioridad: P1)

Como responsable de Auphere, quiero que Datadog guarde cada log el tiempo decidido, con un tope de gasto, y que tape cualquier dato personal que se haya colado, para cumplir el DPA de Datadog y el techo de 120 US$ al mes.

**Por qué esta prioridad**: sin ella, la Historia 1 manda datos sin red y sin tope. Se despliegan juntas.

**Prueba independiente**:
- Una línea de prueba con un teléfono y un correo llega a Datadog con los dos tapados.
- Los dos índices guardan 15 días, la retención del contrato (enmienda del 2026-12-09: Datadog rechazó 7 y 30, y Luis eligió la del contrato).
- Cada índice tiene su cuota diaria.
- El archivo en S3 recibe los logs.

**Escenarios de aceptación**:

1. **Dado** un log de staging, **cuando** se indexa, **entonces** se guarda 15 días, igual que uno de prod. Los dos se archivan 12 meses en S3, en eu-south-2.
2. **Dado** un índice que alcanza su cuota del día, **cuando** llegan más líneas, **entonces** dejan de indexarse, pero se siguen archivando y siguen contando para las métricas desde logs.
3. **Dado** un log que lleva un teléfono, un correo, un IBAN, una tarjeta o una clave de API, **cuando** entra, **entonces** el escáner lo tapa antes de indexarlo.

---

### Historia 3: las métricas de la app llegan sin etiqueta por negocio (Prioridad: P2)

Como operador, quiero las métricas de la app de prod en Datadog con un número de series acotado, para vigilar latencias y fallos sin que la factura crezca con cada cliente.

**Por qué esta prioridad**: los monitores de A3 las necesitan, pero los logs ya dan lo esencial.

**Prueba independiente**: en el entorno que manda métricas, las series de la org no pasan de 300. Ninguna lleva negocio, usuario ni el identificador de la tarea.

**Escenarios de aceptación**:

1. **Dado** un turno, **cuando** se mide su latencia, **entonces** la serie lleva intención y canal, pero no el negocio.
2. **Dado** un despliegue que cambia todas las tareas, **cuando** las nuevas empiezan a medir, **entonces** no aparecen series nuevas por tarea.
3. **Dado** staging fuera del plazo de verificación, **cuando** la app mide, **entonces** no manda nada a Datadog.

---

### Historia 4: el autoescalado no depende de ADOT (Prioridad: P2)

Como operador, quiero que `runner` y `egress` sigan escalando, y que `runner-queue-stalled` siga avisando, sin el contenedor ADOT, para quitar una pieza de cada tarea.

**Por qué esta prioridad**: es la condición para retirar ADOT, EMF y X-Ray. Hecho mal, la cola de entrada se atasca sin que nada escale.

**Prueba independiente**: la publicación nueva va a un espacio propio, distinto de `Nexus`, para no mezclarse con la de ADOT. Durante un día, con ADOT todavía en marcha, las dos series coinciden. Después, el autoescalado y la alarma pasan a leer la nueva, se retira ADOT, y una prueba de carga en staging escala `runner` y `egress` igual que antes.

**Escenarios de aceptación**:

1. **Dado** el claimer del `runner`, **cuando** mide la cola, **entonces** publica `queue_oldest_pending_seconds` en el espacio nuevo, con la dimensión `stream` y ninguna otra, como mucho una vez por minuto.
2. **Dado** el despachador de `egress`, **cuando** mide su cola, **entonces** publica `outbound_pending_messages` en el espacio nuevo, sin dimensiones.
3. **Dado** que todavía no se ha medido nada en un proceso, **cuando** toca publicar, **entonces** no publica un cero.

---

### Historia 5: la salud de AWS y los logs de Aurora, en Datadog (Prioridad: P2)

Como operador, quiero las métricas de ALB, Aurora, Valkey y ECS, y los logs de Postgres de Aurora, en Datadog, para ver la infraestructura en el mismo sitio que la app.

**Por qué esta prioridad**: A3 las sustituye por alarmas de datos al límite. Hasta entonces, las alarmas de CloudWatch siguen.

**Prueba independiente**:
- Las métricas de Aurora de staging aparecen en Datadog, y las de prod no aparecen hasta `main`.
- Un fallo de acceso provocado en la base de staging aparece en Datadog como log de Aurora.

**Escenarios de aceptación**:

1. **Dado** el rol de la integración, **cuando** Datadog lo asume, **entonces** solo lee métricas de eu-south-2, de los espacios de ECS, RDS, ElastiCache y ApplicationELB, y nada del espacio `Nexus` ni de `AWS/Usage`.
2. **Dado** el rol, **cuando** alguien intenta leer con él un secreto, un log de CloudWatch o un objeto de un bucket que no sea el archivo de logs, **entonces** AWS se lo niega.

---

### Historia 6: métricas desde logs para los monitores de A3 (Prioridad: P3)

Como operador, quiero contar en Datadog, sin tocar el código, las peticiones por superficie y estado, los mensajes por canal y resultado, y los fallos de modelo, herramienta y cron, para que A3 monte sus monitores sobre series baratas.

**Por qué esta prioridad**: solo la usa A3.

**Prueba independiente**: cada métrica desde logs de la lista existe y cuenta, en una hora de staging, lo mismo que una consulta de logs equivalente.

**Escenarios de aceptación**:

1. **Dado** un `http.request` con estado 503 en `/webhook/meta`, **cuando** entra, **entonces** suma uno a la serie de su superficie y su estado, aunque la línea no se indexe.

---

### Casos límite

- **Datadog caído o lento.** El servicio sigue atendiendo, y sus logs siguen llegando a CloudWatch. Lo que no se pudo mandar se reintenta mientras quepa en un búfer acotado; después se pierde en Datadog, pero no en CloudWatch.
- **Clave inválida o revocada.** Igual que Datadog caído. Además, el enrutador de logs deja un aviso que se ve en CloudWatch.
- **Cuota diaria alcanzada.** Lo deja de indexar Datadog, no la app. Lo que pase por encima se archiva igualmente y sigue contando para las métricas desde logs. Ojo: un monitor de logs de A3 deja de ver lo no indexado.
- **El enrutador de logs se cae.** No tumba el contenedor de la app, pero mientras está caído la tarea no escribe ni en Datadog ni en CloudWatch, y cuatro alarmas de prod leen CloudWatch. Por eso se reinicia solo en menos de un minuto.
- **Una tarea que vive segundos** (`migrate`, y una tarea que falla al arrancar). Sus últimas líneas tienen que llegar. Mientras dura el envío doble, CloudWatch las recibe igualmente; si Datadog las pierde, se anota.
- **Despliegue escalonado.** Dos versiones conviven unos minutos. Cada línea lleva la suya.
- **Aparcado nocturno de staging** (03:00–09:00). No hay logs, y no es un fallo. A3 lo silencia.
- **Una línea muy larga** (una traza de pila enorme). Llega cortada antes que perderse, y el corte no deja un JSON roto que no se pueda leer.
- **pgbouncer escribe texto, no JSON.** Se lee con su propio parser y lleva su nivel.
- **Una herramienta o un proveedor citan una URL firmada** en un error nuevo. La red del escáner la tapa si es un patrón conocido. Los dos eventos conocidos se arreglan en origen.
- **El exportador OTLP falla.** No se escribe un aviso por cada exportación fallida: como mucho uno cada pocos minutos.
- **Un recurso de AWS de prod sin la etiqueta `Environment`.** No se recoge hasta `main`. Una vez en `main`, se recoge todo lo de la región.

## Requisitos *(obligatorio)*

### Requisito 1: logs a Datadog en envío doble

**Historia de usuario:** Como operador, quiero los logs de cada servicio de la lista en Datadog sin dejar de tenerlos en CloudWatch, para cambiar de herramienta sin quedarme ciego si algo falla.

#### Criterios de aceptación

1. El sistema DEBE mandar a Datadog EU1 los logs de los contenedores `api`, `runner`, `scheduler`, `egress`, `metering`, `pgbouncer` y `migrate`, en staging y en prod.
2. WHILE dura el envío doble el sistema DEBE seguir mandando las mismas líneas a su grupo de CloudWatch de hoy, con la retención de hoy.
3. El sistema DEBE etiquetar cada línea en Datadog con `service` (el nombre del contenedor), `env` (`staging` o `prod`) y `version` (el commit de la imagen, cuando la línea lo lleva).
4. El sistema NO DEBE mandar a Datadog los logs de `litellm`, `renderer` ni `grafana`, ni los de ningún contenedor que no esté en la lista del criterio 1.1.
5. WHEN se añade un contenedor nuevo a una tarea THEN el sistema NO DEBE mandar sus logs a Datadog hasta que se añada a la lista.

### Requisito 2: solo sale lo limpio

**Historia de usuario:** Como responsable de privacidad, quiero que lo que sale a Datadog desde las imágenes de la app pase entero por la cadena de la 096, para que ninguna línea se salte el seudónimo ni la versión.

#### Criterios de aceptación

1. El sistema DEBE escribir como JSON de la cadena de la 096 toda línea de las imágenes `api` y `worker`, incluidas las del arranque (avisos de Python y lo que imprime LiteLLM) y las de la migración.
2. El sistema NO DEBE escribir en ningún log una URL firmada ni una URL con credenciales. Los eventos `media_fetch.failed` y `webhook.tiktok.media_download_failed` dejan de escribirla.
3. IF una biblioteca imprime directamente a la salida estándar, saltándose `logging`, THEN el sistema DEBE silenciarla o reconducirla a la cadena, y NO DEBE mandarla a Datadog como texto suelto.
4. El sistema DEBE mantener en verde todos los tests de aislamiento de logs de la 096.

### Requisito 3: retención y gasto

**Historia de usuario:** Como responsable de Auphere, quiero que Datadog guarde cada log el tiempo decidido y con un tope diario, para no pasar del techo de 120 US$ al mes.

#### Criterios de aceptación

1. El sistema DEBE indexar los logs de prod y los de staging 15 días, la retención del contrato.
2. El sistema DEBE archivar todos los logs enviados durante 12 meses, en un bucket de S3 de eu-south-2 que solo puedan escribir Datadog y Terraform, y DEBE poder rehidratarlos.
3. El sistema DEBE poner a cada índice una cuota diaria de eventos, fijada en el plan a partir del volumen medido y del techo de ADR-051.
4. El sistema DEBE excluir del índice, sin dejar de archivarlas, las líneas que el plan declare de bajo valor. Cada exclusión DEBE estar escrita con su porqué.
5. El sistema DEBE crear y gestionar todo lo anterior por Terraform, en `infra/terraform/50-datadog/`, y NO DEBE configurarlo a mano en la web de Datadog.

### Requisito 4: lectura y red del lado de Datadog

**Historia de usuario:** Como operador, quiero que Datadog lea cada campo con su significado y tape lo que se cuele, para buscar por nivel, error, ruta o negocio sin exponer datos personales.

#### Criterios de aceptación

1. El sistema DEBE sacar el `status` de cada línea de su nivel, y DEBE leer como atributos estándar `version`, `error.kind`, `error.message`, `error.stack`, `http.method`, `http.route` y `http.status_code`, tal como los escribe la 096.
2. El sistema DEBE dejar `tenant_id` y `channel_id` como atributos buscables de los logs.
3. El sistema DEBE pasar todo log por Sensitive Data Scanner, con reglas para teléfonos, correos, IBAN, tarjetas y claves de API (al menos AWS, OpenAI, Anthropic, Stripe y Meta), y DEBE tapar lo que encuentre antes de indexar.
4. El sistema DEBE leer las líneas de texto de `pgbouncer` con un parser propio que saque su nivel.

### Requisito 5: métricas de la app

**Historia de usuario:** Como operador, quiero las métricas de la app en Datadog sin pasar por un contenedor intermedio y sin etiquetas que multipliquen las series, para vigilar la app con un coste conocido.

#### Criterios de aceptación

1. El sistema DEBE mandar las métricas de la app de prod a Datadog por OTLP directo, sin el Agent de Datadog.
2. El sistema NO DEBE poner en ninguna métrica una etiqueta con el negocio, el usuario, el cliente final, el canal concreto ni el identificador de una tarea o de un proceso. `turn_latency_ms` y `turn_errors_total` pierden la etiqueta del negocio.
3. El sistema DEBE mantener las métricas propias, sumando las de la app y las sacadas de los logs de los dos entornos, por debajo de 300 series en la org.
4. WHERE el entorno es staging el sistema NO DEBE mandar métricas de la app a Datadog, salvo durante la verificación del Requisito 11.3.
5. IF la exportación falla THEN el sistema DEBE seguir funcionando sin perder turnos, y DEBE escribir como mucho un aviso cada cinco minutos por proceso.

### Requisito 6: autoescalado sin ADOT

**Historia de usuario:** Como operador, quiero que el autoescalado y la alarma de la cola lean una métrica publicada por la app, para retirar ADOT sin dejar de escalar.

#### Criterios de aceptación

1. El sistema DEBE publicar directamente en CloudWatch `queue_oldest_pending_seconds` (dimensiones `environment` y `stream`, una serie por entorno y stream de entrada) y `outbound_pending_messages` (solo `environment`), con el nombre y la unidad que leen hoy el autoescalado y `runner-queue-stalled`. Las publica en un espacio propio, distinto de `Nexus`, para que no se mezclen con las de ADOT mientras conviven.
   - *Enmienda del 2026-12-10.* Antes decía «dimensión `stream` y ninguna otra» y «sin dimensiones», copiando ADOT. Staging y prod comparten cuenta y región, así que las series de los dos entornos eran la misma: el autoescalado y la alarma de cada uno leían también la cola del otro. Se vio al preparar la prueba de carga de CE-005. La dimensión `environment` lleva el valor de `NEXUS_ENVIRONMENT` (`staging` o `production`).
2. El sistema NO DEBE publicar un valor antes de haber medido, ni un cero que no se haya medido.
3. El sistema DEBE dar a cada tarea permiso para publicar solo en ese espacio.
4. WHEN la métrica nueva ha coincidido con la de ADOT durante al menos un día en staging (enmienda del 2026-12-10: la de ADOT mezcla los dos entornos, así que la comparación es en reposo; la prueba bajo carga es CE-005, después del cambio) THEN el autoescalado de `runner` y `egress` y la alarma `runner-queue-stalled` DEBEN pasar a leer la nueva. Después se DEBEN retirar el contenedor ADOT de todas las tareas, el grupo `/nexus/<entorno>/emf` y la regla de muestreo de X-Ray, y el sistema DEBE dejar de exportar trazas.
5. IF la publicación falla THEN el sistema DEBE seguir atendiendo turnos y envíos, y DEBE escribir como mucho un aviso cada cinco minutos por proceso.

### Requisito 7: métricas de AWS y logs de Aurora

**Historia de usuario:** Como operador, quiero ver la infraestructura de AWS en Datadog con un rol que solo lee lo necesario, para no abrir más permisos de los que la integración pide.

#### Criterios de aceptación

1. El sistema DEBE dar a Datadog un rol de AWS que solo pueda asumir la cuenta de Datadog, con su identificador externo.
2. El rol DEBE limitarse a leer métricas y a describir recursos de eu-south-2, y a escribir y leer el bucket del archivo de logs (criterio 3.2). NO DEBE poder leer secretos, parámetros cifrados, logs de CloudWatch ni ningún otro bucket.
3. El sistema DEBE recoger solo los espacios `AWS/ECS`, `AWS/RDS`, `AWS/ElastiCache` y `AWS/ApplicationELB`, y NO DEBE recoger `Nexus` ni `AWS/Usage`.
4. WHILE A2 no esté en `main` el sistema DEBE recoger solo las métricas de recursos con la etiqueta `Environment=staging`.
5. El sistema NO DEBE dejar que Postgres escriba en sus logs los parámetros de una consulta ni los valores de una fila (el `DETAIL` de un error).
6. WHEN se cumple el criterio 7.5 en un entorno THEN el sistema DEBE mandar a Datadog los logs de Postgres de Aurora de ese entorno por Firehose, con un respaldo en S3 de lo que no se pueda entregar. Antes, NO DEBE mandarlos.
7. El sistema DEBE dejar los grupos de CloudWatch de Aurora con 1 día de retención, en los dos entornos, se envíen o no.

### Requisito 8: métricas desde logs

**Historia de usuario:** Como operador, quiero series baratas sacadas de los logs, para que A3 vigile sin consultar logs indexados.

#### Criterios de aceptación

1. El sistema DEBE crear en Datadog métricas desde logs para:
   - `http.request` por superficie y por estado. La superficie la saca el pipeline de la plantilla de ruta: webhook de Meta, webhook de Stripe, consola, admin, API pública y resto;
   - `inbound.outcome` por canal (`provider`) y por resultado;
   - `outbound.outcome` por resultado;
   - `llm.call_complete` fallidos por proveedor y por tipo;
   - `tool.call_complete` fallidos por herramienta;
   - `cron.run_complete` fallidos por cron.
2. El sistema NO DEBE agrupar ninguna métrica desde logs por negocio, usuario, plantilla de ruta ni ningún otro campo de muchos valores. Las métricas desde logs cuentan dentro del tope de 300 series, que es de la org entera, con los dos entornos.
3. El sistema DEBE calcular las métricas desde logs sobre todo lo que entra, esté o no indexado.

### Requisito 9: un fallo del envío no tumba nada

**Historia de usuario:** Como operador, quiero que un problema con Datadog no afecte a los clientes, para que la observabilidad no se convierta en una causa de caída.

#### Criterios de aceptación

1. IF Datadog no acepta logs o métricas (caído, clave inválida, cuota alcanzada) THEN el sistema DEBE seguir atendiendo peticiones, turnos y envíos sin errores atribuibles, y DEBE seguir escribiendo en CloudWatch mientras dure el envío doble.
2. IF el enrutador de logs de una tarea se detiene THEN el contenedor de la app NO DEBE detenerse por ello, y el sistema DEBE reiniciar el enrutador en menos de un minuto y dejar constancia del reinicio.
3. El sistema DEBE acotar la memoria que el enrutador de logs usa como búfer, para que un Datadog caído no agote la memoria de la tarea.

### Requisito 10: claves y permisos

**Historia de usuario:** Como responsable de seguridad, quiero que las claves de Datadog solo las vean los procesos que las usan, para que una fuga de logs o del repo no las exponga.

#### Criterios de aceptación

1. El sistema DEBE leer la clave de API de Datadog del secreto de su entorno (`nexus/<entorno>/datadog`), y la clave de aplicación del secreto compartido (`nexus/shared/datadog-terraform`). NO DEBE escribir ninguna de las dos en el repo, en un fichero de variables, en una definición de tarea en claro ni en un log.
2. El sistema DEBE dar el permiso de leer el secreto de Datadog solo a los roles que lo necesitan para enviar.
3. El sistema DEBE traer a Terraform los tres secretos del paso 0 sin cambiar su valor.
4. El sistema NO DEBE dar a la cuenta de servicio de Terraform ni a ninguna clave más alcance del que necesita lo que esta spec crea, salvo lo que ya tiene hoy (`nexus-terraform` tiene el rol de administrador desde el paso 0).

### Requisito 11: puertas por entorno

**Historia de usuario:** Como responsable de Auphere, quiero que nada salga a Datadog desde un entorno antes de que sus logs estén limpios y sus clientes avisados, para cumplir ADR-051 y los contratos.

#### Criterios de aceptación

1. El sistema NO DEBE mandar logs de staging a Datadog hasta que la 096 tenga medidos en staging su CE-001 (cero identificadores en claro) y su CE-002 (`tenant_id` en todo log de un turno).
2. El sistema NO DEBE mandar nada de prod a Datadog hasta que se cumplan tres cosas:
   - la 096 está en prod;
   - Datadog consta en `compliance/subencargados.md`;
   - ha vencido el preaviso que fijen los contratos de los clientes.
3. Durante la verificación de la entrada OTLP, staging DEBE mandar métricas como mucho 7 días, y DEBE dejar de mandarlas en cuanto se haya leído en el uso estimado si cobra por tarea.

### Requisito 12: pruebas que lo sostienen

**Historia de usuario:** Como equipo, quiero pruebas que fallen si alguien abre el envío a lo que no toca, para que las garantías no dependan de la memoria.

#### Criterios de aceptación

1. Una prueba DEBE fallar si una tarea manda a Datadog los logs de un contenedor que no está en la lista del Requisito 1.
2. Una prueba DEBE fallar si algún instrumento de métricas lleva una etiqueta de negocio, de usuario o de cliente final (`tests/isolation/`).
3. Una prueba DEBE fallar si el rol de la integración con AWS puede leer secretos, parámetros cifrados, logs o cualquier bucket que no sea el archivo de logs (`tests/isolation/`).
4. Una prueba DEBE fallar si la clave de Datadog aparece en claro en Terraform o en una definición de tarea.
5. Una prueba DEBE fallar si la métrica del autoescalado cambia de nombre, de espacio o de dimensiones respecto a lo que leen el autoescalado y la alarma.
6. Una prueba DEBE fallar si la configuración de Postgres vuelve a escribir parámetros o valores de filas en sus logs.

### Entidades clave

- **Fuente de logs**: un contenedor de una tarea de ECS, con su nombre (`service`), su entorno y si se envía o no.
- **Índice**: dónde guarda Datadog los logs de un entorno, con su retención, su cuota diaria y sus exclusiones.
- **Archivo**: el bucket de S3 con 12 meses de todos los logs enviados.
- **Métrica propia**: un instrumento de la app o una métrica desde logs, con sus etiquetas permitidas; cuenta para el tope de 300.

## Criterios de éxito *(obligatorio)*

- **CE-001**: en las 24 h siguientes a activar el envío en staging, Datadog no pierde líneas. Se mide de tres maneras:
  - Datadog y CloudWatch tienen, para cada servicio de la lista, las mismas líneas, con una diferencia de como mucho el 1 %;
  - una referencia que no pasa por el enrutador también cuadra con el 1 %: los `cron.run_complete` que tocan según el calendario de cada cron, y el volumen de CloudWatch de la semana anterior, a igual tráfico.

  Staging manda datos antes del 2027-02-11.
- **CE-002**: en una semana de staging, el 100 % de las líneas de las imágenes `api` y `worker` que llegan a Datadog se leen como JSON con `service`, `env`, `version` y `status`.
- **CE-003**: en una semana de staging con tráfico de prueba por los tres canales, cero números de cliente legibles, cero URL firmadas y cero parámetros de consultas de Postgres en Datadog.
- **CE-004**: en el entorno que manda métricas, las series propias no pasan de 300, y ninguna lleva negocio, usuario ni tarea.
- **CE-005**: con ADOT retirado, una prueba de carga en staging escala `runner` y `egress` en el mismo tiempo que antes, con un margen de un minuto, y `runner-queue-stalled` no se queda sin datos ni un periodo. *Enmienda del 2026-12-10:* no hay medida «de antes» que no toque prod, porque con ADOT una carga en staging movía también el autoescalado de prod. Vale: con la cola por encima del objetivo, `runner` escala en menos de 5 minutos; y la serie de `egress` existe, por entorno, sin quedarse sin datos.
- **CE-006**: con la clave de Datadog inválida durante 30 minutos en staging, cero errores de petición o de turno atribuibles y cero tareas reiniciadas.
- **CE-007**: el uso estimado de la primera semana de prod proyecta como mucho 92 US$ al mes a precio sin contrato. Durante el envío doble, AWS sube como mucho 3 US$ al mes.

## Fuera de alcance

- **Retirar los grupos de logs de CloudWatch y sus filtros de métricas**: pasa a A3, con las alarmas que los leen. A2 deja el envío doble en marcha.
- **Monitores, SLOs, tableros, la app de Datadog, activar Error Tracking y retirar las alarmas, SNS, Grafana, Langfuse y `nexus-margin`**: spec A3. A2 deja los campos de error leídos para que Error Tracking funcione al activarlo.
- **El admin** (cuenta de servicio, alertas, consumo): spec B. **RUM, Product Analytics, sintéticos y la app móvil**: spec C.
- **El Agent de Datadog, APM y las trazas**: descartados en ADR-051 (decisión 1).
- **Los logs de `litellm`, `renderer` y `grafana`**: ver «Lo que cambia respecto a la propuesta», punto 4.
- **Las apps Next.js** (consola y panel): no corren en ECS; sus logs se deciden en la spec C.
- **El cron que trae lo que facturan OpenAI y Anthropic**: ADR-051, decisión 4. Va con la spec B.
- **Dar a Claude acceso de solo lectura por MCP**: Luis decidió no tocar los conectores por ahora.

## Supuestos

- **Hay que comprobar en el plan, no dar por hecho:**
  - que Datadog admite la integración con AWS en eu-south-2;
  - que Firehose puede entregar en el destino HTTP de Datadog EU1 desde esa región;
  - que la entrada OTLP sin Agent de EU1 acepta métricas delta e histogramas exponenciales sin cobrar por tarea;
  - que la integración puede filtrar por la etiqueta `Environment` en los cuatro espacios (el punto 5 depende de ello);
  - que Fargate admite reiniciar solo el enrutador de logs sin parar la tarea (criterio 9.2).

  Si una falla, el plan propone la alternativa antes de seguir.
- Hay una sola org de Datadog para los dos entornos, y la etiqueta `env` los separa. Pipelines, índices y escáner son de la org: aplicarlos en staging no cambia nada de prod mientras prod no mande.
- Terraform lee las claves de los secretos por sí mismo, así que nadie maneja su valor. Quien ejecuta `apply` no lo ve.
- La imagen del enrutador (`aws-for-fluent-bit`) y los SDK de OpenTelemetry son Apache-2.0. El proveedor de Terraform de Datadog es MPL-2.0 y es una herramienta, no se distribuye. El plan cita el párrafo de cada licencia (constitución §VIII).
- **Prod sigue el patrón de la 096:** el `apply` de prod se hace justo antes de `main`, como excepción acotada a «solo staging hasta fusionar develop». Luis lo delegó para la 096; aquí se repite salvo que diga otra cosa.
- **Avisar a los clientes del subencargado nuevo es cosa de Luis, y es la puerta de prod** (criterio 11.2). Si también lo es de staging, lo decide él («Lo que cambia respecto a la propuesta», punto 6).
- **El volumen es el de la propuesta:** unos 1 GB de logs al mes en prod tras la 096, y unas 8.000 sesiones de RUM, que aquí no cuentan.
- **La estimación de la propuesta (4–5 días) es optimista.** Con la lista de fuentes, la verificación del autoescalado y el envío doble, el plan da una cifra propia.
