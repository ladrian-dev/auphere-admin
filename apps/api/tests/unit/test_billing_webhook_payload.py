"""Spec 093 · el aviso verificado se puede guardar tal cual.

El 2026-12-03 a las 13:55 UTC el webhook de cobros empezó a responder 500 a
cada aviso de factura: ``TypeError: Object of type Decimal is not JSON
serializable`` al guardar ``billing_events.payload``. El SDK de Stripe (15.x)
convierte en ``Decimal`` los campos ``*_decimal`` de una factura
(``lines.data[].pricing.unit_amount_decimal``, ``price.unit_amount_decimal``)
cuando se construye el evento, y ``to_dict()`` los devolvía así.

Unidad y no integración porque lo que se comprueba es **qué devuelve la
verificación**: un diccionario que es JSON de verdad, igual al cuerpo que
firmó Stripe.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from decimal import Decimal
from typing import Any

import pytest

from nexus_api.billing.events import redact_payload
from nexus_api.billing.provider import verify_signature

_SECRET = "whsec_test_spec093"


def _sign(payload: bytes) -> str:
    ts = int(time.time())
    mac = hmac.new(_SECRET.encode(), f"{ts}.".encode() + payload, hashlib.sha256).hexdigest()
    return f"t={ts},v1={mac}"


def _invoice_event() -> dict[str, Any]:
    """Un ``invoice.paid`` con la forma que tiene en producción.

    Lo que hace saltar la conversión del SDK es ``object: "invoice"`` y sus
    líneas con precio: los avisos de prueba de spec 005 no lo llevaban.
    """
    return {
        "id": "evt_test_spec093",
        "object": "event",
        "type": "invoice.paid",
        "api_version": "2025-09-30.clover",
        "data": {
            "object": {
                "id": "in_test_spec093",
                "object": "invoice",
                "amount_paid": 4050,
                "status": "paid",
                "metadata": {"kind": "auto_recharge"},
                "lines": {
                    "object": "list",
                    "data": [
                        {
                            "id": "il_test_spec093",
                            "object": "line_item",
                            "amount": 4050,
                            "pricing": {
                                "type": "price_details",
                                "unit_amount_decimal": "4050.5",
                            },
                            "price": {
                                "id": "price_test_spec093",
                                "object": "price",
                                "unit_amount": 4050,
                                "unit_amount_decimal": "4050.5",
                            },
                        }
                    ],
                },
            }
        },
    }


def _decimals(value: Any, path: str = "") -> list[str]:
    if isinstance(value, Decimal):
        return [path]
    if isinstance(value, dict):
        return [p for k, v in value.items() for p in _decimals(v, f"{path}.{k}")]
    if isinstance(value, list):
        return [p for i, v in enumerate(value) for p in _decimals(v, f"{path}[{i}]")]
    return []


def test_a_verified_invoice_notice_is_plain_json() -> None:
    """Lo que sale de la verificación se puede escribir en JSONB."""
    body = json.dumps(_invoice_event()).encode()
    event = verify_signature(payload=body, signature=_sign(body), secret=_SECRET)

    assert _decimals(event) == [], "la verificación devolvió Decimal: el INSERT del aviso falla"
    json.dumps(event)
    json.dumps(redact_payload(event))


def test_the_verified_notice_is_the_body_stripe_signed() -> None:
    """Ni redondeos ni tipos del SDK: el importe decimal sigue siendo el texto
    que mandó Stripe, y el resto del aviso no cambia."""
    sent = _invoice_event()
    body = json.dumps(sent).encode()
    event = verify_signature(payload=body, signature=_sign(body), secret=_SECRET)

    assert event == sent
    line = event["data"]["object"]["lines"]["data"][0]
    assert line["pricing"]["unit_amount_decimal"] == "4050.5"
    assert line["price"]["unit_amount_decimal"] == "4050.5"


def test_a_bad_signature_still_refuses_the_notice() -> None:
    """Leer el cuerpo como JSON no adelanta nada a la firma."""
    from stripe import SignatureVerificationError

    body = json.dumps(_invoice_event()).encode()
    with pytest.raises(SignatureVerificationError):
        verify_signature(payload=body, signature="t=1,v1=deadbeef", secret=_SECRET)
