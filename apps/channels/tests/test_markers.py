"""Bug ``ubicacion-sale-como-texto`` (2026-12-10): la gramática de las marcas internas.

Las marcas (``[location:…]``, ``[image]``, ``[media:image]``…) son texto para el
modelo y para el panel. Nunca pueden salir hacia el cliente final. Saber qué es una
marca vive en un solo sitio, que comparten la API y el worker.
"""

from __future__ import annotations

import pytest

from nexus_channels.markers import caption_or_none, is_internal_marker

pytestmark = [pytest.mark.unit]


@pytest.mark.parametrize(
    "text",
    [
        "[location:lat=10.492600,lon=-66.852800]Jemma's Hair Salón — Chacao",
        "[location:lat=0.000000,lon=0.000000]",
        "[image]",
        "[video]",
        "[audio]",
        "[document]",
        "[sticker]",
        "[interactive]",
        "[comprobante]",
        "[media:image]",
        "[media:image]el pie que escribió el cliente",
        "[template:recordatorio] cliente='Ana'",
        "[interactive:button:si]Sí",
        "[reaction:👍:on=wamid.X]",
        "[unsupported:edit]",
        "[contacts]Ana +58 424 0000000",
        "  [image]  ",
    ],
)
def test_internal_markers_are_recognised(text: str) -> None:
    assert is_internal_marker(text)


@pytest.mark.parametrize(
    "text",
    [
        "Te esperamos en Local 3, planta baja de Residencias Chacao.",
        "[Nota] mañana cerramos a las 5",
        "[image] del menú, te la paso ahora",
        "[locación] no es una marca",
        "imagen",
        "",
        None,
    ],
)
def test_ordinary_text_is_not_a_marker(text: str | None) -> None:
    assert not is_internal_marker(text)


def test_a_marker_caption_becomes_no_caption() -> None:
    assert caption_or_none("[image]") is None
    assert caption_or_none("[video]") is None
    assert caption_or_none("[media:image]") is None
    assert caption_or_none("") is None
    assert caption_or_none(None) is None


def test_a_real_caption_is_kept_as_is() -> None:
    assert caption_or_none("Nuestra lista de precios") == "Nuestra lista de precios"
    assert caption_or_none("[Nota] precios de diciembre") == "[Nota] precios de diciembre"
