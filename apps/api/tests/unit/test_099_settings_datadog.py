"""La clave de Datadog en ``Settings`` (spec 099, criterio 10.1).

Llega por un secreto de ECS (``NEXUS_DATADOG_API_KEY``) y no se escribe nunca:
ni en ``repr`` ni en un log.
"""

from __future__ import annotations

import pytest
import structlog

from nexus_api.config import Settings
from nexus_api.core.log_pipeline import capture_rendered

FAKE_KEY = "0123456789abcdef0123456789abcdef"


def test_metrics_to_datadog_are_off_unless_asked(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NEXUS_DATADOG_METRICS", raising=False)
    monkeypatch.delenv("NEXUS_DATADOG_API_KEY", raising=False)
    settings = Settings()
    assert settings.datadog_metrics is False
    assert settings.datadog_api_key is None


def test_the_key_never_shows_in_repr_or_logs(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NEXUS_DATADOG_API_KEY", FAKE_KEY)
    monkeypatch.setenv("NEXUS_DATADOG_METRICS", "true")
    settings = Settings()
    assert settings.datadog_metrics is True
    assert settings.datadog_api_key is not None
    assert settings.datadog_api_key.get_secret_value() == FAKE_KEY
    assert FAKE_KEY not in repr(settings)
    with capture_rendered() as out:
        structlog.get_logger("t099").info("t099.settings", settings=settings.datadog_api_key)
    assert FAKE_KEY not in out.text
