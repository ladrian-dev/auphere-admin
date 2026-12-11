"""Meta WhatsApp Cloud API webhook payload parser.

Meta delivers all WhatsApp events under a single envelope::

    {
      "object": "whatsapp_business_account",
      "entry": [
        {
          "id": "<WABA_ID>",
          "changes": [
            {"field": "messages", "value": {...}},
            {"field": "message_template_status_update", "value": {...}}
          ]
        }
      ]
    }

The value shape inside ``changes[].value`` depends on ``field``:

- ``messages`` — inbound customer message OR outbound status callback.
  Inbound payloads have ``messages[]``; status updates have ``statuses[]``.
- ``message_template_status_update`` — Meta template approval state changes.
- ``account_update`` / ``account_alerts`` — quality rating, restrictions.
- ``phone_number_quality_update`` — per-number quality changes.

This module:

1. Walks ``entry[].changes[]`` and translates each relevant value into the
   canonical :class:`nexus_channels.base.InboundMessage` (or a
   :class:`StatusUpdate` / :class:`TemplateStatusUpdate` dataclass).
2. Exposes ``extract_business_phone`` for the webhook route to resolve the
   tenant *before* normalising the rest (cheaper than parsing the full
   payload to discover the receiver phone).

Both snake_case and camelCase keys are accepted at the leaves where Meta
has been seen to drift (the envelope itself is stable).
"""

from __future__ import annotations

import math
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from nexus_channels.base import (
    InboundMessage,
    InboundMessageKind,
    InteractiveReply,
    LocationPayload,
    MediaReference,
    ReactionPayload,
)
from nexus_channels.message_kinds import unsupported_details
from nexus_channels.whatsapp_meta.phone import to_e164

INBOUND_OBJECT = "whatsapp_business_account"


# ── status / template — emitted as plain dataclasses (no Pydantic dep here) ─


@dataclass(slots=True, frozen=True)
class StatusUpdate:
    """An outbound message status transition.

    Canonical webhook-parsing surface so the webhook layer can normalise
    both providers behind a single switch.
    """

    wamid: str
    recipient: str
    status: str  # "sent" | "delivered" | "read" | "failed" | "deleted"
    timestamp: datetime
    waba_id: str
    phone_number_id: str
    conversation_id: str | None = None
    pricing_category: str | None = None
    pricing_model: str | None = None
    # Spec 050: BSUID of the recipient (always sent by Meta) and the 2025-2026
    # per-message pricing fields.
    recipient_user_id: str | None = None
    pricing_billable: bool | None = None
    pricing_type: str | None = None
    error_code: int | None = None
    error_title: str | None = None
    error_message: str | None = None


@dataclass(slots=True, frozen=True)
class TemplateStatusUpdate:
    """Meta template approval-state transition."""

    waba_id: str
    template_id: str
    template_name: str
    language: str
    new_status: str  # APPROVED | PENDING | REJECTED | FLAGGED | PAUSED | DISABLED
    reason: str | None = None
    timestamp: datetime | None = None


@dataclass(slots=True, frozen=True)
class IdentityChange:
    """A ``system`` message: the person changed number or Meta rotated their
    BSUID (spec 050). Updates the customer; never starts an agent turn."""

    kind: str  # "user_changed_number" | "user_changed_user_id"
    business_phone: str | None
    user_id: str | None
    previous_user_id: str | None
    new_phone: str | None
    provider_message_id: str


@dataclass(slots=True, frozen=True)
class Element:
    """One element of a webhook batch, as a self-contained envelope.

    Meta batches several messages, statuses or echoes per ``change``. The
    route dispatches one envelope per element so every handler sees exactly
    one item and nothing past the first is lost (spec 050, D1).
    """

    field: str
    payload: dict[str, Any]


# ── Coexistence-only webhook fields ────────────────────────────────────────


@dataclass(slots=True, frozen=True)
class MessageEcho:
    """Echo of a message sent from the tenant's WhatsApp Business mobile
    app (Coexistence only).

    Emitted by the ``smb_message_echoes`` webhook field. The runtime
    deduplicates by ``provider_message_id`` and tags the message as
    ``origin="mobile"`` so the operator UI can distinguish app-sent from
    API-sent traffic. The shape mirrors :class:`InboundMessage` but
    intentionally lives as its own type — echo handling is fundamentally
    different from inbound routing (no agent invocation, no service-window
    update).
    """

    waba_id: str
    phone_number_id: str
    provider_message_id: str
    sender_identifier: str  # the business phone (the tenant)
    recipient_identifier: str  # the customer who received the echo
    text: str | None
    received_at: datetime


@dataclass(slots=True, frozen=True)
class AppStateSync:
    """Snapshot of contacts/state from the tenant's mobile app
    (Coexistence only — ``smb_app_state_sync``).

    Triggered after onboarding and after each ``POST /smb_app_data`` with
    ``sync_type=smb_app_state_sync``. The payload carries a list of
    contacts the runtime persists into the tenant's address book for
    operator-side lookup. The first sync after onboarding can take up to
    six hours (Meta's documented batch ceiling).
    """

    waba_id: str
    phone_number_id: str
    contact_count: int
    has_more: bool


@dataclass(slots=True, frozen=True)
class HistorySync:
    """Backfilled message history from the tenant's mobile app
    (Coexistence only — ``history``).

    Up to six months of 1:1 chats are synced after onboarding, segmented
    across multiple ``history`` webhooks. Multimedia is NOT backfilled —
    only message bodies, timestamps, and the customer phone. The runtime
    persists these as ``InboundMessage`` rows with ``origin="history"`` so
    the operator UI can show them in the conversation thread without
    confusing them with live traffic. ``error_code`` 2593109 means the
    business opted out of sharing history at the consent prompt.
    """

    waba_id: str
    phone_number_id: str
    message_count: int
    error_code: int | None = None


# ── extract_business_phone ──────────────────────────────────────────────────


def extract_business_phone(payload: dict[str, Any]) -> str | None:
    """Pull the business phone (E.164) used as the channel identifier.

    Walks the envelope until it finds a ``value.metadata.display_phone_number``
    or, failing that, a ``value.statuses[].recipient_id`` (status callbacks
    don't carry display_phone but they do carry the same value via metadata).

    Returns ``None`` for non-WhatsApp payloads or webhook handshake events.
    """
    if payload.get("object") != INBOUND_OBJECT:
        return None
    for entry in payload.get("entry") or []:
        if not isinstance(entry, dict):
            continue
        for change in entry.get("changes") or []:
            if not isinstance(change, dict):
                continue
            value = change.get("value") or {}
            if not isinstance(value, dict):
                continue
            metadata = value.get("metadata") or {}
            if isinstance(metadata, dict):
                phone = metadata.get("display_phone_number")
                if isinstance(phone, str) and phone:
                    return _to_e164(phone)
    return None


def extract_waba_id(payload: dict[str, Any]) -> str | None:
    """Pull the first ``entry[].id`` — the WABA the event belongs to."""
    if payload.get("object") != INBOUND_OBJECT:
        return None
    for entry in payload.get("entry") or []:
        if isinstance(entry, dict):
            wid = entry.get("id")
            if isinstance(wid, str) and wid:
                return wid
    return None


def extract_phone_number_id(payload: dict[str, Any]) -> str | None:
    """Pull ``value.metadata.phone_number_id`` — the PN the event belongs to."""
    for entry in payload.get("entry") or []:
        if not isinstance(entry, dict):
            continue
        for change in entry.get("changes") or []:
            if not isinstance(change, dict):
                continue
            value = change.get("value") or {}
            metadata = value.get("metadata") if isinstance(value, dict) else None
            if isinstance(metadata, dict):
                pnid = metadata.get("phone_number_id")
                if isinstance(pnid, str) and pnid:
                    return pnid
    return None


#: Only words that cannot mean anything else. «Cancelar», «cancela» and
#: «salir» were here: a customer answering a booking reminder with «Cancelar»
#: was opted out of marketing and the agent never saw it (QA 2026-10-30,
#: INC-19). Those go to the agent, which handles both intents.
_OPT_OUT_KEYWORDS: frozenset[str] = frozenset(
    {
        "stop",
        "unsubscribe",
        "baja",
        "darme de baja",
        "no quiero más mensajes",
    }
)


def is_opt_out_text(body: str | None) -> tuple[bool, str | None]:
    """Return ``(matched, keyword)`` if ``body`` is an opt-out request.

    Match policy: exact equality on trimmed/lowercased body OR keyword
    surrounded only by whitespace/punctuation. Conservative on purpose —
    a "no me molesten más" inside a paragraph is the LLM's job, not the
    webhook's.
    """
    if not body:
        return False, None
    normalised = body.strip().lower().rstrip(".!?,")
    if normalised in _OPT_OUT_KEYWORDS:
        return True, normalised
    # Single-token messages where the token alone is the keyword.
    tokens = normalised.split()
    if len(tokens) == 1 and tokens[0] in _OPT_OUT_KEYWORDS:
        return True, tokens[0]
    return False, None


# ── batches ─────────────────────────────────────────────────────────────────

#: List keys inside ``value`` that hold one element each, per field.
_ELEMENT_LISTS: dict[str, tuple[str, ...]] = {
    "messages": ("messages", "statuses"),
    "smb_message_echoes": ("message_echoes", "messages"),
}


def split_into_elements(payload: dict[str, Any]) -> Iterator[Element]:
    """Yield one envelope per element of the batch.

    For ``messages`` and ``smb_message_echoes`` each message or status gets
    its own envelope, keeping ``metadata`` and ``contacts`` so the handler
    can resolve the business and name the person. Every other field is one
    element per ``change``, passed through whole.
    """
    obj = payload.get("object")
    for entry in payload.get("entry") or []:
        if not isinstance(entry, dict):
            continue
        for change in entry.get("changes") or []:
            if not isinstance(change, dict):
                continue
            field = str(change.get("field") or "")
            value = _dict(change.get("value"))
            lists = [k for k in _ELEMENT_LISTS.get(field, ()) if isinstance(value.get(k), list)]
            if not lists:
                yield Element(field, _envelope(obj, entry, field, value))
                continue
            for key in lists:
                for item in value[key]:
                    if not isinstance(item, dict):
                        continue
                    single = {k: v for k, v in value.items() if k not in _ELEMENT_LISTS[field]}
                    single[key] = [item]
                    yield Element(field, _envelope(obj, entry, field, single))
            # A batch-level ``errors[]`` (rate limit, …) travels on its own.
            if isinstance(value.get("errors"), list) and value["errors"]:
                yield Element(field, _envelope(obj, entry, field, {"errors": value["errors"]}))


def _envelope(obj: Any, entry: dict[str, Any], field: str, value: dict[str, Any]) -> dict[str, Any]:
    return {
        "object": obj,
        "entry": [{"id": entry.get("id"), "changes": [{"field": field, "value": value}]}],
    }


# ── parse_inbound ───────────────────────────────────────────────────────────


def parse_inbound(payload: dict[str, Any]) -> InboundMessage | None:
    """Return the first inbound message in the payload, or ``None``.

    Meta batches multiple events in a single webhook. Phase 1 processes one
    message at a time — if a batch carries
    multiple, the webhook route must enumerate ``iter_inbound_messages``
    explicitly. For 99% of traffic batches contain one event.

    Returns ``None`` for envelopes that carry only status callbacks or
    template updates — those have their own parsers below.
    """
    for parsed in iter_inbound_messages(payload):
        return parsed
    return None


def iter_inbound_messages(payload: dict[str, Any]) -> Iterator[InboundMessage]:
    """Generator over every inbound ``messages[]`` entry in the envelope."""
    if payload.get("object") != INBOUND_OBJECT:
        return
    for entry in payload.get("entry") or []:
        if not isinstance(entry, dict):
            continue
        waba_id = entry.get("id")
        if not isinstance(waba_id, str):
            continue
        for change in entry.get("changes") or []:
            if not isinstance(change, dict):
                continue
            if change.get("field") != "messages":
                continue
            value = change.get("value") or {}
            if not isinstance(value, dict):
                continue
            metadata = value.get("metadata") or {}
            business_phone = (
                _to_e164(metadata.get("display_phone_number"))
                if isinstance(metadata, dict)
                else None
            )
            contacts = value.get("contacts") or []
            for message in value.get("messages") or []:
                if not isinstance(message, dict) or message.get("type") == "system":
                    continue
                contact = _contact_for(contacts, message)
                inbound = _build_inbound(
                    message=message,
                    business_phone=business_phone,
                    contact_name=_contact_name(contact) or _first_contact_name(contacts),
                    contact=contact,
                )
                if inbound is not None:
                    yield inbound


def iter_identity_changes(payload: dict[str, Any]) -> Iterator[IdentityChange]:
    """``system`` messages: number changes and BSUID rotations (spec 050)."""
    if payload.get("object") != INBOUND_OBJECT:
        return
    for entry in payload.get("entry") or []:
        if not isinstance(entry, dict):
            continue
        for change in entry.get("changes") or []:
            if not isinstance(change, dict) or change.get("field") != "messages":
                continue
            value = _dict(change.get("value"))
            metadata = _dict(value.get("metadata"))
            business_phone = _to_e164(metadata.get("display_phone_number"))
            for message in value.get("messages") or []:
                if not isinstance(message, dict) or message.get("type") != "system":
                    continue
                system = _dict(message.get("system"))
                kind = system.get("type")
                if kind not in {"user_changed_number", "user_changed_user_id"}:
                    continue
                yield IdentityChange(
                    kind=str(kind),
                    business_phone=business_phone,
                    user_id=_str(system.get("user_id")),
                    previous_user_id=_str(system.get("previous_user_id")),
                    new_phone=_digits(system.get("wa_id")),
                    provider_message_id=str(message.get("id") or ""),
                )


def parse_status_callback(payload: dict[str, Any]) -> StatusUpdate | None:
    """Return the first ``statuses[]`` entry as a :class:`StatusUpdate`.

    The route hands it one-status envelopes (``split_into_elements``)."""
    for status in iter_status_callbacks(payload):
        return status
    return None


def iter_status_callbacks(payload: dict[str, Any]) -> Iterator[StatusUpdate]:
    """Every ``statuses[]`` entry of the envelope."""
    for entry in payload.get("entry") or []:
        if not isinstance(entry, dict):
            continue
        waba_id = entry.get("id")
        for change in entry.get("changes") or []:
            if not isinstance(change, dict):
                continue
            if change.get("field") != "messages":
                continue
            value = change.get("value") or {}
            metadata = value.get("metadata") or {} if isinstance(value, dict) else {}
            pnid = metadata.get("phone_number_id") if isinstance(metadata, dict) else None
            for status in value.get("statuses") or []:
                if not isinstance(status, dict):
                    continue
                yield _build_status(status, waba_id=waba_id or "", pnid=pnid or "")


def parse_message_echo(payload: dict[str, Any]) -> MessageEcho | None:
    """First ``smb_message_echoes`` event in the envelope, if any.

    Coexistence-only. ``messages[0]`` carries the same shape as a normal
    inbound (id, from, to, text) but ``from`` is the business itself and
    ``to`` is the customer — the opposite direction of a regular inbound.
    """
    for entry in payload.get("entry") or []:
        if not isinstance(entry, dict):
            continue
        waba_id = entry.get("id") or ""
        for change in entry.get("changes") or []:
            if not isinstance(change, dict):
                continue
            if change.get("field") != "smb_message_echoes":
                continue
            value = change.get("value") or {}
            if not isinstance(value, dict):
                continue
            metadata = value.get("metadata") or {}
            pnid = metadata.get("phone_number_id") if isinstance(metadata, dict) else None
            for msg in value.get("messages") or []:
                if not isinstance(msg, dict):
                    continue
                msg_id = msg.get("id")
                sender = msg.get("from")
                recipient = msg.get("to") or msg.get("recipient_id")
                ts_raw = msg.get("timestamp")
                if not (isinstance(msg_id, str) and isinstance(sender, str)):
                    continue
                try:
                    ts = datetime.fromtimestamp(int(ts_raw or 0), tz=UTC)
                except (TypeError, ValueError):
                    ts = datetime.now(tz=UTC)
                body = msg.get("text")
                text = body.get("body") if isinstance(body, dict) else None
                return MessageEcho(
                    waba_id=str(waba_id),
                    phone_number_id=str(pnid or ""),
                    provider_message_id=msg_id,
                    sender_identifier=sender,
                    recipient_identifier=str(recipient or ""),
                    text=text if isinstance(text, str) else None,
                    received_at=ts,
                )
    return None


def parse_app_state_sync(payload: dict[str, Any]) -> AppStateSync | None:
    """First ``smb_app_state_sync`` event in the envelope, if any."""
    for entry in payload.get("entry") or []:
        if not isinstance(entry, dict):
            continue
        waba_id = entry.get("id") or ""
        for change in entry.get("changes") or []:
            if not isinstance(change, dict):
                continue
            if change.get("field") != "smb_app_state_sync":
                continue
            value = change.get("value") or {}
            if not isinstance(value, dict):
                continue
            metadata = value.get("metadata") or {}
            pnid = metadata.get("phone_number_id") if isinstance(metadata, dict) else None
            contacts = value.get("contacts") or []
            return AppStateSync(
                waba_id=str(waba_id),
                phone_number_id=str(pnid or ""),
                contact_count=len(contacts) if isinstance(contacts, list) else 0,
                has_more=bool(value.get("has_more", False)),
            )
    return None


def parse_history_sync(payload: dict[str, Any]) -> HistorySync | None:
    """First ``history`` event in the envelope, if any.

    Meta batches multiple chat threads per webhook. The ``messages`` array
    inside each thread is what we'd ultimately persist, but this parser
    only reports the summary — the per-message extraction lives in the
    history-import worker (not on the webhook hot path).
    """
    for entry in payload.get("entry") or []:
        if not isinstance(entry, dict):
            continue
        waba_id = entry.get("id") or ""
        for change in entry.get("changes") or []:
            if not isinstance(change, dict):
                continue
            if change.get("field") != "history":
                continue
            value = change.get("value") or {}
            if not isinstance(value, dict):
                continue
            metadata = value.get("metadata") or {}
            pnid = metadata.get("phone_number_id") if isinstance(metadata, dict) else None
            history_threads = value.get("history") or []
            message_count = 0
            if isinstance(history_threads, list):
                for thread in history_threads:
                    if isinstance(thread, dict):
                        msgs = thread.get("messages") or []
                        if isinstance(msgs, list):
                            message_count += len(msgs)
            err_code = value.get("error_code")
            return HistorySync(
                waba_id=str(waba_id),
                phone_number_id=str(pnid or ""),
                message_count=message_count,
                error_code=err_code if isinstance(err_code, int) else None,
            )
    return None


def parse_template_status(payload: dict[str, Any]) -> TemplateStatusUpdate | None:
    """Return a template approval transition, if present."""
    for entry in payload.get("entry") or []:
        if not isinstance(entry, dict):
            continue
        waba_id = entry.get("id") or ""
        for change in entry.get("changes") or []:
            if not isinstance(change, dict):
                continue
            if change.get("field") != "message_template_status_update":
                continue
            value = change.get("value") or {}
            if not isinstance(value, dict):
                continue
            tid = value.get("message_template_id") or value.get("template_id") or ""
            name = value.get("message_template_name") or value.get("name") or ""
            lang = value.get("message_template_language") or value.get("language") or ""
            new_status = value.get("event") or value.get("new_status") or ""
            reason = value.get("reason") if isinstance(value.get("reason"), str) else None
            return TemplateStatusUpdate(
                waba_id=str(waba_id),
                template_id=str(tid),
                template_name=str(name),
                language=str(lang),
                new_status=str(new_status),
                reason=reason,
                timestamp=None,
            )
    return None


# ── internal: message → InboundMessage ──────────────────────────────────────


def _build_inbound(
    *,
    message: dict[str, Any],
    business_phone: str | None,
    contact_name: str | None,
    contact: dict[str, Any] | None = None,
) -> InboundMessage | None:
    raw_type = message.get("type")
    if not isinstance(raw_type, str):
        return None
    msg_id = message.get("id")
    # Spec 050: ``from`` (phone) is optional since 2026 — a person with a
    # username may arrive with only ``from_user_id`` (BSUID). The phone stays
    # the key when present, so nothing that exists today changes.
    phone = _digits(message.get("from")) or _digits((contact or {}).get("wa_id"))
    bsuid = _str(message.get("from_user_id")) or _str((contact or {}).get("user_id"))
    sender = phone or bsuid
    ts_raw = message.get("timestamp")
    if not (isinstance(msg_id, str) and sender and ts_raw is not None):
        return None
    try:
        received_at = datetime.fromtimestamp(int(ts_raw), tz=UTC)
    except (TypeError, ValueError):
        received_at = datetime.now(tz=UTC)

    context_id: str | None = None
    context = message.get("context")
    if isinstance(context, dict):
        cid = context.get("id") or context.get("message_id")
        if isinstance(cid, str):
            context_id = cid

    kind, fields = _normalise_body(raw_type, message)
    if kind is None:
        # Unknown type — surface as UNSUPPORTED so the agent can degrade.
        kind = InboundMessageKind.UNSUPPORTED
        fields = {}
    if kind is InboundMessageKind.UNSUPPORTED and "details" not in fields:
        # Spec 102 (1.4): lo que no se puede leer guarda qué era.
        fields["details"] = unsupported_details(raw_type, None, message)

    profile = _dict((contact or {}).get("profile"))
    referral = message.get("referral") if isinstance(message.get("referral"), dict) else None
    errors = _list(message.get("errors"))
    return InboundMessage(
        kind=kind,
        provider="meta",
        provider_message_id=msg_id,
        provider_identifier=business_phone or "",
        sender_identifier=sender,
        sender_name=contact_name,
        sender_phone=phone,
        sender_bsuid=bsuid,
        username=_str(profile.get("username")),
        referral=dict(referral) if referral else None,
        error_codes=[
            e["code"] for e in errors if isinstance(e, dict) and isinstance(e.get("code"), int)
        ],
        text=fields.get("text"),
        interactive=fields.get("interactive"),
        media=fields.get("media"),
        location=fields.get("location"),
        reaction=fields.get("reaction"),
        context_message_id=context_id,
        raw_event_type=raw_type,
        details=fields.get("details"),
        received_at=received_at,
    )


def _normalise_body(
    raw_type: str,
    message: dict[str, Any],
) -> tuple[InboundMessageKind | None, dict[str, Any]]:
    if raw_type == "text":
        body = message.get("text") or {}
        return InboundMessageKind.TEXT, {
            "text": body.get("body") if isinstance(body, dict) else None
        }

    if raw_type == "order":
        # Native WhatsApp cart: the customer added catalog products and sent
        # their cart. Surface it as TEXT so the agent confirms and sends the
        # payment link via build_checkout_link (the agent is read-only on
        # orders; the order is created by the web checkout, not create_order).
        # ``product_retailer_id`` is the store product id (catalog synced
        # from WooCommerce).
        order = message.get("order")
        if not isinstance(order, dict):
            return InboundMessageKind.UNSUPPORTED, {}
        lines: list[str] = []
        items: list[dict[str, Any]] = []
        for it in order.get("product_items") or []:
            if not isinstance(it, dict):
                continue
            rid = str(it.get("product_retailer_id") or "").strip()
            if not rid:
                continue
            qty = it.get("quantity")
            price = it.get("item_price")
            cur = it.get("currency") or ""
            lines.append(f"- product_id={rid} x{qty} (precio unit {price} {cur})")
            items.append(
                {
                    "product_id": rid,
                    "quantity": qty if isinstance(qty, int) else _int_or_none(qty),
                    "price": None if price is None else str(price),
                    "currency": _str(cur),
                }
            )
        if not lines:
            return InboundMessageKind.UNSUPPORTED, {}
        text = (
            "[PEDIDO_WHATSAPP] El cliente armó un carrito desde el catálogo de "
            "WhatsApp y lo envió. Cada product_id es el id de producto de la "
            "tienda. Resume con los nombres reales, confirma, y al confirmar "
            "genera el link de pago con build_checkout_link:\n" + "\n".join(lines)
        )
        note = order.get("text")
        if isinstance(note, str) and note.strip():
            text += f"\nNota del cliente: {note.strip()}"
        # Spec 102: el tipo es ``order``; el modelo sigue leyendo el mismo texto.
        return InboundMessageKind.ORDER, {
            "text": text,
            "details": {"catalog_id": _str(order.get("catalog_id")), "items": items},
        }

    if raw_type == "interactive":
        inter = message.get("interactive") or {}
        if not isinstance(inter, dict):
            return InboundMessageKind.UNSUPPORTED, {}
        sub_type = inter.get("type")
        if sub_type == "button_reply":
            br = inter.get("button_reply") or {}
            reply = InteractiveReply(
                kind="button",
                payload_id=str(br.get("id") or ""),
                title=br.get("title"),
                description=None,
            )
            return InboundMessageKind.INTERACTIVE, {
                "interactive": reply,
                "details": reply_details(reply.payload_id, reply.title, "button"),
            }
        if sub_type == "list_reply":
            lr = inter.get("list_reply") or {}
            reply = InteractiveReply(
                kind="list",
                payload_id=str(lr.get("id") or ""),
                title=lr.get("title"),
                description=lr.get("description"),
            )
            return InboundMessageKind.INTERACTIVE, {
                "interactive": reply,
                "details": reply_details(reply.payload_id, reply.title, "list"),
            }
        return InboundMessageKind.UNSUPPORTED, {}

    if raw_type in {"image", "video", "audio", "document", "sticker"}:
        media = message.get(raw_type) or {}
        if not isinstance(media, dict):
            return InboundMessageKind.UNSUPPORTED, {}
        kind_map = {
            "image": InboundMessageKind.IMAGE,
            "video": InboundMessageKind.VIDEO,
            "audio": InboundMessageKind.AUDIO,
            "document": InboundMessageKind.DOCUMENT,
            "sticker": InboundMessageKind.STICKER,
        }
        return kind_map[raw_type], {
            "media": MediaReference(
                provider_media_id=str(media.get("id") or ""),
                mime_type=media.get("mime_type"),
                sha256=media.get("sha256"),
                caption=media.get("caption"),
                filename=media.get("filename"),
                voice=bool(media.get("voice", False)) if raw_type == "audio" else False,
            )
        }

    if raw_type == "location":
        loc = message.get("location") or {}
        if not isinstance(loc, dict):
            return InboundMessageKind.UNSUPPORTED, {}
        lat = _coordinate(loc.get("latitude"), 90.0)
        lon = _coordinate(loc.get("longitude"), 180.0)
        if lat is None or lon is None:
            # Spec 102 (1.4): sin coordenadas en rango no hay ubicación.
            return InboundMessageKind.UNSUPPORTED, {
                "details": unsupported_details("location", None, message)
            }
        name, address = _str(loc.get("name")), _str(loc.get("address"))
        return InboundMessageKind.LOCATION, {
            "location": LocationPayload(latitude=lat, longitude=lon, name=name, address=address),
            "details": {"lat": lat, "lon": lon, "name": name, "address": address},
        }

    if raw_type == "reaction":
        react = message.get("reaction") or {}
        if not isinstance(react, dict):
            return InboundMessageKind.UNSUPPORTED, {}
        return InboundMessageKind.REACTION, {
            "reaction": ReactionPayload(
                target_message_id=str(react.get("message_id") or ""),
                emoji=str(react.get("emoji") or ""),
            ),
            # Spec 102 (3.2): solo el modo del silencio encendido abre turno.
            "details": {"opens_turn": False},
        }

    if raw_type == "contacts":
        # Spec 050: the agent reads the cards — name and phones as text.
        return InboundMessageKind.CONTACTS, {
            "text": _contacts_text(message.get("contacts")),
            "details": {"contacts": _contacts_details(message.get("contacts"))},
        }

    if raw_type == "button":
        # A quick-reply button of a template. ``context.id`` is the template
        # message, already captured by the caller.
        button = _dict(message.get("button"))
        payload_id = _str(button.get("payload")) or _str(button.get("text"))
        if payload_id:
            reply = InteractiveReply(
                kind="template_button",
                payload_id=payload_id[:255],
                title=_str(button.get("text")),
            )
            return InboundMessageKind.INTERACTIVE, {
                "interactive": reply,
                "details": reply_details(reply.payload_id, reply.title, "template_button"),
            }
        return None, {}

    if raw_type == "unsupported":
        # Spec 102 (2.1a): cuando un cliente edita, Meta manda ``unsupported``
        # con ``type=edit``, sin el mensaje original ni el texto nuevo. Cualquier
        # otro subtipo (también un posible borrado) se guarda tal cual, hasta
        # que se capture uno real (T001).
        subtype = _str(_dict(message.get("unsupported")).get("type"))
        if subtype == "edit":
            return InboundMessageKind.EDIT, {
                "details": {"target_provider_id": None, "has_target": False}
            }
        return InboundMessageKind.UNSUPPORTED, {
            "details": unsupported_details(raw_type, subtype, message)
        }

    return None, {}


def reply_details(reply_id: str, title: str | None, source: str) -> dict[str, Any]:
    """Spec 102: la opción que eligió el cliente (``interactive_reply``)."""
    return {"reply_id": reply_id, "title": title, "source": source}


def _coordinate(value: Any, bound: float) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) and -bound <= number <= bound else None


def _int_or_none(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


#: Spec 102: tope de tarjetas y de teléfonos por tarjeta que se guardan.
_MAX_CONTACTS = 10
_MAX_PHONES = 5


def _contacts_details(cards: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for card in cards if isinstance(cards, list) else []:
        if not isinstance(card, dict):
            continue
        name = _dict(card.get("name"))
        label = _str(name.get("formatted_name")) or _str(name.get("first_name"))
        phones = [
            _str(p.get("phone")) or _str(p.get("wa_id"))
            for p in card.get("phones") or []
            if isinstance(p, dict)
        ]
        out.append({"name": label, "phones": [p for p in phones if p][:_MAX_PHONES]})
        if len(out) == _MAX_CONTACTS:
            break
    return out


def _build_status(
    status: dict[str, Any],
    *,
    waba_id: str,
    pnid: str,
) -> StatusUpdate:
    pricing = status.get("pricing") or {}
    if not isinstance(pricing, dict):
        pricing = {}
    conversation = status.get("conversation") or {}
    if not isinstance(conversation, dict):
        conversation = {}
    errors = status.get("errors") or []
    err = errors[0] if errors and isinstance(errors[0], dict) else {}
    try:
        ts = datetime.fromtimestamp(int(status.get("timestamp") or 0), tz=UTC)
    except (TypeError, ValueError):
        ts = datetime.now(tz=UTC)
    return StatusUpdate(
        wamid=str(status.get("id") or ""),
        recipient=str(status.get("recipient_id") or ""),
        status=str(status.get("status") or ""),
        timestamp=ts,
        waba_id=waba_id,
        phone_number_id=pnid,
        conversation_id=conversation.get("id") if isinstance(conversation.get("id"), str) else None,
        pricing_category=(
            pricing.get("category") if isinstance(pricing.get("category"), str) else None
        ),
        pricing_model=(
            pricing.get("pricing_model") if isinstance(pricing.get("pricing_model"), str) else None
        ),
        recipient_user_id=_str(status.get("recipient_user_id")),
        pricing_billable=(
            pricing.get("billable") if isinstance(pricing.get("billable"), bool) else None
        ),
        pricing_type=_str(pricing.get("type")),
        error_code=err.get("code") if isinstance(err.get("code"), int) else None,
        error_title=err.get("title") if isinstance(err.get("title"), str) else None,
        error_message=err.get("message") if isinstance(err.get("message"), str) else None,
    )


# ── small helpers ───────────────────────────────────────────────────────────


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _str(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


def _digits(value: Any) -> str | None:
    """Meta's phone as digits (no ``+``), the shape ``customers.identifier``
    has always had."""
    if not isinstance(value, str):
        return None
    digits = "".join(ch for ch in value if ch.isdigit())
    return digits or None


def _contact_for(contacts: list[Any], message: dict[str, Any]) -> dict[str, Any] | None:
    """The ``contacts[]`` entry of this message's sender: by BSUID, then by
    phone, then the only one there is."""
    entries = [c for c in contacts if isinstance(c, dict)]
    bsuid, phone = message.get("from_user_id"), message.get("from")
    for c in entries:
        if bsuid and c.get("user_id") == bsuid:
            return c
    for c in entries:
        if phone and c.get("wa_id") == phone:
            return c
    return entries[0] if len(entries) == 1 else None


def _contact_name(contact: dict[str, Any] | None) -> str | None:
    profile = (contact or {}).get("profile")
    if isinstance(profile, dict):
        return _str(profile.get("name"))
    return None


def _contacts_text(cards: Any) -> str | None:
    lines = []
    for card in cards if isinstance(cards, list) else []:
        if not isinstance(card, dict):
            continue
        name = _dict(card.get("name"))
        label = _str(name.get("formatted_name")) or _str(name.get("first_name")) or "?"
        phones = [
            _str(p.get("phone")) or _str(p.get("wa_id"))
            for p in card.get("phones") or []
            if isinstance(p, dict)
        ]
        lines.append(" · ".join([label, *[p for p in phones if p]]))
    return "\n".join(lines) or None


def _first_contact_name(contacts: list[Any]) -> str | None:
    if not contacts:
        return None
    first = contacts[0]
    if not isinstance(first, dict):
        return None
    profile = first.get("profile")
    if isinstance(profile, dict):
        name = profile.get("name")
        if isinstance(name, str) and name:
            return name
    return None


def _to_e164(phone: Any) -> str | None:
    """Normalise a phone string to canonical E.164 (``+`` + digits only).

    Delegates to the shared normaliser so the webhook resolves channels by
    the exact same value the signup stored. Meta's webhook
    ``display_phone_number`` is usually unspaced while the signup's Graph API
    value is spaced — both must collapse to ``+34672138367``.
    """
    return to_e164(phone)
