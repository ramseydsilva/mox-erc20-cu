"""On-the-wire data shapes for the x402 demo.

These mirror the real x402 protocol objects:

* ``PaymentRequirements`` is what a server returns in the body of a ``402``
  response (the ``accepts`` array). It tells the client *how* to pay.
* ``PaymentPayload`` is what the client sends back in the ``X-PAYMENT`` header
  to prove it paid. In real x402 this carries a signed EIP-3009 authorization;
  for this local demo it carries the hash of an on-chain SNEK transfer.
* ``SettlementReceipt`` is what the server returns in ``X-PAYMENT-RESPONSE``
  once it has verified and "settled" the payment.

Header values are base64-encoded JSON, exactly as x402 specifies, so the demo
moves real bytes over real HTTP headers.
"""

from __future__ import annotations

import base64
import json
from dataclasses import asdict, dataclass

# Identifies this demo's payment scheme. Real x402 uses "exact" for
# fixed-amount EIP-3009 transfers; we use a custom scheme name to be honest
# about the fact that we settle with a plain on-chain ERC-20 transfer.
SCHEME = "exact-erc20-transfer"


@dataclass(frozen=True)
class PaymentRequirements:
    """The server's answer to "what will it cost and how do I pay?"."""

    scheme: str
    network: str  # human label, e.g. "anvil-local"
    chain_id: int  # e.g. 31337 for anvil
    asset: str  # ERC-20 token contract address (the SNEK token)
    asset_symbol: str  # e.g. "SNEK"
    pay_to: str  # recipient address (the seller agent's wallet)
    max_amount_required: int  # price, in the token's smallest unit (wei)
    resource: str  # the thing being sold, e.g. "/insight"
    description: str  # human-readable description of the resource
    mime_type: str = "application/json"

    def to_json(self) -> dict:
        return asdict(self)

    @classmethod
    def from_json(cls, data: dict) -> "PaymentRequirements":
        return cls(**data)


@dataclass(frozen=True)
class PaymentPayload:
    """The client's proof of payment, carried in the ``X-PAYMENT`` header."""

    scheme: str
    chain_id: int
    asset: str
    payer: str  # the buyer agent's wallet address
    pay_to: str  # must match the requirements
    amount: int  # amount actually paid, in wei
    tx_hash: str  # the on-chain SNEK transfer that settles this payment

    def to_json(self) -> dict:
        return asdict(self)

    @classmethod
    def from_json(cls, data: dict) -> "PaymentPayload":
        return cls(**data)


@dataclass(frozen=True)
class SettlementReceipt:
    """The server's confirmation, carried in ``X-PAYMENT-RESPONSE``."""

    success: bool
    tx_hash: str
    payer: str
    amount: int
    asset_symbol: str
    network: str

    def to_json(self) -> dict:
        return asdict(self)

    @classmethod
    def from_json(cls, data: dict) -> "SettlementReceipt":
        return cls(**data)


def _encode(data: dict) -> str:
    raw = json.dumps(data, separators=(",", ":")).encode("utf-8")
    return base64.b64encode(raw).decode("ascii")


def _decode(header: str) -> dict:
    raw = base64.b64decode(header.encode("ascii"))
    return json.loads(raw.decode("utf-8"))


def encode_payment_header(payload: PaymentPayload) -> str:
    """Serialize a PaymentPayload for the ``X-PAYMENT`` request header."""
    return _encode(payload.to_json())


def decode_payment_header(header: str) -> PaymentPayload:
    """Parse the ``X-PAYMENT`` request header back into a PaymentPayload."""
    return PaymentPayload.from_json(_decode(header))


def encode_receipt_header(receipt: SettlementReceipt) -> str:
    """Serialize a SettlementReceipt for the ``X-PAYMENT-RESPONSE`` header."""
    return _encode(receipt.to_json())


def decode_receipt_header(header: str) -> SettlementReceipt:
    """Parse the ``X-PAYMENT-RESPONSE`` response header back into a receipt."""
    return SettlementReceipt.from_json(_decode(header))
