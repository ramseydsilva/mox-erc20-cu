"""Agent-layer tests for the x402 demo (EIP-3009 settlement).

These run against the in-memory FakeChainClient, so they need no anvil node and
no real signatures (signature validity is the contract's job, covered by
tests/test_eip3009.py). They cover the wire codec and the facilitator's
orchestration: field checks, settlement, and the failures the chain surfaces
(replay, expiry).
"""

import time

import pytest

from market.chain import FakeChainClient
from market.facilitator import Facilitator
from market.types import (
    SCHEME,
    PaymentPayload,
    PaymentRequirements,
    decode_payment_header,
    encode_payment_header,
)

TOKEN = "0xToken"
SELLER = "0xSeller"
BUYER = "0xBuyer"
SUBMITTER = "0xSeller"  # the seller submits + pays gas
PRICE = 10 * 10**18


@pytest.fixture
def chain():
    c = FakeChainClient(chain_id=31337, token=TOKEN)
    c.credit(BUYER, 100 * 10**18)
    return c


@pytest.fixture
def requirements():
    return PaymentRequirements(
        scheme=SCHEME,
        network="anvil-local",
        chain_id=31337,
        asset=TOKEN,
        asset_symbol="SNEK",
        pay_to=SELLER,
        max_amount_required=PRICE,
        resource="/insight",
        description="test resource",
        eip712_name="snek_token",
        eip712_version="1",
    )


# EIP-3009 nonces are bytes32 (32 bytes, 0x-prefixed hex) — keep the test
# payloads faithful so this helper is safe if reused with a real chain client.
def _payment(requirements, *, amount=PRICE, payer=BUYER, to=None,
             nonce="0x" + "01" * 32, valid_before=None):
    return PaymentPayload(
        scheme=requirements.scheme,
        chain_id=requirements.chain_id,
        asset=requirements.asset,
        payer=payer,
        pay_to=to or requirements.pay_to,
        amount=amount,
        valid_after=0,
        valid_before=valid_before or int(time.time()) + 600,
        nonce=nonce,
        signature="0x" + "11" * 65,
    )


def test_header_roundtrip(requirements):
    payload = _payment(requirements)
    assert decode_payment_header(encode_payment_header(payload)) == payload


def test_successful_settlement(chain, requirements):
    fac = Facilitator(chain, submitter=SUBMITTER)
    result = fac.verify_and_settle(_payment(requirements), requirements)
    assert result.ok
    assert result.receipt.success
    assert result.receipt.amount == PRICE
    assert chain.balance_of(TOKEN, SELLER) == PRICE


def test_underpayment_rejected(chain, requirements):
    fac = Facilitator(chain, submitter=SUBMITTER)
    result = fac.verify_and_settle(_payment(requirements, amount=PRICE - 1), requirements)
    assert not result.ok
    assert "amount" in result.reason


def test_wrong_recipient_rejected(chain, requirements):
    fac = Facilitator(chain, submitter=SUBMITTER)
    result = fac.verify_and_settle(_payment(requirements, to="0xAttacker"), requirements)
    assert not result.ok
    assert "recipient" in result.reason


def test_wrong_chain_rejected(chain, requirements):
    fac = Facilitator(chain, submitter=SUBMITTER)
    payment = _payment(requirements)
    payment = PaymentPayload(**{**payment.to_json(), "chain_id": 1})
    result = fac.verify_and_settle(payment, requirements)
    assert not result.ok
    assert "chain" in result.reason


def test_replay_rejected(chain, requirements):
    fac = Facilitator(chain, submitter=SUBMITTER)
    payment = _payment(requirements, nonce="0x" + "ab" * 32)
    assert fac.verify_and_settle(payment, requirements).ok
    # Re-submitting the same signed authorization (same nonce) must fail.
    replayed = fac.verify_and_settle(payment, requirements)
    assert not replayed.ok
    assert "already used" in replayed.reason


def test_expired_authorization_rejected(chain, requirements):
    fac = Facilitator(chain, submitter=SUBMITTER)
    payment = _payment(requirements, valid_before=int(time.time()) - 1)
    result = fac.verify_and_settle(payment, requirements)
    assert not result.ok
    assert "expired" in result.reason
