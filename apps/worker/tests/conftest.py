"""Worker unit fixtures."""

from __future__ import annotations

import json
import os
import uuid

import pytest

# Spec 047 (T023): a model call without its router task fails in the tests.
os.environ.setdefault("NEXUS_USAGE_REQUIRE_TASK", "1")
from nexus_api.core.llm_proxy import bind_llm_proxy_partner, reset_llm_proxy_partner


def pytest_addoption(parser: pytest.Parser) -> None:
    # Spec 102 (T041): los conjuntos que llaman a un modelo de verdad.
    parser.addoption(
        "--live",
        action="store_true",
        default=False,
        help="corre las pruebas con la marca evals, que llaman a un modelo de verdad",
    )


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "evals: llama a un modelo de verdad; solo con --live")


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Sin ``--live``, las pruebas ``evals`` no se recogen: ni cuestan ni se saltan en
    silencio, y la suite del worker (``verify.sh``, la tubería) sigue sin red."""
    if config.getoption("--live", default=False):
        return
    deselected = [item for item in items if item.get_closest_marker("evals")]
    if deselected:
        config.hook.pytest_deselected(items=deselected)
        items[:] = [item for item in items if not item.get_closest_marker("evals")]


TEST_PROXY_PARTNER = uuid.UUID("00000000-0000-0000-0000-00000000a001")
TEST_PROXY_BASE = "http://litellm.test.invalid"
TEST_PROXY_KEY = "sk-vk-test-a001"


@pytest.fixture
def litellm_proxy_partner(monkeypatch: pytest.MonkeyPatch) -> uuid.UUID:
    monkeypatch.setenv("LITELLM_PROXY_API_BASE", TEST_PROXY_BASE)
    monkeypatch.setenv(
        "LITELLM_PROXY_VIRTUAL_KEYS",
        json.dumps({str(TEST_PROXY_PARTNER): TEST_PROXY_KEY}),
    )
    token = bind_llm_proxy_partner(TEST_PROXY_PARTNER)
    try:
        yield TEST_PROXY_PARTNER
    finally:
        reset_llm_proxy_partner(token)
