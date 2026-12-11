# Especificación: el webhook de cobros guarda las facturas con importes decimales

**Rama**: `hotfix/093-webhook-cobros` · **Creada**: 2026-12-03 · **Estado**: Hotfix P0, spec retroactiva (excepción §2 de `docs/spec-driven-development.md`)

**Entrada**: revisión de los logs de producción del 2026-12-03 buscando la caída de la lista de clientes (spec 090). Apareció aparte: `POST /webhook/billing` responde 500 a cada aviso de factura desde las 13:55 UTC. Andrés, 2026-12-03: «Sí, arréglalo».

## Encabezado Auphere *(obligatorio)*

| Campo | Valor |
|---|---|
| **Superficie de confianza** | `POST /webhook/billing`, la entrada de los avisos de Stripe. No se abre ni se cierra ninguna ruta. La firma se sigue verificando antes de leer nada, sobre los mismos bytes. |
| **Garantías de aislamiento tocadas** | **Ninguna de las 7.** El partner se sigue leyendo del propio aviso (`partner_id_from`) y el importe se sigue recuperando de la API de Stripe en el worker. |
| **Nota de KB que la justifica** | Ninguna: hotfix P0. |
| **Qué se mide** | **Nada.** |

## Por qué

`billing/provider.py::verify_signature` verificaba el aviso con `stripe.Webhook.construct_event` y devolvía `event.to_dict()`. Desde stripe 15 el SDK convierte en `Decimal` los campos `*_decimal` de una factura (`lines.data[].pricing.unit_amount_decimal`, `price.unit_amount_decimal`), y `to_dict()` los conserva así. `record_event` guarda el aviso en `billing_events.payload` (JSONB), y la serialización fallaba:

```
TypeError: Object of type Decimal is not JSON serializable
[SQL: INSERT INTO billing_events …]
```

El webhook respondía 500 **antes de registrar y de encolar**. Stripe reintenta, pero cada reintento fallaba igual. Los avisos de prueba de la spec 005 no llevaban `object: "invoice"` ni líneas con precio, así que el SDK no convertía nada y las pruebas pasaban.

Episodios en producción, todos del partner Auphere Partner Argentina (`f2b97aa9…`):
- 13:55 UTC, `invoice.paid` (`evt_1UiaTa3XUhjIdERHbbp6Cftt`). Si es una recarga automática (spec 041), está cobrada y no ha llegado al saldo.
- 14:00 UTC, `invoice.payment_failed` (`evt_1UiaYV3XUhjIdERH8TRbK8Cu`).
- 15:05 y 17:07 UTC, `invoice.payment_failed` (`evt_1UiadS3XUhjIdERHWo3bOLEg`), reintento.

## Requisitos

### 1. El aviso verificado es JSON

1.1 WHEN llega un aviso de factura con importes decimales y la firma es válida THEN el sistema DEBE registrarlo en `billing_events` y responder 200.

1.2 El aviso que devuelve la verificación DEBE ser el cuerpo que firmó Stripe, leído como JSON: los importes decimales quedan como el texto que mandó Stripe, sin `Decimal` ni redondeos.

1.3 WHEN la firma no es válida THEN el sistema DEBE seguir rechazando el aviso sin leerlo (spec 005, R4.1).

El cambio es una línea: verificar con el SDK y devolver `json.loads(payload)`. Nadie aguas abajo usaba los tipos del SDK: `record_event`, `partner_id_from`, `checkout_session_id_from` y `object_id_from` leen ids y metadatos, y el worker vuelve a pedir el objeto a la API.

## Fuera

- Volver a pedir a Stripe los avisos perdidos. Stripe reintenta cada aviso fallido durante unos 3 días, así que con el despliegue antes del 2026-12-06 entran solos. Si no, se reenvían desde el Dashboard de Stripe (Webhooks → el evento → Reenviar).
- Que el worker valide que la recarga automática del 3-dic se abonó. Se comprueba a mano tras el despliegue (T005).
