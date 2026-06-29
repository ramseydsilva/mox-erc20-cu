"""On-the-wire data shapes for the x402 demo (EIP-3009 settlement).

These mirror the real x402 protocol objects:

* ``PaymentRequirements`` is the ``402`` response body (the ``accepts`` array):
  how to pay, including the EIP-712 domain the buyer must sign over.
* ``PaymentPayload`` is the ``X-PAYMENT`` request header: a **signed EIP-3009
  authorization** the seller can submit on the buyer's behalf — no buyer tx,
  no buyer gas.
* ``SettlementReceipt`` is the ``X-PAYMENT-RESPONSE`` header once settled.

Header values are base64-encoded JSON, as x402 specifies.
"""

from __future__ import annotations

import base64
import json
from dataclasses import asdict, dataclass

# x402's name for the fixed-amount EIP-3009 scheme on EVM chains.
SCHEME = "exact"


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
    # EIP-712 domain the buyer signs over (x402 carries these in `extra`).
    eip712_name: str
    eip712_version: str
    mime_type: str = "application/json"

    def to_json(self) -> dict:
        return asdict(self)

    @classmethod
    def from_json(cls, data: dict) -> "PaymentRequirements":
        return cls(**data)


@dataclass(frozen=True)
class PaymentPayload:
    """A signed EIP-3009 authorization, carried in the ``X-PAYMENT`` header."""

    scheme: str
    chain_id: int
    asset: str
    payer: str  # the buyer's address (the EIP-3009 "from")
    pay_to: str  # the seller's address (the EIP-3009 "to")
    amount: int  # value, in wei
    valid_after: int  # unix seconds; authorization invalid at/below this
    valid_before: int  # unix seconds; authorization invalid at/above this
    nonce: str  # 0x-prefixed 32-byte random nonce
    signature: str  # 0x-prefixed 65-byte EIP-712 signature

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
