"""Off-chain verification of a signed x402 payment against its requirements.

Given a buyer's ``PaymentPayload`` and the ``PaymentRequirements`` it claims to
satisfy, check — without touching the chain — that the signature is genuinely
from the payer and that every field matches the quote and the validity window.
The independent seller uses this to gate before fulfilling; the facilitator can
reuse it as a pre-submit sanity check.
"""

from __future__ import annotations

import time

from market.eip3009 import Authorization, recover_signer
from market.types import PaymentPayload, PaymentRequirements


def verify_authorization(
    payment: PaymentPayload, requirements: PaymentRequirements, *, now: float | None = None
) -> tuple[bool, str]:
    """Return (ok, reason). ``ok`` is True only if the signature recovers to the
    payer and the payment matches the requirements and is within its window."""
    now = time.time() if now is None else now

    # 1. The payment must describe the same deal that was quoted.
    if payment.scheme != requirements.scheme:
        return False, "scheme mismatch"
    if payment.chain_id != requirements.chain_id:
        return False, "wrong chain"
    if payment.asset.lower() != requirements.asset.lower():
        return False, "wrong asset"
    if payment.pay_to.lower() != requirements.pay_to.lower():
        return False, "wrong recipient"
    if payment.amount < requirements.max_amount_required:
        return False, "amount below price"

    # 2. Validity window.
    if now <= payment.valid_after:
        return False, "authorization not yet valid"
    if now >= payment.valid_before:
        return False, "authorization expired"

    # 3. The signature must recover to the claimed payer.
    auth = Authorization(
        owner=payment.payer,
        to=payment.pay_to,
        value=payment.amount,
        valid_after=payment.valid_after,
        valid_before=payment.valid_before,
        nonce=bytes.fromhex(payment.nonce[2:]),
    )
    try:
        signer = recover_signer(
            name=requirements.eip712_name,
            version=requirements.eip712_version,
            chain_id=requirements.chain_id,
            verifying_contract=requirements.asset,
            auth=auth,
            signature=bytes.fromhex(payment.signature[2:]),
        )
    except Exception as exc:  # noqa: BLE001 - any malformed signature -> invalid
        return False, f"signature could not be recovered: {exc}"
    if signer.lower() != payment.payer.lower():
        return False, "signature does not match payer"

    return True, "valid"
