# Tareas: el webhook de cobros guarda las facturas con importes decimales (093)

Hotfix P0. Es el único plan de ejecución.

- [X] T001 Prueba de `verify_signature` (`tests/unit/test_billing_webhook_payload.py`): un `invoice.paid` con la forma de producción sale sin `Decimal`, igual al cuerpo firmado, y una firma mala se sigue rechazando. Vista en rojo el 2026-12-03 sobre `main` (`54300dec`): 2 de 3, con los `Decimal` en `pricing.unit_amount_decimal` y `price.unit_amount_decimal`. _Requisitos: 1.2, 1.3_
- [X] T002 Prueba del webhook (`tests/integration/test_billing_webhook.py::test_an_invoice_with_decimal_amounts_is_recorded`): la factura entra, queda una fila y el importe decimal se guarda como texto. Vista en rojo sin el arreglo con el mismo `TypeError: Object of type Decimal is not JSON serializable` que en producción. _Requisitos: 1.1, 1.2_
- [X] T003 `verify_signature` verifica con el SDK y devuelve `json.loads(payload)`. _Requisitos: 1.1, 1.2, 1.3_
- [X] T004 Lint y las suites de cobros (frontera del SDK, enrutado de eventos, proveedor, worker, consumidor del stream, tarjeta y cargos, membresías, contrato de cobros de la consola) en verde el 2026-12-03: 95 pruebas, incluidas las dos nuevas, sobre una base propia, y otra vez tras poner la rama sobre `main` `1d99e985`; `ruff check`, `ruff format --check` y `mypy` limpios en lo tocado. _Requisitos: todos_
- [ ] T005 Tras desplegar en producción: ningún `POST /webhook/billing` con 500 en `/nexus/prod/api` desde el despliegue; los tres avisos de Auphere Partner Argentina quedan en `billing_events` (reintento de Stripe o reenvío desde el Dashboard), y si el `invoice.paid` era una recarga automática, el saldo del partner la refleja. _Requisitos: 1.1_
- [ ] T006 Fusionar `main` en `develop` después del despliegue, como con las hotfixes anteriores. _Requisitos: todos_
