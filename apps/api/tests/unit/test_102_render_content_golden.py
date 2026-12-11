"""Spec 102, Fase 2: el modelo lee lo mismo que antes de guardar el tipo.

La 102 guarda el tipo y los datos de cada entrante, y amplía la lista de tipos del
adaptador (pedido, edición, compartido, historia). Nada de eso puede cambiar el
texto que llega al modelo (``content``): esta prueba lo fija con la foto que se
tomó sobre ``develop`` antes de tocar los adaptadores.

Lo único que cambia a propósito está en ``_CHANGED``, con su motivo.

Para rehacer la foto (solo si un cambio de contenido es deliberado y está en la
spec): ``NEXUS_WRITE_GOLDEN=1 uv run pytest tests/unit/test_102_render_content_golden.py``.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from nexus_channels.meta_social.webhook_adapter import iter_events
from nexus_channels.whatsapp_meta.webhook_adapter import iter_inbound_messages

from nexus_api.api.webhooks.meta import _render_content as render_whatsapp
from nexus_api.api.webhooks.meta_social import _render_content as render_social

_FIXTURES = Path(__file__).resolve().parents[3] / "channels/tests/fixtures/kinds_102"
_GOLDEN = _FIXTURES / "render_content_golden.json"

#: Cambios deliberados respecto de la foto, cada uno con su requisito.
_CHANGED: dict[str, str | None] = {
    # 1.4: unas coordenadas fuera de rango no son una ubicación.
    "whatsapp/location_out_of_range": "[unsupported:location]",
}


def _whatsapp_envelope(message: dict[str, Any]) -> dict[str, Any]:
    return {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "1",
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "messaging_product": "whatsapp",
                            "metadata": {
                                "display_phone_number": "34600000001",
                                "phone_number_id": "1065",
                            },
                            "contacts": [{"profile": {"name": "Ana"}, "wa_id": "34611000001"}],
                            "messages": [message],
                        },
                    }
                ],
            }
        ],
    }


def _social_envelope(item: dict[str, Any]) -> dict[str, Any]:
    return {"object": "instagram", "entry": [{"id": "IGACC1", "time": 1, "messaging": [item]}]}


def current_contents() -> dict[str, str | None]:
    """Lo que el modelo lee hoy de cada ejemplo, o ``None`` si no llega a turno."""
    out: dict[str, str | None] = {}
    whatsapp = json.loads((_FIXTURES / "whatsapp.json").read_text())
    for name, message in whatsapp.items():
        parsed = list(iter_inbound_messages(_whatsapp_envelope(message)))
        out[f"whatsapp/{name}"] = render_whatsapp(parsed[0]) if parsed else None
    social = json.loads((_FIXTURES / "meta_social.json").read_text())
    for name, item in social.items():
        events = iter_events(_social_envelope(item))
        enqueued = [e for e in events if e.kind in ("message", "comment") and e.inbound]
        out[f"social/{name}"] = render_social(enqueued[0].inbound) if enqueued else None
    return out


def test_the_model_reads_what_it_read_before() -> None:
    now = current_contents()
    if os.environ.get("NEXUS_WRITE_GOLDEN") == "1":
        _GOLDEN.write_text(json.dumps(now, ensure_ascii=False, indent=1, sort_keys=True) + "\n")
    golden: dict[str, str | None] = json.loads(_GOLDEN.read_text())
    expected = {**golden, **_CHANGED}
    assert now == expected
