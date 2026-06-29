"""EIP-3009 typed-data signing for the buyer agent.

The buyer never broadcasts a transaction. Instead it signs an EIP-712
``TransferWithAuthorization`` message off-chain; the seller submits it. This
module builds and signs that message so the signature recovers to the buyer
inside the token's ``transferWithAuthorization``.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from eth_account import Account
from eth_account.messages import encode_typed_data

TRANSFER_TYPE = "TransferWithAuthorization"
RECEIVE_TYPE = "ReceiveWithAuthorization"

_DOMAIN_FIELDS = [
    {"name": "name", "type": "string"},
    {"name": "version", "type": "string"},
    {"name": "chainId", "type": "uint256"},
    {"name": "verifyingContract", "type": "address"},
]
# Field order/names must match the contract's EIP-712 type string exactly.
_AUTH_FIELDS = [
    {"name": "from", "type": "address"},
    {"name": "to", "type": "address"},
    {"name": "value", "type": "uint256"},
    {"name": "validAfter", "type": "uint256"},
    {"name": "validBefore", "type": "uint256"},
    {"name": "nonce", "type": "bytes32"},
]


@dataclass(frozen=True)
class Authorization:
    owner: str  # the "from" address
    to: str
    value: int
    valid_after: int
    valid_before: int
    nonce: bytes  # 32 random bytes


@dataclass(frozen=True)
class SignedAuthorization:
    authorization: Authorization
    v: int
    r: bytes  # 32 bytes
    s: bytes  # 32 bytes
    signature: bytes  # 65 bytes


def new_nonce() -> bytes:
    """A fresh random 32-byte EIP-3009 nonce."""
    return os.urandom(32)


def sign_authorization(
    private_key,
    *,
    name: str,
    version: str,
    chain_id: int,
    verifying_contract: str,
    auth: Authorization,
    primary_type: str = TRANSFER_TYPE,
) -> SignedAuthorization:
    """Sign an EIP-3009 authorization with the buyer's key (no gas, no tx)."""
    full_message = {
        "types": {"EIP712Domain": _DOMAIN_FIELDS, primary_type: _AUTH_FIELDS},
        "domain": {
            "name": name,
            "version": version,
            "chainId": chain_id,
            "verifyingContract": verifying_contract,
        },
        "primaryType": primary_type,
        "message": {
            "from": auth.owner,
            "to": auth.to,
            "value": auth.value,
            "validAfter": auth.valid_after,
            "validBefore": auth.valid_before,
            "nonce": auth.nonce,
        },
    }
    signable = encode_typed_data(full_message=full_message)
    signed = Account.sign_message(signable, private_key)
    sig = bytes(signed.signature)
    return SignedAuthorization(
        authorization=auth, v=sig[64], r=sig[0:32], s=sig[32:64], signature=sig
    )
