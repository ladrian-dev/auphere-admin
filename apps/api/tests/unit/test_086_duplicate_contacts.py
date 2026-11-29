"""Spec 086 (5.6, T049) — contar los contactos duplicados, sin tocar nada.

BE-2 dejó contactos repetidos: una cita creada a mano con el teléfono de alguien que
ya escribía. Luis decidió contarlos y dejarlos (2026-11-29). Un grupo son dos o más
contactos de un mismo cliente con el mismo teléfono, también en sus formas (México,
``52``/``521``). La cuenta es pura: recibe las filas y no escribe nada.
"""

from __future__ import annotations

import uuid

from nexus_api.services.contacts.duplicates import duplicate_groups, phone_of_row


def _id() -> uuid.UUID:
    return uuid.uuid4()


def test_the_phone_of_a_row_is_its_phone_or_an_identifier_shaped_like_one() -> None:
    assert phone_of_row(phone="34600111222", identifier="CC.abc") == "34600111222"
    assert phone_of_row(phone=None, identifier="+34600111222") == "34600111222"
    assert phone_of_row(phone=None, identifier="34600111222") == "34600111222"
    # Un BSUID no es un teléfono.
    assert phone_of_row(phone=None, identifier="CC.1234567890") is None
    assert phone_of_row(phone=None, identifier="ana") is None


def test_two_contacts_with_the_same_phone_are_one_group() -> None:
    a, b, c = _id(), _id(), _id()
    rows = [
        (a, "34600111222", "CC.x"),  # WhatsApp con BSUID, teléfono guardado aparte
        (b, None, "34600111222"),  # creado desde la agenda
        (c, None, "34600999888"),  # otra persona
    ]
    groups = duplicate_groups(rows)
    assert list(groups.values()) == [[a, b]]


def test_the_forms_of_a_mexican_mobile_are_the_same_group() -> None:
    a, b = _id(), _id()
    groups = duplicate_groups([(a, None, "525512345678"), (b, None, "5215512345678")])
    assert list(groups.values()) == [[a, b]]


def test_nobody_alone_is_a_group_and_rows_without_phone_never_group() -> None:
    a, b, c = _id(), _id(), _id()
    groups = duplicate_groups([(a, None, "34600111222"), (b, None, "CC.y"), (c, None, "CC.y2")])
    assert groups == {}


def test_two_numbers_that_are_not_forms_of_each_other_never_group() -> None:
    a, b = _id(), _id()
    # Mismas últimas 10 cifras, distinto país: no es la misma persona.
    groups = duplicate_groups([(a, None, "525512345678"), (b, None, "345512345678")])
    assert groups == {}
