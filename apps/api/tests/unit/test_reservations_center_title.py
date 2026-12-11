"""Spec 100, requisitos 2.2 a 2.4, 3.1 y 3.7: el título de un evento del centro y su huella."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from nexus_api.services.reservations.center_calendar import center_title, fingerprint


def _title(**kw: object) -> str:
    base: dict[str, object] = {
        "mode": "services",
        "status": "confirmed",
        "party_size": 1,
        "service_name": "Corte de pelo",
        "staff_name": "Marta",
        "customer_name": "Ana",
    }
    base.update(kw)
    return center_title(**base)  # type: ignore[arg-type]


def test_services_carries_service_client_and_professional() -> None:
    assert _title() == "Corte de pelo · Ana (con Marta)"


def test_services_without_a_client_name() -> None:
    assert _title(customer_name=None) == "Corte de pelo (con Marta)"
    assert _title(customer_name="   ") == "Corte de pelo (con Marta)"


def test_services_without_a_professional_says_only_the_service() -> None:
    assert _title(staff_name=None) == "Corte de pelo · Ana"


def test_capacity_carries_people_and_client() -> None:
    assert _title(mode="capacity", party_size=4) == "4 personas · Ana"
    assert _title(mode="capacity", party_size=1) == "1 persona · Ana"
    assert _title(mode="capacity", party_size=2, customer_name=None) == "2 personas"


def test_pending_starts_with_por_confirmar() -> None:
    assert _title(status="pending") == "Por confirmar · Corte de pelo · Ana (con Marta)"
    assert _title(mode="capacity", status="pending", party_size=3) == (
        "Por confirmar · 3 personas · Ana"
    )


def test_the_print_changes_with_title_time_or_calendar_and_only_then() -> None:
    start = datetime(2026, 12, 20, 10, tzinfo=UTC)
    end = start + timedelta(minutes=30)
    one = fingerprint("cal", start, end, "Corte · Ana (con Marta)")
    assert one == fingerprint("cal", start, end, "Corte · Ana (con Marta)")
    assert len(one) == 32
    assert one != fingerprint("cal", start, end, "Corte · Ana (con Lucía)")
    assert one != fingerprint("cal", start + timedelta(hours=1), end, "Corte · Ana (con Marta)")
    assert one != fingerprint("otro", start, end, "Corte · Ana (con Marta)")
    assert "Ana" not in one
