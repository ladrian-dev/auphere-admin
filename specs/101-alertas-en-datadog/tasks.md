# Tareas: alertas en Datadog

**Entrada**: `specs/101-alertas-en-datadog/` (spec, plan, research, data-model, quickstart).

**Pruebas**: las pide la spec (requisito 9) y la constitución (VII). Cada fase empieza por su prueba en rojo.

**Formato**: `[ID] [P?] [Historia] Descripción`. `[P]` va en archivos distintos, sin dependencias abiertas.

## Calendario (lo que manda el orden)

| Fecha | Qué |
|---|---|
| 2026-12-10 | Spec, plan, catálogo, Terraform y pruebas (fases 1 a 4) |
| ~2026-12-11 | 096 T060 → 099 T014 (logs de la app de staging en Datadog). Desde ahí, T013 |
| T033 de la 099 aplicado → +7 días | Ventana para comprobar en staging los monitores de las métricas de la app (`app_metrics`) |
| 2026-12-17 | Decisión de percentiles con CE-004 de la 099 (T016) |
| Tras una semana de logs | Simulacro (T017) y retirada de staging (fase 6) |
| Paso a `main` | Prod (fase 7), con el criterio 11.2 de la 099 |

---

## Fase 1: preparación

- [X] T001 Spec, checklist, plan, research, data-model y quickstart en `specs/101-alertas-en-datadog/`. _Requisitos: todos_
- [X] T002 Comprobar con `terraform providers schema` que el proveedor 4.32.0 tiene `error-tracking alert`, `time_slice`, `datadog_downtime_schedule` y `datadog_dashboard_json`. _Requisitos: 6.1, 5.1, 7.5_
- [X] T003 Guardar el usuario de Datadog de los P1 en el parámetro de SSM `/nexus/shared/datadog-p1-handle`, fuera de git (decisión de Luis del 2026-12-10). _Requisitos: 1.1, 1.4_

## Fase 2: base (bloquea las historias)

- [X] T004 [P] Prueba del catálogo en rojo: `apps/api/tests/unit/test_101_monitor_catalog.py`. Comprueba mensaje, prioridades, compuestos, variables, P1 de la spec, tope de P2 en staging, usuario solo en P1 de prod, SSM, entornos y silencios. _Requisitos: 1.1–1.5, 2.*, 7.1–7.5, 9.1_
- [X] T005 [P] Prueba de aislamiento en rojo: `apps/api/tests/isolation/test_101_datadog_tenant_scope.py`. Ninguna métrica, objetivo ni panel de métrica agrupa o filtra por negocio, y nada lee campos del cliente final (garantía 6). _Requisitos: 5.3, 9.2_
- [X] T006 [P] Prueba de señales: `apps/api/tests/unit/test_101_signals_exist.py`. Comprueba que cada `@event`, `@cron`, `@outcome`, `@reason`, `@kind`, métrica de la app y métrica desde logs existe en el código o en `log_metrics.tf`. _Requisitos: 9.1_
- [X] T007 [P] Prueba de sustitución: `apps/api/tests/unit/test_101_cloudwatch_replacements.py`. Genera la lista desde `30-observability` y la regla. _Requisitos: 8.1, 9.3_
- [X] T008 Catálogo `infra/terraform/50-datadog/alerts/monitors.json`: 37 monitores y 3 compuestos (data-model §2). _Requisitos: 2.1–2.7, 3.1–3.12, 4.1–4.2_
- [X] T009 `alerts_variables.tf`: `monitor_environments` = `["staging"]`, `p1_handle_parameter`, `turn_latency_percentiles` y `error_tracking_enabled`; SSM solo con prod. _Requisitos: 1.1, 7.2_

## Fase 3: historias 1, 2 y 4, los monitores (P1, P2 y P3)

- [X] T010 [US1] `monitors.tf`: catálogo × entorno, prioridad con tope en staging, usuario solo en P1 de prod, etiquetas por fuente, retraso de 900 s en las de AWS, y compuestos. _Requisitos: 1.1–1.3, 1.5, 7.1–7.3_
- [X] T011 [US1] `downtimes.tf`: silencio de staging de 03:00 a 09:30 y de 03:00 a 11:30 para las tareas periódicas (Europe/Madrid). _Requisitos: 7.5_
- [X] T012 Pruebas T004–T007 en verde (22), ruff, `mypy --strict` y `terraform validate`. Planes de solo lectura del 2026-12-10:
  - con staging, 46 recursos nuevos;
  - con staging y prod, 90 (44 de prod), con la lectura de SSM.
  
  Nada destruido. Datadog validó cada monitor que no es compuesto, y el objetivo por intervalos. Los compuestos (sus ids no se conocen al planear) y los tableros se validan al aplicar. Comprobados en el catálogo de métricas los nombres de AWS y las etiquetas del uso de logs. _Requisitos: 9.1–9.3_
- [ ] T013 [US1] Aplicar `50-datadog` en `shared`, después de 099 T014 (logs de la app en Datadog) y del commit de Luis. A las 24 h, la lista de monitores de staging sin «No Data», salvo las excepciones de quickstart §2. Dos riesgos que el plan no valida: los tableros (Datadog los valida al crearlos) y el inicio de los silencios (`2026-12-11T03:00:00`; si se rechaza por pasado, poner la fecha del día siguiente). Pulso abierto en el teléfono: los cinco primeros paneles caben en una pantalla (CE-006). _Requisitos: 2.*, 3.*, 7.2, CE-006_
- [ ] T014 [US2] Luis activa Error Tracking sobre logs en la org. Después, `error_tracking_enabled = true` y aplicar. Comprobar que «Error nuevo» se crea y que un error de prueba de staging abre un problema. _Requisitos: 3.9, 6.1–6.2_

- [ ] T027 [US1] Con T033 de la 099 encendido (hasta el 2026-12-17), comprobar en el catálogo de métricas los nombres de data-model §2 «Sin comprobar», y corregir el catálogo si alguno difiere. Hasta entonces, «Cola de entrada atascada» (P1) y los monitores de `app_metrics` no se dan por buenos. _Requisitos: 2.5, 3.7, 4.1, 4.2, 9.1_

## Fase 4: historia 3, objetivos y tableros

- [X] T015 [US3] `log_metrics.tf`: `nexus.turns.good` y `nexus.turns.bad`, solo por `env`. `slos.tf`: los tres objetivos, «Contesta a tiempo» solo en prod. `dashboards.tf` y `alerts/dashboards/*.json.tftpl`: Pulso, Clientes finales y agentes, y Plataforma, por entorno, con la nota de lo que no tiene señal. _Requisitos: 5.1–5.4_
- [ ] T016 [US3] 2026-12-17: con la medida de CE-004 de la 099, decidir `turn_latency_percentiles`. Con 30 series de holgura o más, `true` y `datadog_metric_tag_configuration` con percentiles en `turn_latency_ms`; si no, se queda la media y se anota. _Requisitos: 3.7, 5.1_

## Fase 5: el simulacro

- [ ] T017 [US1] Simulacro de staging (quickstart §3, research R10): «Proveedor LLM caído» en ALERT en menos de 10 minutos y de vuelta en OK en menos de 15. Anotar la hora de cada paso. _Requisitos: CE-001_

## Fase 6: historia 5, la retirada en staging

- [ ] T018 [US5] Prueba en rojo: en staging no queda ninguna `aws_cloudwatch_metric_alarm` salvo las del autoescalado, ni tema SNS, ni la regla `task_failed_to_start`, ni Grafana. Ajustar `test_101_cloudwatch_replacements.py` para que acepte la lista vacía. _Requisitos: 8.2, CE-005_
- [ ] T019 [US5] `30-observability`: las alarmas, `platform_alert` y sus filtros, `task_launch.tf`, el tema SNS y `grafana.tf`, condicionados a prod mientras prod no tenga monitores. Aplicar en staging con `-target`, nunca entero. _Requisitos: 8.1, 8.2_
- [ ] T020 [US5] `20-services/log_router.tf`: quitar la salida a CloudWatch de los servicios que mandan a Datadog (no `litellm`). Los grupos de logs se dejan con su retención y se borran al acabar. _Requisitos: 8.2, 8.5_
- [ ] T021 [P] [US5] Langfuse fuera, con prueba en rojo primero (ningún import de `langfuse` en `apps/*/src`, ni la dependencia en `apps/worker/pyproject.toml`). Afecta a `observability/langfuse_client.py`, `tracing.py` y sus usos en `runtime/`, `guardrails/`, `persistence/`, `config.py`, `bootstrap.py`, `apps/mcp/.../metrics.py` y las variables de `20-services`. La columna de `db/models/qa.py` se queda. _Requisitos: 8.4_

## Fase 7: prod, en el paso a `main`

- [ ] T022 Con el criterio 11.2 de la 099 cumplido: `monitor_environments = ["staging", "prod"]`, aplicar, y la notificación de prueba de cada P1 (CE-003). _Requisitos: 1.1, 7.2, CE-003_
- [ ] T023 Tras una semana de monitores en prod: la retirada de T019 y T020 en prod, más `infra/grafana/dashboards/nexus-margin.json`, `infra/observability/grafana/` y las dos alarmas creadas a mano (y sus `import`). _Requisitos: 8.3, CE-002_
- [ ] T024 Dos semanas de prod: ningún P1 salta dos veces sin algo que hacer (CE-004). _Requisitos: CE-004_

## Fase 8: cierre

- [X] T025 [P] `docs/datadog.md`: sección «Alertas, objetivos y tableros», con cómo añadir un monitor al catálogo, las etiquetas por fuente y los silencios. _Requisitos: 7.1_
- [ ] T026 [P] KB: la fila de A3 en `decisions/ADR-051-observabilidad-en-datadog.md`. _Requisitos: IX_

## Dependencias

- Las fases 1 y 2 bloquean todo. Las fases 3 y 4 dependen de la 2 y entre sí solo por `monitors.tf` (las etiquetas).
- T013 espera a 099 T014. T027 espera a que T033 de la 099 esté aplicado. T017 espera a T013. La fase 6 espera a T017. La fase 7 espera a `main` y al criterio 11.2.
- T021 no espera al simulacro: Langfuse está en modo vacío.
