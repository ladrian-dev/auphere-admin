"""Spec 086 (8.3) — una sola lista de canales internos.

Qué canales son internos (hoy, el del probador: ``qa_playground``) lo decide el
servicio de la cuota, ``services/channel_quota.INTERNAL_PROVIDERS``. Cada módulo que
deja fuera esos canales lo importa de allí, y ninguno guarda su propia copia del
nombre: si la lista cambia en un sitio, cambia en todos.
"""

from __future__ import annotations

import ast
import importlib
import inspect

import pytest

from nexus_api.db.models import Channel
from nexus_api.db.models.channel import QA_PLAYGROUND_PROVIDER
from nexus_api.services import channel_quota

MODULES = (
    "nexus_api.services.agents",
    "nexus_api.api.console.agent_publish",
    "nexus_api.api.console.lite.usage",
    "nexus_api.services.agent_spec.review",
    "nexus_api.services.inbox_view",
    # Leía la copia de ``inbox_view`` para no cerrar solas las del probador.
    "nexus_api.services.inbox_lifecycle",
    "nexus_api.services.console_traffic",
    "nexus_api.api.console.channels",
    # El panel de operador: lo que cuenta de cada negocio deja fuera los mismos canales.
    "nexus_api.api.admin.usage_overview",
    "nexus_api.api.admin.tenants_health",
    "nexus_api.api.admin.channels_overview",
)


def _imports_the_list(tree: ast.AST) -> bool:
    """``from nexus_api.services.channel_quota import INTERNAL_PROVIDERS``, arriba o
    dentro de una función (``agent_spec.review`` importa dentro de ``load_input``)."""
    return any(
        isinstance(node, ast.ImportFrom)
        and node.module == channel_quota.__name__
        and any(alias.name == "INTERNAL_PROVIDERS" for alias in node.names)
        for node in ast.walk(tree)
    )


@pytest.mark.parametrize("name", MODULES)
def test_the_internal_channels_come_from_the_quota_service(name: str) -> None:
    module = importlib.import_module(name)
    tree = ast.parse(inspect.getsource(module))
    assert _imports_the_list(tree), f"{name} no usa channel_quota.INTERNAL_PROVIDERS"
    if hasattr(module, "INTERNAL_PROVIDERS"):
        assert module.INTERNAL_PROVIDERS is channel_quota.INTERNAL_PROVIDERS
    copies = [
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and node.value in channel_quota.INTERNAL_PROVIDERS
    ]
    assert not copies, f"{name} guarda su copia del canal interno (líneas {copies})"


def test_customer_traffic_is_everything_but_the_internal_channels() -> None:
    from nexus_api.services.console_traffic import customer_facing_channel

    assert customer_facing_channel().compare(
        Channel.provider.not_in(channel_quota.INTERNAL_PROVIDERS)
    )


def test_the_playground_channel_is_internal() -> None:
    """El nombre con el que se crea el canal del probador es uno de los internos."""
    assert QA_PLAYGROUND_PROVIDER in channel_quota.INTERNAL_PROVIDERS
