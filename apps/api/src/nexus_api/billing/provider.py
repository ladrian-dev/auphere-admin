"""Spec 005 · the only module in this codebase that imports ``stripe``.

Everything the provider knows how to do enters through here. The boundary is
not tidiness: the Stripe account belongs to a partner of Auphere while the
company's fiscal registration is completed and **it will be migrated**
(research D5). With the SDK imported in eight modules that migration is an
excavation; behind one module it is a contained job.

``tests/unit/test_billing_boundary.py`` fails the build if ``import stripe``
appears anywhere else.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import structlog

from nexus_api.config import get_settings

if TYPE_CHECKING:  # pragma: no cover - typing only
    import stripe

log = structlog.get_logger(__name__)

#: Stripe truncates idempotency keys at 255 characters.
_MAX_KEY = 255


class BillingUnavailable(RuntimeError):
    """The billing package is closed because its keys are absent.

    Raised instead of returning a half-built client: a client that fails on
    its first call surfaces the error far from its cause. The console turns
    this into ``503 billing_unavailable``, which tells the partner to try in a
    moment rather than that "something went wrong" (principle V).
    """


def idempotency_key(domain: str, partner_id: uuid.UUID, *parts: str) -> str:
    """Build the key for a call that creates or modifies something upstream.

    Two rules, both from ADR-022 §15 and research D5.1:

    * **Our identifier, never theirs.** A key built on ``cus_…`` stops being
      valid the day the account changes; one built on our ``partner_id``
      survives it.
    * **A discriminant per attempt.** Without it, upgrade → downgrade →
      upgrade-again reuses the first key, and Stripe replays the stored
      response instead of acting: a plan change the partner asked for that
      silently does not happen.
    """
    key = ":".join(("billing", domain, str(partner_id), *parts))
    return key[:_MAX_KEY]


def field(obj: Any, key: str, default: Any = None) -> Any:
    """Read one field of a provider object or of a plain dict alike.

    The SDK's objects stopped being dicts (stripe-python 13+): ``.get`` raises
    and ``hasattr(obj, "get")`` is False. Reading ``metadata["kind"]`` that way
    returned nothing, so in staging a paid automatic top-up and a credit
    purchase were both skipped (2026-10-20). Tests that feed dicts never saw it.
    """
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(key, default)
    try:
        value = obj[key]
    except (KeyError, TypeError, AttributeError):
        return getattr(obj, key, default)
    return default if value is None else value


@dataclass(frozen=True)
class ProviderRefusal:
    """What the provider said when it refused a call, in its own words.

    Built here so no module outside ``billing/`` has to import the SDK to
    tell a refusal from any other error (``test_billing_boundary``).
    """

    code: str
    message: str
    http_status: int | None
    request_id: str | None


def as_refusal(exc: BaseException) -> ProviderRefusal | None:
    """The provider's refusal behind ``exc``, or ``None`` for anything else."""
    try:
        from stripe import StripeError
    except ImportError:  # pragma: no cover - the SDK is a dependency
        return None
    if not isinstance(exc, StripeError):
        return None
    code = exc.code or type(exc).__name__
    return ProviderRefusal(
        code=code,
        message=(exc.user_message or str(exc) or code)[:300],
        http_status=exc.http_status,
        request_id=exc.request_id,
    )


def get_client(*, api_key: str | None = None) -> stripe.StripeClient:
    """The provider client, or ``BillingUnavailable``.

    The import lives inside the function on purpose: the module is imported by
    the console router at startup, and a missing SDK should not stop the app
    from booting without billing — running without billing is an honest state.
    """
    key = api_key if api_key is not None else get_settings().billing_api_key
    if not key.strip():
        raise BillingUnavailable(
            "billing is closed: NEXUS_BILLING_API_KEY is not set. The app runs "
            "fine without it; what does not run is charging anyone."
        )
    import stripe

    return stripe.StripeClient(api_key=key)


def verify_signature(*, payload: bytes, signature: str, secret: str) -> dict[str, Any]:
    """Verify a webhook notice and return its parsed event.

    Takes the body as **raw bytes**. The signature is computed over the exact
    bytes Stripe sent; if a framework parses and re-serialises, a single space
    invalidates it and the failure looks like an attack instead of a bug.
    """
    import stripe

    stripe.Webhook.construct_event(payload, signature, secret)
    # Spec 093: the event handed back is the body Stripe signed, read as JSON,
    # not the SDK's object. Since stripe 15 the SDK turns the ``*_decimal``
    # fields of an invoice into ``Decimal``, its ``.to_dict()`` keeps them,
    # and recording the notice in JSONB then failed with "Decimal is not JSON
    # serializable": invoice notices answered 500 from 2026-12-03. The
    # signature covers these exact bytes, so nothing is read before it is
    # verified. Not ``dict(event)`` either: the SDK's Event refuses the
    # plain-mapping conversion.
    parsed: dict[str, Any] = json.loads(payload)
    return parsed


async def check_account_configuration(client: stripe.StripeClient) -> list[str]:
    """Report configuration the ladder depends on and that has no default.

    Verified 2026-09-12: Stripe only moves a subscription to ``unpaid`` **when
    the Dashboard subscription settings select that outcome**. With the
    factory defaults an unpaid partner goes from ``past_due` straight to
    ``canceled`` and **the intermediate step of ADR-037 D6 never happens** —
    the whole point of which is not to hurt anyone while a card is fixed.

    A product decision living in a checkbox is a product decision that gets
    lost, especially when the account changes hands. This returns the warnings
    rather than raising: a misconfigured account must not stop the app from
    booting, it must be loud.
    """
    del client  # nothing to ask it: see below
    # There was a call to the provider's API here and it did two wrong things:
    # it was written against a signature that does not exist, and even working
    # it would have asserted nothing — the setting is not exposed. A check that
    # cannot check is worse than none, because it reads as coverage.
    #
    # What is left is the honest part: a loud, dated reminder that a person has
    # to look. The real verification lives in the migration runbook.
    return [
        "comprueba a mano en el panel del proveedor que, al agotar los "
        "reintentos, la suscripción pasa a «unpaid» y no a «canceled»: sin esa "
        "casilla el escalón intermedio de la escalera de impago no existe "
        "(research D10)"
    ]
