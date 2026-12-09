"""Ninguna URL firmada ni credencial sale en un log (spec 099, criterio 2.2).

Las URL de los medios de Meta llevan su firma en la consulta (``oh``, ``oe``) y
abren el fichero del cliente final a quien las tenga; un error de ``httpx`` cita
la URL entera; una cadena de conexión lleva la contraseña. Los logs van a un
tercero (Datadog): la cadena deja el host y la ruta y quita el resto.
"""

from __future__ import annotations

import logging
import uuid

import structlog

from nexus_api.core.log_pipeline import capture_rendered

SECRETS = (
    "SIGNEDoh",
    "SIGNEDoe",
    "SIGNEDmid",
    "SIGNEDhash",
    "SIGNEDtoken",
    "SIGNEDpw",
    "SIGNEDtok",
)


def _raise_with_url() -> None:
    raise RuntimeError(
        "GET https://lookaside.fbsbx.com/whatsapp_business/attachments/"
        "?mid=SIGNEDmid&ext=1&hash=SIGNEDhash failed"
    )


def test_signed_urls_and_credentials_never_reach_a_log_line() -> None:
    log = structlog.get_logger("t099")
    with capture_rendered() as out:
        try:
            _raise_with_url()
        except RuntimeError as exc:
            log.warning(
                "media_fetch.failed",
                tenant_id=str(uuid.uuid4()),
                media_id="https://scontent.xx.fbcdn.net/v/t1/abc.jpg?oh=SIGNEDoh&oe=SIGNEDoe",
                error=exc,
            )
        log.info("db.connect", dsn="postgresql://nexus:SIGNEDpw@aurora.internal:5432/nexus")
        log.info("cache.connect", dsn="redis://:SIGNEDtok/en@valkey.internal:6379")
        logging.getLogger("httpx").warning(
            "HTTP Request: GET https://graph.facebook.com/v20.0/me?access_token=SIGNEDtoken"
        )
    for secret in SECRETS:
        assert secret not in out.text, secret
    by_event = {line["event"]: line for line in out.lines}
    assert by_event["media_fetch.failed"]["media_id"] == (
        "https://scontent.xx.fbcdn.net/v/t1/abc.jpg?…"
    )
    assert (
        "lookaside.fbsbx.com/whatsapp_business/attachments/?…"
        in (by_event["media_fetch.failed"]["error"]["message"])
    )
    assert by_event["db.connect"]["dsn"] == "postgresql://aurora.internal:5432/nexus"
    httpx_line = next(line for line in out.lines if line["event"].startswith("HTTP Request"))
    assert "graph.facebook.com/v20.0/me?…" in httpx_line["event"]


def test_text_without_a_url_is_left_alone() -> None:
    with capture_rendered() as out:
        structlog.get_logger("t099").info("t099.plain", note="precio? 20 € # sin enlace")
    assert out.lines[-1]["note"] == "precio? 20 € # sin enlace"
