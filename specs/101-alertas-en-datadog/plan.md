# Plan de implementación: alertas en Datadog

**Rama**: `101-alertas-en-datadog` | **Fecha**: 2026-12-10 | **Spec**: [spec.md](spec.md)

**Entrada**: la especificación de `specs/101-alertas-en-datadog/spec.md`.

## Resumen

Los monitores, los objetivos de servicio y los tableros de ADR-051 se definen como Terraform en `infra/terraform/50-datadog`, el stack que ya administra la org de Datadog desde la 099.

- **El catálogo vive en un JSON** (`50-datadog/alerts/monitors.json`). Terraform lo lee con `jsondecode` y rellena las etiquetas de cada entorno con `templatestring`. Las pruebas leen el mismo archivo y comprueban:
  - prioridades y entornos;
  - que staging no notifica;
  - que ninguna métrica se agrupa por negocio;
  - que cada evento y campo que se consulta existe en el código.
- **Un monitor por entrada y por entorno** de `monitor_environments`. El valor por defecto es `["staging"]`, y prod se añade en el paso a `main`.
- **Los P1 de prod nombran al usuario de Datadog** guardado en SSM (`/nexus/shared/datadog-p1-handle`). Staging nunca nombra a nadie y no pasa de P2.
- **Staging se silencia mientras está aparcado**, con un `datadog_downtime_schedule` diario.
- **Los objetivos y los tableros van también por entorno.** Así cada uno lleva sus etiquetas: los logs dicen `env:prod` y las métricas de la app `env:production`.
- **Tres métricas desde logs nuevas**: los turnos buenos y malos, para «El agente contesta». Caben en el tope de 300 series (data-model §4).
- **La retirada de CloudWatch, Grafana, `nexus-margin` y Langfuse** es la última fase. Va después del simulacro de staging, y en prod solo tras el criterio 11.2 de la 099 y una semana de monitores.

## Contexto técnico

**Lenguaje/versión**: Terraform ≥ 1.10 (CI fija 1.15.8 desde la rama `099-cierre`). Python 3.11 para las pruebas estáticas.

**Dependencias principales**: proveedor `DataDog/datadog` 4.32.0, ya fijado en `50-datadog`, con `datadog_monitor` (tipos `log alert`, `query alert`, `composite` y `error-tracking alert`), `datadog_service_level_objective` (`metric` y `time_slice`), `datadog_downtime_schedule`, `datadog_dashboard_json`, `datadog_logs_metric` y `datadog_metric_tag_configuration`. Proveedor `aws` para leer el parámetro de SSM. Comprobado con `terraform providers schema` el 2026-12-10.

**Almacenamiento**: ninguno nuevo. El estado del stack, en el S3 de siempre (workspace `shared`).

**Pruebas**: pytest, en `apps/api/tests/unit/test_101_*.py` y `apps/api/tests/isolation/test_101_datadog_tenant_scope.py`. Leen el JSON y los `.tf`; no llaman a Datadog.

**Plataforma**: Datadog EU1, org de Auphere.

**Tipo de proyecto**: infraestructura como código.

**Objetivos de rendimiento**: un P1 salta en menos de 10 minutos desde que empieza su condición (CE-001), y la notificación de prueba llega en menos de un minuto (CE-003).

**Restricciones**:
- 300 series propias en la org (099, data-model §3.3).
- Los monitores de logs solo ven lo indexado, con cuotas diarias de 150.000 en prod y 50.000 en staging. Ventana máxima de 2 días.
- Staging aparcado de 03:00 a 09:00 (Europe/Madrid).
- Nada en prod antes de `main`.

**Escala**: unos 35 monitores por entorno, 3 objetivos y 3 tableros.

## Constitution Check

*Puerta: se rellena antes de la fase 0 y se vuelve a comprobar después del diseño.*

| # | Principio | ¿Cumple? | Prueba / justificación |
|---|---|---|---|
| I | Aislamiento entre tenants | ☑ | `tests/isolation/test_101_datadog_tenant_scope.py`: ninguna métrica, objetivo ni panel de métrica se agrupa o filtra por negocio. Las consultas de logs pueden agrupar por `@tenant_id` (garantía 6: el negocio va en el log) y ninguna lee campos del cliente final |
| II | Corte por superficie de confianza | ☑ | Superficie `0`: no hay superficie de agente nueva |
| III | Lo leído es dato | ☑ | No aplica: nada se lee para un agente |
| IV | Acción `mutates` con aprobación durable | ☑ | No hay acción de agente. Los `apply` los lanza una persona, y la retirada de prod espera al criterio 11.2 |
| V | Estados honestos | ☑ | Criterio 5.4: un panel sin señal lo dice. Los monitores que solo tienen datos en prod lo llevan en su mensaje y en el catálogo (`envs`) |
| VI | Por API, nunca navegando | ☑ | Todo por el proveedor de Terraform. Solo la activación de Error Tracking es a mano, si no hay API (supuesto de la spec) |
| VII | Test primero | ☑ | Cada fase empieza por su prueba estática en rojo (tasks.md) |
| VIII | Licencias | ☑ | No entra ninguna dependencia: el proveedor de Datadog ya está en el stack desde la 099 |
| IX | La KB es dueña del porqué | ☑ | [[ADR-051-observabilidad-en-datadog]]; la fila de A3 se actualiza al cerrar |

### Las tres puertas que `/speckit-tasks` comprueba

| Puerta | Respuesta | Tarea que la cubre |
|---|---|---|
| **Aislamiento**: ¿qué garantías toca? | La 6 (el negocio en logs y trazas, nunca como etiqueta de una métrica) | T005 en `tests/isolation/` |
| **Licencias**: ¿qué dependencia nueva entra? | Ninguna | — |
| **Medidor**: ¿qué gasta y dónde lo ve el partner? | Nada del partner. El gasto de Datadog lo vigilan los monitores de cuota y de series (P2 y P3) | T008, T016 |

**Complejidad que hay que justificar:** ver abajo.

## Estructura del proyecto

### Documentación (esta spec)

```text
specs/101-alertas-en-datadog/
├── spec.md
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── checklists/requirements.md
└── tasks.md
```

### Código

```text
infra/terraform/50-datadog/
├── alerts/
│   ├── monitors.json          # el catálogo: monitores, compuestos y silencios
│   └── dashboards/
│       ├── pulso.json.tftpl
│       ├── clientes.json.tftpl
│       └── plataforma.json.tftpl
├── alerts_variables.tf        # monitor_environments, p1_handle_parameter, turn_latency_percentiles
├── monitors.tf                # datadog_monitor (catálogo × entorno) y compuestos
├── downtimes.tf               # silencio de staging mientras está aparcado
├── slos.tf                    # los tres objetivos
├── dashboards.tf              # datadog_dashboard_json × entorno
└── log_metrics.tf             # + nexus.turns.good, nexus.turns.bad

infra/terraform/30-observability/   # fase de retirada (US5): alarmas, SNS, grafana.tf
infra/terraform/20-services/        # fase de retirada: task_launch.tf, Langfuse en taskdefs y variables
apps/api/src/nexus_api/core/        # fase de retirada: cliente de Langfuse
apps/worker/src/nexus_worker/       # fase de retirada: llamadas a Langfuse
infra/grafana/, infra/observability/grafana/   # fase de retirada

apps/api/tests/unit/test_101_monitor_catalog.py
apps/api/tests/unit/test_101_signals_exist.py
apps/api/tests/unit/test_101_cloudwatch_replacements.py
apps/api/tests/isolation/test_101_datadog_tenant_scope.py
docs/datadog.md                     # sección «Alertas, objetivos y tableros»
```

**Decisión de estructura**: todo va en `50-datadog`, que ya es el stack de la org de Datadog (workspace `shared`). Un stack nuevo obligaría a compartir el proveedor y los secretos dos veces.

## Seguimiento de complejidad

| Qué se añade | Por qué hace falta | Alternativa más simple descartada |
|---|---|---|
| El catálogo en JSON, y no en HCL | Las pruebas de la spec (9.1 a 9.3) necesitan leerlo sin un intérprete de HCL. Con `jsondecode` Terraform lo lee igual | En HCL, las pruebas tendrían que hacer regex sobre 35 bloques, que se rompe con cualquier cambio de formato |
| Monitores compuestos («Agentes en silencio», «API caída», «Caché de prompts baja») | Las tres condiciones de la spec combinan dos señales con un volumen mínimo | Una fórmula de logs no admite «A ≥ 10 y B < 1» con el umbral en las dos |
| Tableros y objetivos por entorno | Las etiquetas no coinciden entre fuentes (`env:prod` en logs y `env:production` en métricas). Una variable de plantilla no puede servir a las dos | Unificar las etiquetas es un cambio en la app y en la 099, fuera del alcance |
