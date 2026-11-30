"""Los avisos de una rutina — spec 082, T036 y T037 (requisito 10).

La campana dice que hay algo que leer; el hilo lo enseña. Tres reglas:

1. una ejecución a medias o fallida **no se anuncia como hecha**: quien lee la
   campana decide si entra a mirar, y para eso tiene que poder fiarse;
2. el aviso lleva el nombre de la rutina, **nunca la respuesta** (C8) ni lo que
   nos costó (C9): el contenido del cliente vive en su hilo;
3. el enlace abre **esa** rutina, no la lista: un aviso que te deja buscando no
   es un aviso.
"""

from __future__ import annotations

from nexus_api.api.console.notifications import LINKS, link_for
from nexus_api.db.models.console_notification import NotificationKind
from nexus_api.services.email_notices import PARTNER_NOTICES

KINDS = ("schedule.run.done", "schedule.run.partial", "schedule.run.failed", "schedule.paused")


def test_the_four_kinds_exist_and_say_which_is_which() -> None:
    known = {k.value for k in NotificationKind}
    assert set(KINDS) <= known
    # Una parcial y una fallida son tipos distintos de «hecha», no la misma con
    # un matiz dentro: la campana las ordena y las cuenta por tipo.
    assert len({NotificationKind(k) for k in KINDS}) == 4


def test_each_one_links_to_its_own_thread() -> None:
    for kind in KINDS:
        assert "{schedule}" in LINKS[kind], kind
    link = link_for(
        "schedule.run.done",
        "flor-y-encanto",
        {"schedule_id": "5f1f0b12-1b1e-4c1a-9a4f-2a7a1f2d3c44", "schedule": "Altas de ayer"},
    )
    assert link == "/schedules/5f1f0b12-1b1e-4c1a-9a4f-2a7a1f2d3c44?client=flor-y-encanto"


def test_without_the_routine_the_link_falls_back_to_the_client() -> None:
    """Un aviso viejo o incompleto no deja un enlace roto: lleva a su cliente."""
    assert link_for("schedule.paused", "flor-y-encanto", {}) == "/clients/flor-y-encanto"


def test_the_email_copy_never_carries_the_answer() -> None:
    """Requisito 10.2 y C8: el correo avisa y enlaza. La respuesta se lee en la
    consola, que es de quien es."""
    for kind in KINDS:
        for lang in ("es", "en"):
            copy = PARTNER_NOTICES[kind][lang]
            text = f"{copy.heading} {copy.message}"
            assert "{schedule}" in copy.heading, kind
            assert "{answer}" not in text and "{cost}" not in text, kind
            assert "{schedule_id}" in copy.path and "{ref}" in copy.path, kind
