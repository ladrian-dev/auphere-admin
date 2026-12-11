# Lista de calidad de la especificación: La plantilla de aviso, desde la página del canal

**Propósito**: validar que la spec está completa antes de planificar
**Creada**: 2026-12-06
**Feature**: [spec.md](../spec.md)

## Calidad del contenido

- [x] Sin detalles de implementación (lenguajes, frameworks, API)
- [x] Centrada en el valor para el usuario y el negocio
- [x] Escrita para quien no es técnico
- [x] Todas las secciones obligatorias completas, también el encabezado Auphere

## Completitud de los requisitos

- [x] No queda ninguna marca [NEEDS CLARIFICATION]
- [x] Los requisitos se pueden probar y no son ambiguos (EARS, un verbo normativo)
- [x] Los criterios de éxito se pueden medir
- [x] Los criterios de éxito no dependen de una tecnología
- [x] Todos los escenarios de aceptación están definidos
- [x] Los casos límite están identificados
- [x] El alcance está acotado (Fuera de alcance)
- [x] Las dependencias y los supuestos están identificados

## Preparación de la feature

- [x] Cada requisito funcional tiene criterios de aceptación claros
- [x] Los escenarios cubren los flujos principales
- [x] La feature cumple los resultados medibles de los criterios de éxito
- [x] No se cuelan detalles de implementación en la especificación

## Notas

- **Nombres que aparecen y no son implementación:**
  - `alert_escalation_v1` es lo que el partner ve y crea en Meta, así que forma parte del comportamiento.
  - `tests/isolation/test_console_scope.py` se cita porque la constitución pide declarar en el encabezado las garantías tocadas.
- **Las cinco decisiones tomadas con criterio** están en «Decisiones tomadas sin Luis, para su revisión». No bloquean `/speckit-plan`. Si Luis cambia alguna, se cambia antes.
- **Segunda pasada, tras una revisión independiente:**
  - «La forma del aviso» se comprueba con la lista que devuelve Meta y se garantiza al crear y editar; el envío depende solo de «aprobada».
  - El encabezado ya dice que el estado de las plantillas no tiene RLS, a propósito (migración 0019).
  - El texto propuesto se lee bien también con el resumen apagado.
