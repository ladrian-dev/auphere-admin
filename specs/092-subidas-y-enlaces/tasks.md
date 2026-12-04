# Tareas: las subidas dicen su límite real y los enlaces se leen hasta 10 MB (092)

Hotfix P1. Es el único plan de ejecución.

- [X] T001 Prueba de la lectura de enlaces (`tests/integration/business/test_sources.py::test_a_link_reads_as_much_as_a_file_and_more_says_too_large`): un enlace de 8 MB se lee y uno de más de 10 MB queda «pasa de 10 MB». Vista en rojo el 2026-12-03 sobre `main` (`54300dec`): `jobs.source_read.failed code=too_large`, como en producción. Con el arreglo, `test_sources.py` y `test_client_read_job.py` enteros en verde (30 pruebas) sobre una base propia; `ruff check`, `ruff format --check` y `mypy` limpios en lo tocado. _Requisitos: 1.1, 1.2_
- [X] T002 `MAX_URL_BYTES = MAX_UPLOAD_BYTES` (10 MB) en `services/knowledge_indexer.py`. _Requisitos: 1.1, 1.2_
- [X] T003 `lib/upload-limits.ts` (`CONSOLE_UPLOAD_MAX_BYTES`, `uploadCap`) y el tope en las cinco subidas: fuentes del negocio (componente y acción), conocimiento del agente, del cliente y del playbook (acciones, tabla y constructor). _Requisitos: 2.1_
- [X] T004 Textos en español e inglés: 4 MB para archivos, 10 MB para enlaces, y el aviso manda al enlace. _Requisitos: 2.2, 2.3_
- [X] T005 Pruebas de la consola al día: la de fuentes sube el PDF de 8,2 MB del 2026-12-03 con la API diciendo 10 MB y no sale de la pantalla (vista en rojo sin el cambio del componente); conocimiento a 4 MB. 57 pruebas en verde en los cuatro ficheros; `tsc --noEmit` y `eslint` limpios. _Requisitos: 2.1, 2.2_
- [ ] T006 Tras desplegar en producción: en las fuentes del negocio de `demo-de-mantenimiento-y-reparacion`, el PDF de 8,2 MB pegado como enlace se lee, y elegido como archivo avisa con el texto nuevo sin error de la plataforma. _Requisitos: todos_
- [ ] T007 Fusionar `main` en `develop` después del despliegue. _Requisitos: todos_
