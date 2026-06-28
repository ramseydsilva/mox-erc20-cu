"""Unit tests for the x402 demo.

These run against the in-memory FakeChainClient, so they need no anvil node and
stay fast. They cover the wire codec and the facilitator's verification rules
(the security-relevant part): correct settlement, underpayment, wrong recipient,
forged tx, and replay.
"""

import pytest

from x402.chain import FakeChainClient
from x402.facilitator import Facilitator
from x402.types import (
    SCHEME,
    PaymentPayload,
    PaymentRequirements,
    decode_payment_header,
    encode_payment_header,
)

TOKEN = "0xToken"
SELLER = "0xSeller"
BUYER = "0xBuyer"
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
    )


def _pay(chain, requirements, amount=PRICE, payer=BUYER, to=None):
    to = to or requirements.pay_to
    tx_hash = chain.transfer(TOKEN, payer, to, amount)
    return PaymentPayload(
        scheme=requirements.scheme,
        chain_id=requirements.chain_id,
        asset=requirements.asset,
        payer=payer,
        pay_to=to,
        amount=amount,
        tx_hash=tx_hash,
    )


def test_header_roundtrip(requirements):
    payload = PaymentPayload(
        scheme=SCHEME, chain_id=31337, asset=TOKEN, payer=BUYER,
        pay_to=SELLER, amount=PRICE, tx_hash="0xabc",
    )
    assert decode_payment_header(encode_payment_header(payload)) == payload


def test_successful_settlement(chain, requirements):
    fac = Facilitator(chain)
    payment = _pay(chain, requirements)
    result = fac.verify_and_settle(payment, requirements)
    assert result.ok
    assert result.receipt.success
    assert result.receipt.amount == PRICE
    assert chain.balance_of(TOKEN, SELLER) == PRICE


def test_underpayment_rejected(chain, requirements):
    fac = Facilitator(chain)
    payment = _pay(chain, requirements, amount=PRICE - 1)
    result = fac.verify_and_settle(payment, requirements)
    assert not result.ok
    assert "amount" in result.reason


def test_wrong_recipient_rejected(chain, requirements):
    fac = Facilitator(chain)
    payment = _pay(chain, requirements, to="0xAttacker")
    result = fac.verify_and_settle(payment, requirements)
    assert not result.ok


def test_forged_tx_hash_rejected(chain, requirements):
    fac = Facilitator(chain)
    payment = PaymentPayload(
        scheme=SCHEME, chain_id=31337, asset=TOKEN, payer=BUYER,
        pay_to=SELLER, amount=PRICE, tx_hash="0xdeadbeef",
    )
    result = fac.verify_and_settle(payment, requirements)
    assert not result.ok
    assert "no matching" in result.reason


def test_replay_rejected(chain, requirements):
    fac = Facilitator(chain)
    payment = _pay(chain, requirements)
    assert fac.verify_and_settle(payment, requirements).ok
    # Re-presenting the same paid tx must fail.
    replayed = fac.verify_and_settle(payment, requirements)
    assert not replayed.ok
    assert "replay" in replayed.reason
