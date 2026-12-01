"""El aviso interno de una consulta de soporte ya no existe — spec 087, D6.

Hasta la spec 087, ``api/console/support.py`` mandaba un correo
``internal_alert`` a Auphere y un acuse al partner con cada ticket. Luis decidió
el 2026-12-01 que ningún ticket manda correo, en ninguna dirección: el equipo se
entera por la bandeja «Tickets» del panel y su contador. Esta prueba fija que
no vuelva ninguno de los dos, y que la plantilla ``internal_alert`` siga
existiendo para quien la usa todavía (``account_deletion``).
"""

from __future__ import annotations

from pathlib import Path

from nexus_api.api.console import support
from nexus_api.config import get_settings
from nexus_api.services.email_catalog import CATALOG, EmailKind

_SUPPORT = Path(support.__file__)
_SERVICE = _SUPPORT.parents[2] / "services" / "support_tickets"


def test_the_support_code_sends_no_mail() -> None:
    sources = [_SUPPORT.read_text()] + [p.read_text() for p in sorted(_SERVICE.glob("*.py"))]
    for text in sources:
        assert "send_template" not in text
        assert "send_localized" not in text
        assert "email=True" not in text
        assert "INTERNAL_ALERT" not in text


def test_the_alert_address_setting_is_gone() -> None:
    assert not hasattr(get_settings(), "support_alert_email")


def test_internal_alert_stays_for_its_other_users() -> None:
    assert EmailKind.INTERNAL_ALERT in CATALOG
