# Especificación: La plantilla de aviso, desde la página del canal

**Rama**: `095-plantilla-de-aviso` · **Creada**: 2026-12-06 · **Estado**: Borrador. Las dos decisiones de Luis están citadas en la Entrada. El resto se tomó con criterio y queda para que lo revise, en «Decisiones tomadas sin Luis».

**Entrada**: Luis, 2026-12-06, con una captura de Autprod (Jemma's Hair Salón): «Tengo una plantilla aprobada pero me indica esto». Después: «Al momento de agregar el destinatario, podría salir un modal o alerta […] y le diga al partner que debe tener una plantilla con el nombre … y le dé la opción de que la cree de una vez. Así el partner de una vez asocia que esa plantilla es para eso». Y sobre el número de avisos de Auphere: «No, dejemos solo que salga del número del cliente».

## Encabezado Auphere *(obligatorio)*

| Campo | Valor |
|---|---|
| **Superficie de confianza** | `0`: la API de la consola, el worker y la página del canal que ya existen. No se abre ninguna superficie. |
| **Garantías de aislamiento tocadas** | **1 (RLS), rozada desde fuera:** el estado de las plantillas vive en una tabla **sin RLS, a propósito** (migración 0019): la aprobación es de la cuenta de Meta, no del cliente. Por eso decidir si un canal puede avisar tiene que filtrar por la cuenta de WhatsApp Business de **ese** canal, leída con el alcance del cliente. Crear la plantilla escribe solo en esa cuenta, con las credenciales del cliente. Se prueba que una `alert_escalation_v1` aprobada en la cuenta de B no hace que avise A, y que crear desde el cliente A no llega a la cuenta de B. Si se añade una ruta de consola, la cubre `tests/isolation/test_console_scope.py`, como a todas. |
| **Nota de KB que la justifica** | `[[research/2026-12-06-plantilla-de-aviso]]` en `/Users/lmatos/Work/Auphere/nexus/` |
| **Qué se mide** | **Nada nuevo.** El aviso sale por plantilla desde la cuenta del cliente, y Meta se lo cobra a esa cuenta como cualquier plantilla suya. Auphere no envía ni paga avisos de escalado. |

## Por qué

- El aviso de escalado por WhatsApp solo sale si la cuenta de WhatsApp Business del canal tiene aprobada una plantilla con un **nombre exacto**, `alert_escalation_v1`, y dos variables: el cliente y el motivo. Si no la tiene, la 047 (requisito 33.3) manda sacarlo del número de avisos de Auphere, que en producción no existe a propósito.
- **La consola nunca dice ese nombre.** Dice «este número no tiene aprobada la plantilla de aviso», y el partner hace lo razonable: crea una con su propio nombre.
  - Autprod creó `atencion_humana_cliente` el 18-nov, y Meta la clasificó como marketing. La borró y la rehízo como `atencion_humana_cliente_v2`, aprobada el 21-nov. El sistema no la mira.
  - Quédate (amacrux) creó `aviso_de_escalacion`, aprobada el 28-nov. Le pasa lo mismo.
  - En Jemma no salieron avisos por WhatsApp en 6 días distintos entre el 20-nov y el 2-dic; en Quédate, en dos. Ese registro se limita a uno al día por cliente, así que pueden ser más.
- **No consta ningún aviso por WhatsApp enviado desde el número de un cliente con el código de hoy.** En los registros de producción desde septiembre no hay ningún envío correcto por esta ruta, ni a destinatarios del canal ni al dueño. Los cuatro de octubre son de antes de este código.
- **Decisión de Luis (2026-12-06):** los avisos de escalado por WhatsApp salen solo del número del cliente. Auphere no tendrá número de avisos para esto.

## Escenarios de usuario y pruebas *(obligatorio)*

### Historia 1 — Crear la plantilla de aviso al añadir a alguien por WhatsApp (Prioridad: P1)

Un partner configura el escalado de un canal de WhatsApp y añade a una persona por WhatsApp. Si el número del canal no tiene la plantilla de aviso, la sección de escalado lo dice, nombra la plantilla y ofrece crearla. Al pulsar, aparece el texto que se enviará a Meta, ya listo. El partner lo revisa, lo cambia si quiere y lo envía. La alerta pasa a «En revisión de Meta». Cuando Meta la aprueba, la página dice que los avisos por WhatsApp saldrán de este número.

**Por qué esta prioridad**: es lo que hoy deja sin avisos a Jemma y a Quédate, y el partner no puede arreglarlo solo porque no sabe qué tiene que crear.

**Prueba independiente**: en staging, con un canal sin la plantilla, añadir un destinatario por WhatsApp, crear la plantilla desde la alerta, esperar la aprobación de Meta y forzar un escalado. El destinatario recibe el aviso desde el número del canal.

**Escenarios de aceptación**:

1. **Dado** un canal de WhatsApp cuya cuenta no tiene `alert_escalation_v1`, **cuando** el partner elige WhatsApp como vía de un destinatario, **entonces** aparece en la sección de escalado una alerta que nombra la plantilla y ofrece «Crear la plantilla de aviso», y el destinatario se guarda igual.
2. **Dado** esa alerta, **cuando** el partner pulsa el botón, **entonces** ve el texto propuesto con `{{1}}` (el cliente) y `{{2}}` (el motivo), el nombre fijo, la categoría Utilidad y el idioma español. Al enviarlo, la alerta dice «En revisión de Meta».
3. **Dado** que Meta la aprueba, **cuando** el partner está en la página o vuelve a ella, **entonces** la alerta ya no está y el escalado dice que los avisos por WhatsApp saldrán de este número.
4. **Dado** que Meta la rechaza, **entonces** la alerta dice que fue rechazada, con el motivo que dio Meta, y ofrece corregirla.
5. **Dado** un canal que ya tiene la plantilla aprobada, **cuando** el partner añade a alguien por WhatsApp, **entonces** no aparece ninguna alerta.

---

### Historia 2 — Los avisos salen del número del cliente o no salen (Prioridad: P1)

Cuando el agente escala, el aviso por WhatsApp sale del número del canal, y si no puede, no sale de ningún otro. El correo y la Bandeja avisan igual. La consola no vuelve a mencionar un número de avisos de Auphere.

**Por qué esta prioridad**: es la decisión de Luis, y sin ella la historia 1 promete algo que el envío no cumple.

**Prueba independiente**: con un número de avisos de Auphere registrado en el panel de staging, escalar en un canal sin plantilla. No sale ningún mensaje desde ese número, y el aviso queda anotado como no enviado.

**Escenarios de aceptación**:

1. **Dado** un canal sin la plantilla aprobada, **cuando** el agente escala, **entonces** no sale ningún aviso por WhatsApp, queda anotado como no enviado y con su motivo, y los destinatarios por correo y por la Bandeja reciben el suyo.
2. **Dado** que existe un número de avisos de Auphere en el panel, **cuando** el agente escala en un canal sin plantilla, **entonces** el aviso no sale desde ese número.
3. **Dado** un canal con la plantilla aprobada, **cuando** el agente escala, **entonces** el aviso sale desde el número del canal, en el idioma en que está aprobada.

---

### Historia 3 — La plantilla se reconoce en la lista (Prioridad: P2)

En la lista de plantillas del canal, `alert_escalation_v1` aparece como «Aviso de escalado», con una frase que dice para qué sirve. Si el partner va a borrarla, la consola le avisa de que los avisos por WhatsApp dejarán de salir.

**Por qué esta prioridad**: sin ella, alguien que limpia plantillas puede borrar la del aviso sin saberlo y volver al problema de hoy.

**Prueba independiente**: con la plantilla creada, abrir la lista y ver la marca. Pulsar borrar y ver el aviso antes de confirmar.

**Escenarios de aceptación**:

1. **Dado** que la cuenta tiene `alert_escalation_v1`, **cuando** el partner abre la lista de plantillas, **entonces** la ve marcada como «Aviso de escalado».
2. **Dado** esa plantilla, **cuando** el partner pulsa borrar, **entonces** la confirmación dice que los avisos de escalado por WhatsApp dejarán de salir de este número.

---

### Historia 4 — Instagram y Messenger no prometen WhatsApp (Prioridad: P2)

Un canal de Instagram o Messenger no tiene número ni plantillas, así que nunca podrá avisar por WhatsApp. La página no ofrece esa vía, y si un destinatario ya la tiene, lo dice y deja cambiarla.

**Por qué esta prioridad**: con la decisión de Luis, esa vía en estos canales no funciona nunca. Ofrecerla sería una pantalla que miente (constitución §V).

**Prueba independiente**: abrir el escalado de un canal de Instagram y ver que no se ofrece WhatsApp. Con un destinatario por WhatsApp que ya existía, ver la explicación junto a él y cambiarlo a correo.

**Escenarios de aceptación**:

1. **Dado** un canal de Instagram o Messenger, **cuando** el partner añade un destinatario, **entonces** solo puede elegir correo o Bandeja.
2. **Dado** un destinatario por WhatsApp de antes, **cuando** el partner abre la página, **entonces** ve que no recibirá avisos por WhatsApp porque el canal no tiene número, y puede cambiar su vía.

---

### Casos límite

- **La plantilla existe, pero con otra forma.** Si alguien la creó a mano en Meta con otras variables (también con nombre, como `{{cliente}}`, en vez de `{{1}}` y `{{2}}`), una cabecera con variable o con imagen, o botones con variable, la alerta dice que existe pero no sirve para el aviso y ofrece corregirla. La página no dice que los avisos saldrán.
- **La plantilla ya está en revisión:** no se crea otra. La alerta dice «En revisión de Meta».
- **Pausada o desactivada por Meta:** la alerta lo dice y la cuenta como no aprobada.
- **Aprobada solo en otro idioma:** sirve, como hoy. El aviso sale en el idioma aprobado, con el español primero.
- **Meta la pasa a marketing:** el aviso sigue saliendo y Meta lo cobra como marketing. La consola ya avisa de las recategorizaciones de plantillas.
- **Varios destinatarios por WhatsApp:** una sola alerta por canal, no una por persona.
- **Quien mira no puede gestionar el canal:** ve la alerta sin el botón, y la alerta dice que puede crearla quien gestiona el canal. No hay botón apagado (constitución §V).
- **El cliente tiene dos números de WhatsApp en cuentas distintas:** la plantilla se crea en la cuenta del número de esa página, que es la misma que se comprueba.
- **Canal desconectado:** no se ofrece crear la plantilla, como ya pasa con la lista de plantillas.
- **Meta rechaza la creación en el momento:** la consola dice el motivo y conserva el texto para corregirlo.
- **Resumen apagado:** el aviso rellena las variables con «un cliente» y «lo verás en la Bandeja» (requisito 3.2). El texto propuesto tiene que leerse bien también así.
- **El estado de Meta no llega a Auphere:** la alerta y la lista de plantillas no pueden contradecirse (requisito 2.4).

## Requisitos *(obligatorio)*

### Requisito 1 — Los avisos de escalado por WhatsApp salen solo del número del cliente

**Historia de usuario:** Como negocio, quiero que los avisos a mi equipo salgan de mi número o no salgan, para saber de quién vienen y que nadie más los pague por mí.

*Enmienda el requisito 33.3 de la spec 047 y el 7.1 de la 049.*

#### Criterios de aceptación

1. WHEN el agente escala una conversación AND un destinatario tiene la vía WhatsApp AND la cuenta de WhatsApp Business del canal tiene `alert_escalation_v1` aprobada THEN el sistema DEBE enviarle el aviso desde el número del canal, en el idioma en que está aprobada (el español primero si hay varios).
2. IF la cuenta del canal no tiene `alert_escalation_v1` aprobada THEN el sistema NO DEBE enviar el aviso por WhatsApp desde ningún otro número, tampoco desde un número de avisos de Auphere aunque esté registrado. Además DEBE dejarlo anotado como no enviado, con su motivo, y DEBE seguir avisando a los destinatarios por correo y por la Bandeja.
3. WHEN escala la conversación de un canal sin destinatarios propios, que avisa al dueño y a los revisores THEN el sistema DEBE aplicar las mismas reglas de 1.1 y 1.2.
4. La consola NO DEBE mencionar en ningún texto un número de avisos de Auphere.
5. La «forma del aviso» es: exactamente dos variables en el cuerpo, `{{1}}` el cliente y `{{2}}` el motivo, y nada más que rellenar al enviar (ni cabecera con variable o con imagen, ni botones con variable). Los botones fijos no estorban. La garantiza la regla de crear y editar (3.3). La página la comprueba con lo que Meta devuelve al listar las plantillas (2.3), y no se guarda en ningún otro sitio.

### Requisito 2 — La alerta en la sección de escalado

**Historia de usuario:** Como partner, quiero que la página me diga qué plantilla falta y me deje crearla en el momento en que añado a alguien por WhatsApp, para no descubrir que el aviso no sale cuando ya pasó un escalado.

#### Criterios de aceptación

1. WHEN un canal de WhatsApp tiene al menos un destinatario por WhatsApp, o el partner elige esa vía, AND la cuenta del canal no tiene `alert_escalation_v1` aprobada, o la tiene con otra forma, THEN la sección de escalado DEBE mostrar una alerta que:
   - nombre la plantilla;
   - diga que los avisos por WhatsApp no saldrán hasta que Meta la apruebe, y que el correo y la Bandeja siguen avisando;
   - ofrezca «Crear la plantilla de aviso».
2. La alerta NO DEBE impedir guardar el destinatario, NO DEBE ser un modal y NO DEBE poder descartarse mientras la plantilla no esté aprobada con la forma del aviso.
3. La alerta DEBE decir el estado de la plantilla:
   - no existe;
   - en revisión de Meta;
   - rechazada, con el motivo que dio Meta y la opción de corregirla;
   - pausada o desactivada;
   - existe con otra forma, con la opción de corregirla.

   WHEN Meta la aprueba con la forma del aviso THEN la alerta DEBE desaparecer y el escalado DEBE decir que los avisos por WhatsApp saldrán de este número.
4. La alerta y la lista de plantillas de la misma página DEBEN dar el mismo estado de `alert_escalation_v1`.
5. La comprobación de la página que avisa de que el aviso por WhatsApp no puede salir DEBE nombrar la plantilla y ofrecer la misma acción que la alerta.
6. WHERE la persona no puede gestionar el canal, la alerta DEBE mostrarse sin la acción y decir que puede crearla quien gestiona el canal.
7. El sistema DEBE mostrar una sola alerta por canal, aunque haya varios destinatarios por WhatsApp.

### Requisito 3 — Crear la plantilla en un paso

**Historia de usuario:** Como partner, quiero crear la plantilla de aviso sin saber cómo se escribe una plantilla de Meta, para que el aviso funcione desde el primer escalado.

#### Criterios de aceptación

1. WHEN el partner pulsa «Crear la plantilla de aviso» THEN la consola DEBE mostrar, con el editor de plantillas que ya usa la página (spec 075):
   - el texto que se enviará a Meta, listo para enviar;
   - el nombre `alert_escalation_v1`, que no se puede cambiar;
   - la categoría Utilidad y el idioma español;
   - las dos variables, `{{1}}` (el cliente) y `{{2}}` (el motivo), con un ejemplo para cada una y dicho qué es cada una.

   Enviarla DEBE ser una sola acción más.
2. El texto propuesto NO DEBE empezar ni terminar con una variable, y DEBE leerse bien con el resumen encendido y apagado. Propuesta: «Una conversación pasó a una persona del equipo. Cliente: {{1}}. Motivo: {{2}}. Gracias por atenderla pronto.» WHEN el resumen está apagado THEN las variables DEBEN valer «un cliente» y «lo verás en la Bandeja». Hoy la segunda es «Abre la Bandeja para verla», que no se lee como un motivo. Ninguna de las dos dice quién escribió ni qué pidió (047, 33.2).
3. El partner PUEDE cambiar el texto. El sistema NO DEBE aceptar una `alert_escalation_v1` que no tenga la forma del aviso (1.5), y DEBE rechazarla diciendo por qué. Vale también cuando llega a la API sin pasar por el editor, y en el panel de operador.
4. WHEN el partner la envía THEN el sistema DEBE crearla en la cuenta de WhatsApp Business del número de esa página y dejar en la auditoría quién lo hizo. La alerta DEBE pasar a «En revisión de Meta».
5. IF `alert_escalation_v1` ya existe en esa cuenta, en cualquier estado, THEN la acción NO DEBE crear otra. DEBE mostrar su estado y, si está rechazada o tiene otra forma, abrir el editor para corregirla (spec 075).
6. IF Meta rechaza la creación en el momento THEN la consola DEBE decir el motivo y conservar el texto para corregirlo.

### Requisito 4 — La plantilla se reconoce en la lista

**Historia de usuario:** Como partner, quiero saber en la lista qué plantilla usa el aviso, para no borrarla sin querer.

#### Criterios de aceptación

1. La lista de plantillas del canal DEBE marcar `alert_escalation_v1` como «Aviso de escalado», con una frase que diga para qué la usa el sistema.
2. WHEN el partner va a borrar `alert_escalation_v1` THEN la confirmación DEBE decir que los avisos de escalado por WhatsApp dejarán de salir de este número.
3. WHEN el partner edita `alert_escalation_v1` (spec 075) THEN el sistema DEBE mantener la regla de 3.3.

### Requisito 5 — Instagram y Messenger no ofrecen la vía WhatsApp

**Historia de usuario:** Como partner con un canal de Instagram o Messenger, quiero que la página solo me ofrezca vías de aviso que funcionan, para no confiar en un aviso que nunca llegará.

#### Criterios de aceptación

1. WHERE el canal es de Instagram o Messenger, la consola NO DEBE ofrecer la vía WhatsApp al añadir un destinatario ni al cambiar la vía de uno.
2. IF un canal de Instagram o Messenger ya tiene destinatarios por WhatsApp THEN la página DEBE decir junto a cada uno que no recibirá avisos por WhatsApp porque el canal no tiene número, y DEBE dejar cambiar su vía a correo o a Bandeja.
3. WHEN escala una conversación de un canal de Instagram o Messenger THEN el sistema NO DEBE intentar avisar por WhatsApp, y DEBE avisar a los demás destinatarios por su vía.
4. La página de esos canales DEBE decir que los avisos llegan por correo y por la Bandeja, sin mencionar WhatsApp como vía posible.

### Entidades clave

- **Plantilla de aviso**: la `alert_escalation_v1` de la cuenta de WhatsApp Business del cliente. Vive en Meta. Auphere solo guarda su estado, como hoy con todas las plantillas: cuenta, nombre, idioma, estado y motivo. Su forma (variables, cabecera, botones) no se guarda: la da Meta al listar las plantillas. Pertenece al cliente dueño del canal cuya cuenta la tiene. Ese estado guardado no tiene RLS, a propósito (migración 0019), y se lee siempre por la cuenta del canal, cargada con el alcance del cliente.
- **Destinatario de escalado**: ya existe (047, requisito 33.1). No cambia, salvo que en Instagram y Messenger la vía WhatsApp deja de ofrecerse.
- **Aviso no enviado**: el registro de aviso que ya existe, con su motivo. No cambia de forma; deja de existir el camino al número de Auphere.

## Criterios de éxito *(obligatorio)*

- **CE-001**: en staging, una persona que no conoce el sistema crea la plantilla de aviso desde la página del canal, sin salir de ella y sin ayuda, en menos de 2 minutos.
- **CE-002**: en staging, después de que Meta apruebe la plantilla, un escalado de prueba llega por WhatsApp al destinatario desde el número del canal (1 de 1).
- **CE-003**: con un número de avisos de Auphere registrado en staging, un escalado en un canal sin plantilla envía 0 mensajes desde ese número.
- **CE-004**: 0 textos de la consola mencionan un número de avisos de Auphere.
- **CE-005**: en las dos semanas siguientes a llegar a producción, ningún canal con la plantilla aprobada tiene un aviso de escalado no enviado por falta de plantilla.

## Fuera de alcance

- **Número de avisos de Auphere para los escalados:** decisión de Luis, no.
- **Los demás avisos al dueño** (`alert_needs_reauth_v1`, `alert_cost_threshold_v1`, `alert_isolation_v1`, `alert_whatsapp_burst_v1`): siguen como hoy. No es lo que se reportó, y con el número de Auphere vacío tampoco salen de él.
- **Elegir una plantilla propia del partner como aviso:** el aviso siempre manda dos variables, y una plantilla con otra forma la rechaza Meta al enviar.
- **Pedir la plantilla a Meta sin preguntar** (como las `reserva_*`, spec 043): Luis prefiere que el partner la cree a la vista, para que la asocie con el aviso.
- **Avisar por WhatsApp de un escalado de Instagram o Messenger desde el número de WhatsApp del mismo cliente:** es un seguimiento posible; lo decide Luis.
- **Avisos en inglés:** las variables del aviso se escriben en español.
- **Cambiar el nombre `alert_escalation_v1`:** lo usan el código, la documentación y el runbook. La marca «Aviso de escalado» de la lista ya hace la asociación.
- **Avisar a los partners que ya tienen el problema:** se les dice por fuera (Autprod y amacrux). La alerta les aparecerá sola al abrir el canal.

## Decisiones tomadas sin Luis, para su revisión

- **Alerta dentro de la sección, no modal.** La página guarda sola, y añadir a alguien por WhatsApp no es un error, porque el correo y la Bandeja siguen avisando. Un modal se cierra y se olvida. La alerta se queda hasta que la plantilla está aprobada y enseña su estado. El texto a enviar sí aparece en el editor.
- **Dos pasos, no uno:** «Crear la plantilla de aviso» enseña el texto y «Enviar a Meta» lo envía. Crear una plantilla en la cuenta del cliente es una acción consecuente, y el partner ve lo que se envía (constitución §IV).
- **Instagram y Messenger pierden la vía WhatsApp** en vez de avisar desde el número de WhatsApp del cliente (queda fuera de alcance).
- **El texto propuesto, y el segundo valor con el resumen apagado** («lo verás en la Bandeja»; requisito 3.2).
- **Solo en español.**

## Supuestos

- Los cambios de estado de las plantillas llegan a Auphere por el webhook de Meta. Comprobado con la cuenta de Jemma el 2026-12-06.
- La página del canal ya tiene el editor de plantillas de la spec 075 para quien puede gestionar el canal.
- Meta aprueba una plantilla de utilidad en minutos u horas.
- `docs/canales.md` §2 y el runbook de onboarding se actualizan en el mismo commit que la implementación.
- Depende de: la spec 047 (requisito 33), la 049 (requisito 7.1) y la 075 (el editor).
