# Tareas: un número sin configurar no tira la lista de clientes (090)

Hotfix P0. Es el único plan de ejecución.

- [X] T001 Prueba de `_visible_out` (`tests/unit/test_visible_state_out_reason.py`, la misma de `develop`): una pausa lleva su motivo; un agente listo sin canal con `unconfigured` sale sin motivo; ningún estado que no sea `paused` lleva motivo. Vista en rojo el 2026-12-03 sobre `main` (`a0578c8d`): 5 de 6, con el mismo `ValidationError` que en producción. _Requisitos: 1.2, 1.3_
- [X] T002 Prueba de la lista y del panel (`tests/integration/clients/test_clients_list.py::test_a_number_left_unconfigured_does_not_take_down_the_list`): un cliente con un agente publicado y su único número en `unset`, junto a otro cliente; la lista responde con los dos y el panel del primero responde 200. Vista en rojo sin el arreglo, con el mismo `ValidationError`. _Requisitos: 1.1, 1.4_
- [X] T003 `_visible_out` pasa `pause_reason` solo cuando el estado es `paused`. El cambio es idéntico al de `develop` (`5cda16ab`), sin el resto de aquel commit. _Requisitos: 1.1, 1.2, 1.3, 1.4_
- [X] T004 `./scripts/verify.sh lint`, las pruebas nuevas y las suites que pasan por el serializador, en verde el 2026-12-03: 175 pruebas (estado visible, spec 063, endpoints de consola, `integration/clients/`, ciclo de vida del agente, alta de cliente) sobre una base propia. El contrato OpenAPI no cambia (`export_openapi.py --check`). _Requisitos: todos_
- [ ] T005 Tras desplegar en producción: la lista de clientes del partner afectado vuelve a cargar, y el panel del cliente nuevo también. Se comprueba en `/nexus/prod/api`: ningún `GET /console/clients?…` con 500 desde el despliegue. _Requisitos: 1.1, 1.4_
- [ ] T006 Fusionar `main` en `develop` después del despliegue, como con las hotfixes anteriores. El cambio del serializador es el mismo a los dos lados. _Requisitos: todos_
