"""The facilitator: the "verify + settle" role in x402.

With EIP-3009 the heavy lifting moves on-chain: the facilitator submits the
buyer's signed authorization via ``transferWithAuthorization`` and the **token
contract** enforces signature validity, the replay guard (nonce), and the time
window. The facilitator's job is therefore to (a) check the authorization
matches what was quoted, and (b) submit it — paying the gas itself.
"""

from __future__ import annotations

from dataclasses import dataclass

from market.chain import ChainClient
from market.types import PaymentPayload, PaymentRequirements, SettlementReceipt


@dataclass(frozen=True)
class VerificationResult:
    ok: bool
    reason: str = ""
    receipt: SettlementReceipt | None = None


class Facilitator:
    def __init__(self, chain: ChainClient, submitter: str):
        self._chain = chain
        self._submitter = submitter  # who broadcasts + pays gas (the seller)

    def verify_and_settle(
        self, payment: PaymentPayload, requirements: PaymentRequirements
    ) -> VerificationResult:
        # 1. The authorization must describe the same deal the server quoted.
        if payment.scheme != requirements.scheme:
            return VerificationResult(False, "scheme mismatch")
        if payment.chain_id != requirements.chain_id:
            return VerificationResult(False, "wrong chain")
        if payment.asset.lower() != requirements.asset.lower():
            return VerificationResult(False, "wrong asset")
        if payment.pay_to.lower() != requirements.pay_to.lower():
            return VerificationResult(False, "wrong recipient")
        if payment.amount < requirements.max_amount_required:
            return VerificationResult(False, "amount below price")

        # 2. Submit the signed authorization on-chain. The token contract
        #    verifies the signature, rejects reused nonces (the replay guard),
        #    and enforces the validity window; a violation reverts and surfaces
        #    here. This makes replay protection authoritative on-chain rather
        #    than in-process, so it's inherently safe across request threads.
        try:
            tx_hash = self._chain.transfer_with_authorization(
                requirements.asset, self._submitter, payment
            )
        except Exception as exc:  # noqa: BLE001 - surface any settlement failure
            return VerificationResult(False, _clean_reason(exc))

        # 3. Settled.
        receipt = SettlementReceipt(
            success=True,
            tx_hash=tx_hash,
            payer=payment.payer,
            amount=payment.amount,
            asset_symbol=requirements.asset_symbol,
            network=requirements.network,
        )
        return VerificationResult(True, "settled", receipt)


def _clean_reason(exc: Exception) -> str:
    """Pull a human-readable revert reason out of a chain exception."""
    message = str(exc)
    if "snek:" in message:
        # keep just the contract's revert string
        start = message.index("snek:")
        end = message.find("'", start)
        return message[start:end] if end != -1 else message[start:]
    return f"settlement failed: {message[:160]}"
