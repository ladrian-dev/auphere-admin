# Guía de validación: alertas en Datadog

Cómo se comprueba que la spec 101 funciona, de principio a fin. Los nombres y las consultas están en [data-model.md](data-model.md) y en `infra/terraform/50-datadog/alerts/monitors.json`.

## 0. Antes de aplicar

- **Logs de la app de staging en Datadog** (099 T014). Sin ellos, «Servicio sin logs» salta nada más aplicarse.
- **Error Tracking activado en la org.** Lo hace Luis desde la página de Error Tracking. Después: `error_tracking_enabled = true`.
- **Las pruebas en verde:**

  ```bash
  cd apps/api && uv run pytest tests/unit/test_101_monitor_catalog.py tests/unit/test_101_signals_exist.py tests/unit/test_101_cloudwatch_replacements.py tests/isolation/test_101_datadog_tenant_scope.py -q
  ```

## 1. Aplicar en staging

```bash
cd infra/terraform/50-datadog
AWS_PROFILE=nexus terraform workspace select shared
AWS_PROFILE=nexus terraform plan -out=101.tfplan   # ~46 recursos nuevos, nada destruido
AWS_PROFILE=nexus terraform apply 101.tfplan
```

**Esperado** (46 recursos):
- 33 monitores de staging (34 con Error Tracking), de ellos 7 componentes que no avisan solos;
- 3 compuestos y 1 monitor de la org;
- 2 silencios, 2 objetivos, 3 tableros y 2 métricas desde logs.

Ningún monitor de staging nombra a nadie, y ninguno pasa de P2.

## 2. Monitores con datos (24 h después)

**En la lista de monitores**, `tag:(env:staging AND spec:101)`, cada uno está en OK o en ALERT, no en «No Data». Las excepciones:
- los que solo tienen datos con las métricas de la app (`app_metrics`) fuera de su semana;
- los de Error Tracking antes de activarlo.

**El silencio**: a las 03:00 (Madrid) los monitores de staging pasan a silenciados, y a las 09:30 vuelven. Las tareas periódicas vuelven a las 11:30.

## 3. Simulacro de staging (CE-001)

1. Mirar si el fallo simulado del Playground escribe `llm.call_complete` con `outcome:failed` (research R10). Si no, una versión nueva del secreto del proveedor con un valor inválido, sin leer el actual.
2. Mandar 3 o más mensajes al agente de prueba de staging en 10 minutos.
3. **Esperado**: «Proveedor LLM caído · staging» en ALERT en menos de 10 minutos, con el proveedor en el aviso, y sin notificar a nadie.
4. Volver: `AWSCURRENT` a la versión anterior y un despliegue forzado. El monitor vuelve a OK en menos de 15 minutos.

## 4. Prod, en el paso a `main` (CE-003, CE-004)

- Con el criterio 11.2 de la 099 cumplido, se aplica con `monitor_environments = ["staging", "prod"]`.
- **La notificación de prueba**: en cada P1 de prod, «Test Notifications» llega al teléfono de Luis en menos de un minuto.
- **Dos semanas**: ningún P1 salta dos veces sin algo que hacer. Si pasa, se revisa su umbral.

## 5. Retirada (CE-005)

**En staging, tras el simulacro**:

```bash
cd infra/terraform/30-observability
AWS_PROFILE=nexus terraform workspace select staging
AWS_PROFILE=nexus terraform plan -target=… # solo las alarmas, el tema SNS, la regla y Grafana
```

Nunca un `apply` entero de `30-observability` en staging.

**Esperado**:

```bash
aws cloudwatch describe-alarms --alarm-name-prefix nexus-staging-
```

Esto devuelve solo las alarmas del autoescalado. Los monitores de Datadog siguen en OK.
