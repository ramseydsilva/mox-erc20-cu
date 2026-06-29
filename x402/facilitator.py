"""The facilitator: the "verify + settle" role in x402.

In real x402 the facilitator is often a separate service (e.g. Coinbase's) that
the resource server calls to validate and broadcast a signed payment. Here it's
a small in-process component the seller agent uses to decide whether an
``X-PAYMENT`` actually satisfies its ``PaymentRequirements``, by reading the
chain.

It enforces the checks a real one must: right token, right recipient, right (or
greater) amount, a confirmed on-chain transfer, and — critically — a replay
guard so the same payment can't be spent twice.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass

from x402.chain import ChainClient
from x402.types import PaymentPayload, PaymentRequirements, SettlementReceipt


def _canonical_tx_hash(tx_hash: str) -> str:
    """Normalize a tx hash so the replay guard can't be bypassed by case or a
    missing ``0x`` prefix (``ABC`` / ``0xabc`` / ``0xABC`` all map to one key)."""
    h = tx_hash.lower()
    return h if h.startswith("0x") else "0x" + h


@dataclass(frozen=True)
class VerificationResult:
    ok: bool
    reason: str = ""
    receipt: SettlementReceipt | None = None


class Facilitator:
    def __init__(self, chain: ChainClient):
        self._chain = chain
        self._spent: set[str] = set()  # tx hashes already redeemed (replay guard)
        # The seller runs on a ThreadingHTTPServer, so a single Facilitator is
        # shared across concurrent request threads. This lock makes the replay
        # check-and-settle atomic so the same payment can't settle twice.
        self._lock = threading.Lock()

    def verify_and_settle(
        self, payment: PaymentPayload, requirements: PaymentRequirements
    ) -> VerificationResult:
        # 1. The payment must describe the same deal the server quoted.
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

        # Steps 2–4 are one atomic critical section: the replay check, the
        # on-chain verification, and burning the nonce must not interleave
        # across threads, or two requests could both settle the same tx.
        tx_key = _canonical_tx_hash(payment.tx_hash)
        with self._lock:
            # 2. Replay guard: a given on-chain transfer can only be redeemed once.
            if tx_key in self._spent:
                return VerificationResult(False, "payment already redeemed (replay)")

            # 3. The transfer must actually exist on-chain and match the claim.
            transfer = self._chain.get_transfer(payment.tx_hash, requirements.asset)
            if transfer is None:
                return VerificationResult(False, "no matching on-chain transfer found")
            if transfer.receiver.lower() != requirements.pay_to.lower():
                return VerificationResult(False, "on-chain recipient mismatch")
            if transfer.sender.lower() != payment.payer.lower():
                return VerificationResult(False, "on-chain payer mismatch")
            if transfer.value < requirements.max_amount_required:
                return VerificationResult(False, "on-chain amount below price")

            # 4. Settled. Burn the (canonical) tx hash so it can't be reused.
            self._spent.add(tx_key)

        receipt = SettlementReceipt(
            success=True,
            tx_hash=payment.tx_hash,
            payer=transfer.sender,
            amount=transfer.value,
            asset_symbol=requirements.asset_symbol,
            network=requirements.network,
        )
        return VerificationResult(True, "settled", receipt)
