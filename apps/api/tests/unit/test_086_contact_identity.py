"""Spec 086 (T023, requisitos 1.2 y 1.5) — cómo se compara un teléfono.

``phone_key`` deja las cifras (al menos 7). ``phone_forms`` da el número y sus
formas equivalentes: hoy solo México, ``52`` más 10 cifras frente a ``521`` más
las mismas 10. Una equivalencia de más juntaría a dos personas (garantía 8), así
que ningún otro país tiene formas.
"""

from __future__ import annotations

import pytest

from nexus_api.services.contacts import phone_forms, phone_key

pytestmark = pytest.mark.unit

MX_10 = "5512345678"


@pytest.mark.parametrize(
    "raw",
    [
        "+52 55 1234 5678",
        "52 55 1234 5678",
        "+52-55-1234-5678",
        "+52 (55) 1234-5678",
        "(52) 5512345678",
        "525512345678",
        " +525512345678 ",
    ],
)
def test_the_same_number_written_any_way_has_one_key(raw: str) -> None:
    assert phone_key(raw) == "525512345678"


@pytest.mark.parametrize("raw", [None, "", "   ", "+", "123456", "abc", "+56 9", "ES.10000"])
def test_too_short_or_absent_is_no_phone(raw: str | None) -> None:
    assert phone_key(raw) is None


def test_seven_digits_is_the_floor() -> None:
    assert phone_key("1234567") == "1234567"


def test_mexico_52_and_521_are_the_same_mobile() -> None:
    assert phone_forms(f"52{MX_10}") == frozenset({f"52{MX_10}", f"521{MX_10}"})
    assert phone_forms(f"521{MX_10}") == frozenset({f"521{MX_10}", f"52{MX_10}"})
    assert phone_forms(phone_key("+52 55 1234 5678") or "") & phone_forms(
        phone_key("5215512345678") or ""
    )


@pytest.mark.parametrize(
    "digits",
    [
        "34600111222",  # España
        "56911112222",  # Chile
        "5491112345678",  # Argentina con 9: fuera de alcance
        "541112345678",  # Argentina sin 9
        "14155550123",  # Estados Unidos
        "52551234567",  # 52 con 9 cifras: no es un móvil de México
        "52551234567890",  # 52 con 12 cifras
        "5215512345",  # 521 con 7 cifras
    ],
)
def test_other_numbers_have_only_themselves(digits: str) -> None:
    assert phone_forms(digits) == frozenset({digits})


def test_argentina_54_and_549_are_never_the_same() -> None:
    assert not phone_forms("541112345678") & phone_forms("5491112345678")


def test_two_different_numbers_never_share_a_form() -> None:
    pairs = [
        (f"52{MX_10}", "525512345679"),
        (f"521{MX_10}", "5215512345679"),
        (f"52{MX_10}", f"53{MX_10}"),
        ("56911112222", "56911112223"),
        (f"52{MX_10}", MX_10),  # sin el 52 no es el mismo número
    ]
    for a, b in pairs:
        assert not phone_forms(a) & phone_forms(b), (a, b)
