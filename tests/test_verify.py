"""Tests for the off-chain signature recovery + verification primitives
(x402.eip3009.recover_signer and x402.verify.verify_authorization) — the pieces
the independent seller uses to verify a payment without touching the chain."""

import time

from eth_account import Account

from market import (
    SCHEME,
    Authorization,
    PaymentPayload,
    PaymentRequirements,
    new_nonce,
    recover_signer,
    sign_authorization,
    verify_authorization,
)

ONE = 10**18
NAME, VERSION, CHAIN = "snek_token", "1", 31337


def _make(payer, *, amount=10 * ONE, valid_after=0, valid_before=None,
          token=None, seller=None, signer_key=None):
    token = token or Account.create().address
    seller = seller or Account.create().address
    valid_before = valid_before if valid_before is not None else int(time.time()) + 600
    nonce = new_nonce()
    auth = Authorization(owner=payer.address, to=seller, value=amount,
                         valid_after=valid_after, valid_before=valid_before, nonce=nonce)
    signed = sign_authorization((signer_key or payer).key, name=NAME, version=VERSION,
                                chain_id=CHAIN, verifying_contract=token, auth=auth)
    payment = PaymentPayload(
        scheme=SCHEME, chain_id=CHAIN, asset=token, payer=payer.address, pay_to=seller,
        amount=amount, valid_after=valid_after, valid_before=valid_before,
        nonce="0x" + nonce.hex(), signature="0x" + signed.signature.hex(),
    )
    requirements = PaymentRequirements(
        scheme=SCHEME, network="anvil-local", chain_id=CHAIN, asset=token,
        asset_symbol="SNEK", pay_to=seller, max_amount_required=amount,
        resource="/x", description="d", eip712_name=NAME, eip712_version=VERSION,
    )
    return payment, requirements, auth, token


def test_recover_signer_roundtrips():
    payer = Account.create()
    payment, requirements, auth, token = _make(payer)
    recovered = recover_signer(
        name=NAME, version=VERSION, chain_id=CHAIN, verifying_contract=token,
        auth=auth, signature=bytes.fromhex(payment.signature[2:]),
    )
    assert recovered.lower() == payer.address.lower()


def test_verify_accepts_a_valid_payment():
    payment, requirements, *_ = _make(Account.create())
    ok, reason = verify_authorization(payment, requirements)
    assert ok, reason


def test_verify_rejects_wrong_signer():
    payer, attacker = Account.create(), Account.create()
    # attacker signs, but the payload claims payer as `from`
    payment, requirements, *_ = _make(payer, signer_key=attacker)
    ok, reason = verify_authorization(payment, requirements)
    assert not ok and "payer" in reason


def test_verify_rejects_underpayment():
    payment, requirements, *_ = _make(Account.create(), amount=10 * ONE)
    requirements = PaymentRequirements(**{**requirements.to_json(),
                                          "max_amount_required": 11 * ONE})
    ok, reason = verify_authorization(payment, requirements)
    assert not ok and "amount" in reason


def test_verify_rejects_expired():
    payment, requirements, *_ = _make(Account.create(),
                                      valid_before=int(time.time()) - 1)
    ok, reason = verify_authorization(payment, requirements)
    assert not ok and "expired" in reason


def test_verify_rejects_tampered_signature():
    payment, requirements, *_ = _make(Account.create())
    bad = PaymentPayload(**{**payment.to_json(), "signature": "0x" + "00" * 65})
    ok, reason = verify_authorization(bad, requirements)
    assert not ok
