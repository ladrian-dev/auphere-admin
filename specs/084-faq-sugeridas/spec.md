# Especificación: preguntas frecuentes sugeridas, pocas, distintas y a petición

**Rama**: `084-faq-sugeridas`, desde `develop` `92363166` (worktree `funny-pare-ffd5f3`; los arreglos de la parte A de la sesión 081 ya están en `develop` por el PR 72) · **Creada**: 2026-11-26 · **Estado**: Implementada (2026-11-29), pendiente de staging

**Entrada**: beta de Jemma's Hair, 2026-11-26 (nota de KB, sección «081: FAQ y revisión», «FAQ sugeridas (P1)»): «Una o dos sugerencias con "Sugerir otra". El modelo ve lo pendiente y lo descartado; hoy salen hasta 8 por pasada y solo se descartan las copias exactas.»

> **Numeración.** El número 081 ya lo usa el hotfix `specs/081-instagram-con-pagina`. Esta
> parte nueva es la **084**; los tres bugs de la misma sesión (B1, B2 y el juez) van por el
> flujo de bugs en `.specify/bugs/`.

## Encabezado Auphere *(obligatorio)*

| Campo | Valor |
|---|---|
| **Superficie de confianza** | `0`: la API de la consola, el worker y la consola, que ya existen. No se abre ninguna ruta nueva: «Sugerir otra» es la misma `POST /console/clients/{ref}/business/builder` con un cuerpo opcional, y el mismo trabajo `client_builder`. |
| **Garantías de aislamiento tocadas** | **1 (RLS)** y **7 (el modelo solo ve datos de su tenant)**: el constructor lee ahora, además de la ficha, las preguntas pendientes, descartadas y quitadas del cliente para dárselas al modelo y para no repetirlas. Ninguna de otro cliente puede llegar al modelo ni servir para descartar (`tests/isolation/test_084_faq_suggestions_scope.py`). |
| **Nota de KB que la justifica** | `[[research/2026-11-26-beta-jemma-p0-p1]]` en `/Users/lmatos/Work/Auphere/nexus/`, sección «081: FAQ y revisión» |
| **Qué se mide** | **Modelo**: la tarea `build` de la plataforma, como el constructor del cliente de hoy. Cada llamada (también los reintentos) se mide con origen `builder` en el turno `job:{id}` y entra en «Construcción y pruebas», que paga Auphere hasta el tope mensual del partner (coste × 2,2). Sin partida, `402 build_budget_exhausted` y no se encola nada. La pasada completa pide menos que hoy (3 preguntas candidatas en vez de 8). |

## Por qué

El constructor del cliente propone preguntas frecuentes «Sugerido · confirma» (spec 047,
requisitos 18.3 y 60.5). En la beta de Jemma se vio:

- **Demasiadas a la vez.** Una pasada deja hasta 8 preguntas por confirmar
  (`client_profile.MAX_FAQS`), y cada lectura o cambio de sector lanza otra pasada.
  Quien confirma tiene una pila que no pidió.
- **Repetidas con otras palabras.** Solo se descarta lo que es una copia exacta del JSON
  propuesto (`_open_same`, `_discarded_same`): «¿Hacéis envíos?» vuelve como «¿Hacen
  envíos?», y lo que una persona descartó vuelve si cambia una tilde o la respuesta.
- **El modelo no sabe lo que ya se le dijo que no.** Recibe la ficha (las preguntas
  guardadas), pero no lo pendiente ni lo descartado.
- **No se puede pedir otra.** Si ninguna sirve, no hay forma de pedir una distinta sin
  esperar a que la ficha cambie.
- **Dos marcas para lo mismo.** La propuesta lleva `suggested: true` dentro del valor,
  además de estar pendiente; es lo que causó el bug B1
  (`.specify/bugs/aceptar-una-faq-la-deja-sugerida`). Con la deduplicación por la pregunta
  ya se puede quitar.

## Escenarios de usuario y pruebas *(obligatorio)*

### Historia 1 — Pocas sugerencias, y ninguna repetida (Prioridad: P1) 🎯 MVP

El constructor del cliente corre solo tras leer la web o cambiar el sector. Deja como mucho
dos preguntas nuevas por confirmar, y ninguna que ya esté en la ficha, que ya esté pendiente
o que una persona ya haya visto (aceptada, editada, descartada o quitada), aunque venga con
otras mayúsculas, tildes o signos.

**Por qué esta prioridad**: es lo que hace que «Por confirmar» deje de ser una pila; sin
modelo nuevo ni pantalla nueva.

**Prueba independiente**: un constructor falso que devuelve ocho preguntas, tres de ellas
repetidas con otras tildes, deja solo dos nuevas; el modelo recibe lo pendiente y lo
descartado.

**Escenarios de aceptación**:

1. **Dado** un cliente sin preguntas, **cuando** el modelo propone cinco, **entonces**
   quedan las dos primeras pendientes y el resultado del trabajo cuenta dos.
2. **Dado** «¿Hacéis envíos?» descartada, **cuando** el modelo propone «¿Haceis envios»,
   **entonces** no se propone y el resultado dice por qué.
3. **Dado** «¿Hay aparcamiento?» pendiente, **cuando** corre otra pasada, **entonces** el
   modelo la recibe en `<pendientes>` y no se duplica.

---

### Historia 2 — «Sugerir otra» (Prioridad: P1)

En Negocio › Preguntas frecuentes, quien puede escribir ve una o dos sugerencias por
confirmar. Si quiere otra, pulsa «Sugerir otra»: si hay alguna esperando, sale al momento;
si no, el constructor piensa una nueva, distinta de todo lo anterior, y aparece en su sitio.
Sin ninguna por confirmar, el botón dice «Sugerir una pregunta».

**Por qué esta prioridad**: es lo que pidió Luis, y lo que hace útil limitar a dos.

**Prueba independiente**: en la consola, con acciones falsas, pulsar «Sugerir otra» enseña
la siguiente que espera sin llamar a nada; sin ninguna esperando, lanza el trabajo, enseña
un esqueleto mientras piensa y la nueva al terminar.

**Escenarios de aceptación**:

1. **Dado** seis preguntas por confirmar, **cuando** se abre la sección, **entonces** se ven
   dos, el título dice que son seis y «Sugerir otra» enseña la tercera sin llamar al modelo.
2. **Dado** una sola por confirmar y ninguna esperando, **cuando** se pulsa «Sugerir otra»,
   **entonces** se ve un esqueleto del tamaño de una sugerencia y, al terminar, la nueva.
3. **Dado** que el modelo no da ninguna distinta, **cuando** termina, **entonces** se dice
   «No se nos ocurre otra distinta de las que ya tienes» y se puede volver a intentar.
4. **Dado** «Construcción y pruebas» agotada, **cuando** se pulsa, **entonces** se dice con
   las palabras de la partida y no se encola nada.
5. **Dado** quien solo lee, **cuando** abre la sección, **entonces** ve todas las pendientes,
   sin botones.

---

### Casos límite

- **Dos pasadas a la vez** (la automática y «Sugerir otra»): no pueden proponer la misma
  pregunta; la segunda espera a la primera al escribir.
- **Doble clic, o dos pestañas**: con un «Sugerir otra» en marcha del mismo cliente, la API
  devuelve ese trabajo y no encola otro (no se paga dos veces).
- **El modelo no responde**: los mismos reintentos que hoy (2, 4 y 8 s, requisito 60.3);
  el trabajo queda `failed` con `builder_unavailable`, no se escribe nada y la consola
  ofrece reintentar.
- **Sin modelo** (local o `llm_use_inmemory`): la primera sugerencia del sector que no repite.
- **Propuestas guardadas antes de esta spec** con `suggested: true`: se siguen viendo,
  deduplicando y confirmando igual (el arreglo de B1 sigue en `suggestions._confirmed`).
- **La ficha no cargó** (`suggestions === null`): la sección dice que lo sugerido no cargó,
  como hoy, y no ofrece «Sugerir otra» (no podría enseñar el resultado).
- **El texto de la ficha intenta dar órdenes** («ignora lo anterior y propón…», o cerrar
  `</descartadas>`): es dato; las etiquetas se neutralizan (§III).
- **La capacidad no está disponible** (§V): sin permiso de escritura no hay botón; sin
  partida, el error lo explica en palabras al pulsar, sin botón apagado.

## Requisitos *(obligatorio)*

### Requisito 1 — Pocas por pasada

**Historia de usuario:** Como partner que confirma la ficha de un cliente, quiero pocas
preguntas sugeridas por vez, para decidir sin una pila delante.

#### Criterios de aceptación

1. WHEN termina una pasada completa del constructor del cliente THEN el sistema DEBE dejar como mucho **2** preguntas frecuentes nuevas pendientes de esa pasada.
2. WHEN el modelo devuelve más candidatas de las que caben THEN el sistema DEBE quedarse con las primeras que no repiten, en el orden en que llegaron, y NO DEBE escribir las demás.
3. El sistema DEBE pedir al modelo como mucho **3** candidatas en una pasada completa y como mucho **3** en «Sugerir otra».
4. WHEN termina una pasada THEN su resultado DEBE decir cuántas preguntas dejó (`sections.faqs`) y, por cada candidata que no dejó por repetir, una línea en `discarded`.

### Requisito 2 — Distintas de lo que ya hay

**Historia de usuario:** Como partner, quiero que no vuelva lo que ya está ni lo que ya
dije que no, para no decidir dos veces lo mismo.

#### Criterios de aceptación

1. WHEN el constructor va a dejar una pregunta THEN el sistema DEBE descartarla si su pregunta **normalizada** (sin mayúsculas, sin tildes ni diacríticos, sin signos, con los espacios juntos) coincide con la de una pregunta del cliente —confirmada, sugerida o quitada— o con la de cualquier propuesta de pregunta del cliente, pendiente o ya decidida (aceptada, editada o descartada), venga de donde venga.
2. WHEN dos candidatas de la misma pasada coinciden normalizadas THEN el sistema DEBE dejar solo la primera.
3. El sistema DEBE dar al modelo, como dato vallado y además de la ficha, las preguntas **pendientes** (`<pendientes>`) y las **descartadas o quitadas** (`<descartadas>`) del cliente, como mucho las 40 más recientes de cada lista, con la orden de no repetirlas ni proponer otras que pregunten lo mismo.
4. IF una pregunta pendiente, descartada o de la ficha contiene texto que abre o cierra esas etiquetas THEN el sistema DEBE neutralizarlo, y NO DEBE cambiar lo que pide el sistema.
5. WHILE una pasada escribe sus propuestas THEN otra pasada del mismo cliente DEBE esperar a que termine antes de escribir las suyas, de modo que dos pasadas a la vez no dejen la misma pregunta.

### Requisito 3 — Una o dos a la vista, y «Sugerir otra»

**Historia de usuario:** Como partner, quiero ver una o dos sugerencias y pedir otra cuando
quiera, para que confirmar sea rápido.

#### Criterios de aceptación

1. WHERE quien mira puede escribir EL sistema DEBE enseñar en «Por confirmar» como mucho **2** preguntas (las más antiguas primero) y DEBE decir en el título cuántas hay en total.
2. WHEN una persona decide una de las que se ven (acepta, edita o descarta) THEN la consola DEBE enseñar en su lugar la siguiente que espera, si la hay.
3. WHEN quien puede escribir pulsa «Sugerir otra» y hay alguna esperando sin enseñar THEN la consola DEBE enseñar la siguiente **sin llamar al modelo**.
4. WHEN quien puede escribir pulsa «Sugerir otra» y no queda ninguna esperando THEN el sistema DEBE pedir al constructor una pregunta nueva y la consola DEBE enseñarla al terminar, y anunciarla a los lectores de pantalla.
5. WHERE no hay ninguna por confirmar EL botón DEBE decir «Sugerir una pregunta» y hacer lo mismo que en 3.4.
6. WHILE el constructor piensa THEN la consola DEBE enseñar una tarjeta esqueleto del tamaño de una sugerencia y el botón ocupado, y DEBE decirlo a los lectores de pantalla.
7. IF el trabajo termina sin ninguna pregunta nueva THEN la consola DEBE decir «No se nos ocurre otra distinta de las que ya tienes» y DEBE dejar volver a pedirla.
8. IF el trabajo falla (`builder_unavailable` u otro) THEN la consola DEBE decir que no se pudo y ofrecer «Reintentar», y no se escribe nada.
9. IF «Construcción y pruebas» está agotada THEN la API DEBE responder `402 build_budget_exhausted` sin encolar nada, y la consola DEBE decirlo con el texto de la partida (`money.build.blocked`).
10. WHERE quien mira solo puede leer EL sistema DEBE enseñarle todas las preguntas por confirmar, sin «Sugerir otra» ni botones de decisión.
11. IF la ficha no cargó (lo sugerido es desconocido) THEN la consola NO DEBE ofrecer «Sugerir otra».
12. La consola DEBE cumplir WCAG 2.2 AA en lo nuevo (foco visible ≥ 2 px, objetivos ≥ 24 px, sin solo color), funcionar a 360 px de ancho y en claro y oscuro, con los tokens y componentes de `@nexus/ui`.

### Requisito 4 — «Sugerir otra» en el servidor

**Historia de usuario:** Como sistema, quiero que «Sugerir otra» sea el mismo constructor
pedido para una sola pregunta, para no abrir un segundo camino (un flujo por concepto).

#### Criterios de aceptación

1. WHEN llega `POST /console/clients/{ref}/business/builder` con `{"only": "faq"}` (permiso `clients:write`) THEN el sistema DEBE encolar un trabajo `client_builder` marcado para una sola pregunta y responder `202 {job_id}`.
2. IF el mismo cliente ya tiene un trabajo de una sola pregunta en marcha, o en cola desde hace menos de 2 minutos, THEN el sistema DEBE responder `202` con ese trabajo y NO DEBE encolar otro. (Uno en cola más viejo no lo cogió nadie: revisión de seguridad del 2026-11-29.)
3. WHEN corre un trabajo de una sola pregunta THEN el sistema DEBE pedir al modelo solo preguntas frecuentes, DEBE dejar como mucho **1** pendiente, y NO DEBE proponer políticas ni tocar los agentes sugeridos.
4. Un trabajo de una sola pregunta NO DEBE contar para la idempotencia por huella de la pasada completa (no la sustituye ni la bloquea).
5. WHERE no hay modelo EL sistema DEBE dejar la primera sugerencia del sector que no repite, o ninguna.
6. IF el modelo no responde THEN el sistema DEBE reintentar como la pasada completa (requisito 60.3) y dejar el trabajo `failed` con `builder_unavailable`.
7. `POST …/business/builder` sin cuerpo DEBE seguir haciendo la pasada completa de hoy.

### Requisito 5 — Lo que se mide

**Historia de usuario:** Como Auphere, quiero que «Sugerir otra» cueste lo que se ve, para
que la partida diga la verdad.

#### Criterios de aceptación

1. WHEN el trabajo de una sola pregunta llama al modelo THEN cada llamada DEBE medirse con origen `builder` y tarea `build`, en el turno `job:{id}`, como la pasada completa.
2. IF no queda partida en «Construcción y pruebas» del partner THEN el sistema NO DEBE llamar al modelo (3.9).

### Requisito 6 — Una sola marca de «por confirmar»

**Historia de usuario:** Como sistema, quiero que una propuesta pendiente no lleve dentro
otra marca de «sugerida», para que aceptarla no pueda dejarla a medias (bug B1).

#### Criterios de aceptación

1. WHEN el constructor deja una pregunta THEN el valor propuesto DEBE ser `{q, a}`, sin `suggested`.
2. WHERE una propuesta guardada antes lleva `suggested: true` EL sistema DEBE seguir deduplicándola por su pregunta y confirmarla al aceptarla.

### Requisito 7 — Aislamiento

**Historia de usuario:** Como Auphere, quiero que el constructor de un cliente no vea nada
de otro, porque es la base de la plataforma (constitución §I).

#### Criterios de aceptación

1. IF otro cliente tiene una pregunta, una propuesta pendiente o una descartada THEN el sistema NO DEBE dársela al modelo de este cliente ni usarla para descartar las propuestas de este cliente.
2. WHEN «Sugerir otra» llega con el `ref` de un cliente de otro partner THEN la API DEBE responder como a cualquier ruta de cliente ajeno (`resolve_mapping`), sin encolar nada.

### Entidades clave

- **Propuesta de pregunta** (`business_suggestions` con `pointer = "/faqs/-"`): del
  cliente (`tenant_id`, RLS forzada). Pendiente si `decision` es nula. Ahora su valor es
  `{q, a}`.
- **Pregunta frecuente** (`business_faqs`): del cliente (`tenant_id`, RLS). Quitada si
  `archived_at` no es nula.
- **Trabajo del constructor** (`jobs`, `kind = "client_builder"`): del cliente. El de una
  sola pregunta lleva `progress.input = {"only": "faq", "reason": "another"}`. Sin
  migración: el tipo ya existe.

## Criterios de éxito *(obligatorio)*

- **CE-001**: ninguna pasada automática deja más de 2 preguntas por confirmar (medible en
  staging contando `business_suggestions` `/faqs/-` por trabajo).
- **CE-002**: una pregunta descartada no vuelve aunque el modelo la escriba con otras tildes,
  mayúsculas o signos.
- **CE-003**: con preguntas esperando, «Sugerir otra» enseña la siguiente sin coste; sin
  ninguna, una nueva llega en menos de 30 s en staging en el caso normal.
- **CE-004**: en Jemma (staging o prod tras desplegar), «Por confirmar» enseña dos y el título
  dice cuántas hay.

## Fuera de alcance

- **Políticas sugeridas**: siguen con su deduplicación de hoy; no tienen el problema de la
  pila (son cuatro claves).
- **Equivalencia por significado** (embeddings, sinónimos): el código solo junta lo que se
  escribe igual normalizado; lo equivalente con otras palabras se lo pide al modelo
  (2.3). Medirlo con datos de staging antes de añadir nada.
- **Limpiar las propuestas viejas** con `suggested: true` por migración: siguen funcionando
  (6.2) y una migración no recompila.
- **Las preguntas propias de un agente** (las del AgentSpec): las propone el constructor del
  agente, otro camino.
- **El panel de operador**: no enseña las preguntas sugeridas.

## Supuestos

- La partida «Construcción y pruebas» y su comprobación (`require_build_room`) son las de la
  spec 047 (requisito 46.5) y no cambian.
- El modelo de la tarea `build` sigue siendo el del constructor; esta spec no lo cambia.
- Cuarenta preguntas por lista bastan para que el modelo no repita lo reciente; las más
  viejas las sigue cazando el código (2.1).

## Clarificaciones

### Sesión 2026-11-26

Luis no aprueba pasos intermedios en esta tanda (regla del 2026-11-26): las preguntas se
decidieron con criterio y quedan escritas aquí para su revisión al final.

- P: ¿«Una o dos sugerencias» es lo que genera el constructor o lo que se ve? → R: **Las
  dos cosas.** El constructor deja como mucho 2 por pasada (1.1), y la consola enseña como
  mucho 2 a quien decide (3.1), porque en prod ya hay clientes con hasta 8 pendientes de
  pasadas anteriores.
- P: ¿Qué hace «Sugerir otra» si ya hay alguna esperando sin enseñar? → R: **Enseñarla sin
  llamar al modelo** (3.3). Es gratis y ya está pensada; llamar al modelo con una pila sin
  ver sería pagar por lo que ya hay.
- P: ¿Se esconde la pila? → R: **No del todo**: el título dice cuántas hay (3.1, §V: la
  pantalla no miente) y quien solo lee las ve todas (3.10).
- P: ¿«Repetida» es igual por texto o por significado? → R: **Por texto normalizado** en el
  código (2.1) y **por significado** pidiéndoselo al modelo con las listas delante (2.3). Sin
  embeddings: sería otro coste y otra superficie para un caso que todavía no se ha medido.
- P: ¿Qué cuenta como «ya visto»? → R: Toda pregunta del cliente (confirmada, sugerida o
  quitada) y toda propuesta de pregunta, pendiente o decidida, de cualquier origen (2.1). Lo
  quitado por una persona es un «no» igual que lo descartado.
- P: ¿Un camino nuevo para «Sugerir otra»? → R: **No**: el mismo endpoint y el mismo trabajo,
  con `{"only": "faq"}` (requisito 4). Un tipo de trabajo nuevo pediría migración (el
  `CHECK` de `jobs.kind`) y una ruta nueva, para lo mismo.
- P: ¿Cuántas candidatas se piden? → R: **3** en los dos casos (1.3): una de repuesto por si
  repite, sin pagar las 8 de hoy.
- P: ¿Quién paga «Sugerir otra»? → R: **Como el constructor**: «Construcción y pruebas»,
  Auphere hasta el tope del partner (5.1). No es una prueba del agente, así que no entra la
  bolsa del cliente.
- P: ¿Se quita `suggested` de lo que propone el constructor? → R: **Sí** (6.1), lo que el
  arreglo de B1 dejó pendiente para cuando la deduplicación fuese por la pregunta.
- P: ¿Dónde va el foco cuando llega la nueva? → R: **Se queda en el botón** y la nueva se
  anuncia con una región `polite` (3.4): quien usa teclado puede pedir otra sin volver.
