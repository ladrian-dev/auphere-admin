# Lista de calidad de la especificación: envío a Datadog

**Propósito**: comprobar que la spec está completa y es clara antes del plan
**Creada**: 2026-12-09
**Spec**: [spec.md](../spec.md)

## Calidad del contenido

- [x] Sin detalles de implementación (lenguajes, frameworks, APIs)
- [x] Centrada en el valor para el usuario y el negocio
- [x] Escrita para quien no es técnico
- [x] Todas las secciones obligatorias completas

## Completitud de los requisitos

- [x] No queda ninguna marca [NEEDS CLARIFICATION]
- [x] Los requisitos se pueden probar y no son ambiguos
- [x] Los criterios de éxito se pueden medir
- [x] Los criterios de éxito no dependen de la tecnología
- [x] Todos los escenarios de aceptación están definidos
- [x] Los casos límite están identificados
- [x] El alcance está acotado
- [x] Dependencias y supuestos identificados

## Preparada para el plan

- [x] Todo requisito funcional tiene criterios de aceptación claros
- [x] Los escenarios cubren los flujos principales
- [x] La feature cumple los resultados medibles de los criterios de éxito
- [x] No se cuelan detalles de implementación en la spec

## Notas

- **Tecnología con nombre.** La spec nombra Datadog, CloudWatch, Firehose, OTLP, `PutMetricData`, Sensitive Data Scanner y Terraform. Es a propósito: el transporte es justo lo que decidió ADR-051, y en esta spec esas piezas son el qué, no el cómo. También la 096 nombraba uvicorn y pgbouncer. El cómo (FireLens y su configuración, el proveedor de Terraform, los recursos concretos) queda para el plan.
- **Criterios de éxito.** CE-001, CE-005 y CE-006 se miden contra CloudWatch o contra el autoescalado actuales, porque lo que se prueba es que el cambio no pierde nada.
- **Sin marcas de aclaración.** Los siete puntos donde la spec se separa de la propuesta están escritos en «Lo que cambia respecto a la propuesta de ADR-051», para que Luis los revise:
  1. los grupos de logs se retiran en A3;
  2. staging solo manda métricas mientras se verifica la entrada OTLP;
  3. las métricas no llevan la etiqueta del negocio;
  4. `litellm` no se envía;
  5. la integración con AWS solo recoge staging hasta `main`;
  6. staging manda sin esperar al aviso a los clientes, si Luis confirma que no lleva datos de personas reales;
  7. los logs de Aurora solo salen sin parámetros ni valores de filas.

  Lo que depende de él (el aviso del subencargado, el patrón del `apply` de prod) va en los supuestos.
- **Comprobaciones que no se dan por hechas.** La región eu-south-2 en la integración y en Firehose, y el cobro de la entrada OTLP, van como supuestos a investigar en el plan.
