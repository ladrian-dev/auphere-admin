# Tareas: spec 084

Orden de ejecución. Cada tarea de prueba se ve en **rojo** antes de su implementación. Sin
suites completas: solo los archivos de prueba tocados, `verify.sh lint`, y en la consola su
vitest de lo tocado, `tsc`, eslint y `next build`. Base propia por `NEXUS_DATABASE_URL` y `NEXUS_REDIS_URL` (en la tanda del 2026-11-29, `nexus_test_085` con Redis 13).

## Fase 0 — Spec

- [x] **T001** `spec.md` (con las clarificaciones decididas sin Luis), `plan.md`,
  `contracts/console-api.md`, `checklists/requirements.md` y este `tasks.md`.
  _Requisitos: todos_

## Fase 1 — El constructor deja pocas y distintas (Historia 1)

- [x] **T002** [P] Pruebas unitarias `apps/api/tests/unit/test_084_faq_suggestions.py`:
  - `normalize_question` junta mayúsculas, tildes, signos y espacios;
  - el prompt de la pasada y el de una sola pregunta llevan `<pendientes>` y `<descartadas>`
    vallados, con las etiquetas que traiga el texto neutralizadas;
  - el prompt pide como mucho 3 candidatas; el de una sola pregunta, solo `faqs`.

  _Requisitos: 1.3, 2.1, 2.3, 2.4, 4.3_
- [x] **T003** Pruebas de integración `apps/api/tests/integration/builder/test_084_faq_suggestions.py`
  (pasada completa, con el trabajo y el constructor falso):
  - de cinco candidatas quedan dos; el resultado cuenta dos;
  - no vuelve lo que repite normalizado una confirmada, una sugerida, una quitada, una
    propuesta pendiente, una aceptada o una descartada, de cualquier origen; ni dos iguales
    de la misma pasada; cada una deja su línea en `discarded`;
  - el modelo recibe lo pendiente y lo descartado (y lo quitado);
  - lo propuesto es `{q, a}`, sin `suggested`; una pendiente vieja con `suggested: true`
    también deduplica y al aceptarla queda confirmada;
  - dos escrituras a la vez del mismo cliente no dejan la misma pregunta.

  _Requisitos: 1.1, 1.2, 1.4, 2.1, 2.2, 2.3, 2.5, 6.1, 6.2_
- [x] **T004** [P] Prueba de aislamiento `apps/api/tests/isolation/test_084_faq_suggestions_scope.py`
  (garantías 1 y 7): con preguntas pendientes, descartadas y quitadas en el cliente B, el
  modelo de A no las recibe y no descartan la misma pregunta en A; «Sugerir otra» con el
  `ref` de B desde el partner A da el 404 opaco y no deja trabajo en B.
  _Requisitos: 7.1, 7.2_
- [x] **T005** Pruebas de integración de «Sugerir otra» en el mismo fichero que T003:
  - `POST …/business/builder` con `{"only": "faq"}` → 202 y el trabajo lleva
    `progress.input.only = "faq"`; otro POST con ese en cola devuelve el mismo id;
  - el trabajo deja como mucho una, sin políticas y sin tocar los agentes sugeridos;
  - sin modelo, la primera del sector que no repite;
  - no cuenta para la huella: tras él, `launch_client_builder` sigue lanzando la pasada;
  - sin partida, 402 `build_budget_exhausted` y ningún trabajo nuevo;
  - el modelo que no responde deja `failed` con `builder_unavailable` y nada escrito;
  - se mide con origen `builder` y tarea `build` en `job:{id}`;
  - sin cuerpo, la pasada completa de siempre; un cuerpo con otra clave, 422.

  _Requisitos: 3.9, 4.1–4.7, 5.1, 5.2_
- [x] **T006** `services/builder/client_profile.py`: `normalize_question`, `seen_questions`,
  `MAX_FAQS = 2`, `MAX_FAQS_ONE = 1`, el candado por cliente, `{q, a}` sin `suggested`,
  `only="faq"` en `write_proposals` y `build_client_profile`, la primera del sector sin modelo.
  _Requisitos: 1.1, 1.2, 1.4, 2.1, 2.2, 2.5, 4.3, 4.4, 4.5, 6.1, 6.2_
- [x] **T007** El prompt: `SYSTEM` pide ≤ 3 y no repetir lo de las listas; `SYSTEM_ONE_FAQ`;
  `<pendientes>` y `<descartadas>` con `fence`, 40 de cada. _Requisitos: 1.3, 2.3, 2.4, 4.3_
- [x] **T008** `api/console/client_builder.py`: cuerpo opcional `BuilderJobIn {only}`
  (`extra="forbid"`), el trabajo vivo que se reutiliza y el `progress.input`.
  _Requisitos: 3.9, 4.1, 4.2, 4.7, 7.2_
- [x] **T009** `tests/integration/builder/test_client_builder_and_copilot.py`: lo propuesto ya
  no lleva `suggested`. _Requisitos: 6.1_

## Fase 2 — La consola (Historia 2)

- [x] **T010** Pruebas `apps/console/src/components/business/sections/__tests__/faqs-section.test.tsx`
  (acciones inyectadas, axe):
  - quien escribe ve dos y el total en el título; quien solo lee, todas y sin botones;
  - decidir una enseña la siguiente;
  - «Sugerir otra» con cola enseña la siguiente sin llamar a `suggest`;
  - sin cola, `suggest` → esqueleto con `aria-busy` y estado anunciado → la nueva y su
    anuncio; el foco sigue en el botón;
  - sin nada nuevo, «No se nos ocurre otra distinta de las que ya tienes»;
  - el fallo del trabajo y el del inicio con «Reintentar»; el 402 con `money.build.blocked`;
  - sin ninguna por confirmar, «Sugerir una pregunta»; sin ficha, sin botón.

  _Requisitos: 3.1–3.12_
- [x] **T011** Cinco estados del bloque nuevo (skill `ui-states-checklist`): cargando,
  vacío, error, parcial, ideal; cubiertos por T010. _Requisitos: 3.6, 3.7, 3.8, 3.11, 3.12_
- [x] **T012** `lib/backend/agent-life.ts` (`startClientBuilder(ref, body?)`) y
  `suggestFaqAction` en `business/client-builder-actions.ts`. _Requisitos: 4.1_
- [x] **T013** `business/sections/faqs-section.tsx`: la cola con dos a la vista, el total, el
  botón y sus estados, la región anunciada. _Requisitos: 3.1–3.12_
- [x] **T014** `i18n/lanes/amendment.ts`: las claves nuevas, en español e inglés.
  _Requisitos: 3.1, 3.4–3.8_

## Fase 3 — Documentación y verificación

- [x] **T015** `docs/ficha-del-negocio.md` (el constructor del cliente) y `docs/console.md`
  (Preguntas frecuentes), en el mismo commit que el código. _Requisitos: todos_
- [x] **T016** `./scripts/verify.sh lint`; pytest de lo tocado; worker: su suite de lo
  tocado (`client_builder` no cambia, pero sus pruebas de API lo corren); consola: vitest de
  lo tocado, `tsc`, eslint y `next build`. _Requisitos: todos_
- [x] **T017** Pasada viva con la consola en un puerto libre (no 3117): 360 px, claro y
  oscuro, teclado (foco ≥ 2 px, objetivos ≥ 24 px). _Requisitos: 3.12_
- [ ] **T018** En staging: una «Sugerir otra» real en un cliente de prueba; contar los eventos
  `build` de `job:{id}` (tokens y coste) y dejarlo en `plan.md` § «Coste y medida».
  _Requisitos: 5.1, CE-003_
- [x] **T019** La nota de KB enlaza a `specs/084-faq-sugeridas/`. _Constitución §IX_
- [x] **T020** Guion de commits `.claude/commits/2026-11-29-084.sh`. _Requisitos: —_

## Notas de implementación (2026-11-29)

`/speckit-analyze` se hizo a mano antes de implementar (2026-11-26): cada criterio 1.1–7.2
tiene tarea y prueba, sin contradicciones entre spec, plan y tareas. Se paró a medias por
etapas y se retomó el 2026-11-29 sobre `develop` `92363166`, en la rama `084-faq-sugeridas`.

- **T003/T004.** Los dos rojos eran de la siembra: las filas decididas no llevaban
  `decided_at`/`decided_by` y saltaba `ck_business_suggestions_decision`. La prueba de
  integración leía el prompt entero (también el de sistema, que nombra `<descartadas>`);
  ahora lee solo el mensaje con los datos.
- **2.4, más amplio que el plan.** `inert(..., BUILDER_TAGS)` neutraliza las etiquetas del
  mensaje no solo en las listas, también en el texto de la web (`<informacion>`) y en el JSON
  de la ficha (`<ficha>`): una pregunta guardada no puede abrir `<pendientes>` desde la ficha.
  Prueba unitaria `test_what_the_profile_or_the_web_says_cannot_open_or_close_the_lists_either`.
- **T009 y la prueba del bug B1.** `test_client_builder_and_copilot.py` y
  `test_accepting_a_builder_faq.py` esperaban `suggested: true` en lo propuesto; ahora
  comprueban `{q, a}` (6.1). La forma vieja la cubre `test_084_faq_suggestions.py` (6.2).
- **3.2, la siguiente ocupa el sitio.** El número a la vista no baja al decidir: si se pidió
  una tercera y se decide una, la siguiente que espera ocupa su sitio (lo que dice 3.2; el
  plan decía «baja hasta 2»).
- **Foco (3.4).** El botón ocupado lleva `aria-disabled` y `aria-busy`, no `disabled`
  (`Button loading` lo desactivaría y el navegador soltaría el foco); el clic se ignora
  mientras piensa.
- **La nueva, por su id.** La consola busca la nueva por los ids de `result.sections.faqs`,
  no contando; si ya no está pendiente (la decidió otra pestaña), dice que no hay otra.
- **402 sin «Reintentar».** Sin partida no sirve reintentar: sale el texto de la partida.
- **T017.** Pasada viva contra la API simulada de `e2e/agent-life-mock.mjs` (puertos 3184 y
  8784): a 360 px, en claro y en oscuro, y con teclado (anillo de 2 px, el foco sigue en el
  botón antes, durante y después). Se vieron el esqueleto, la nueva anunciada, «No se nos
  ocurre otra…» y «Sugerir una pregunta». Fue **antes** de los arreglos de las revisiones; el
  fallo, «Reintentar» y el 402 solo se han probado en vitest (la API simulada no falla).
- **Puertas de UI** (estados, a11y, responsive y tokens): no hubo nada bloqueante de
  accesibilidad, maquetación ni tokens. Sí salió un 🔴 de estados: una consulta que
  revienta dejaba la tarjeta pensando para siempre. Se arregló (`catch` y un tope de espera
  de 3 minutos, contado por las esperas pedidas) junto con cuatro 🟡:
  - «Reintentar» devuelve el foco a «Sugerir otra»;
  - reintentar la lectura vuelve a enseñar que piensa y no paga otra pregunta;
  - el botón ocupado se ve ocupado (el giro y `cursor-progress`; sin atenuarlo, para no
    apagar el anillo de foco, que sigue en él mientras piensa);
  - el esqueleto mide como la tarjeta.

  Cada arreglo lleva su prueba.
- **`/cso` sobre el diff:** sin CRITICAL, HIGH ni MEDIUM. Se arreglaron:
  - el nicho y el sector, que iban fuera de las cajas sin `inert` (LOW, 2.4);
  - una pregunta con saltos de línea, que ya no parte la lista;
  - los candados, que pasan a dos claves para no compartir espacio con los del líder;
  - un «Sugerir otra» en cola que nadie cogió (falló avisar al worker), que ya no se
    reutiliza pasados 2 minutos.

  Cada arreglo lleva su prueba. Queda fuera, porque ya pasaba antes de la 084: la pasada
  completa no reutiliza un trabajo vivo (un doble clic encola dos) y la partida se
  comprueba al encolar, no al gastar.
- **T018 sigue abierta:** necesita staging (CE-003 y CE-004 también).
