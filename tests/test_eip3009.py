"""Contract-level tests for the token's EIP-3009 implementation.

These run on boa's in-memory EVM (no anvil) against the real compiled contract,
so they exercise the actual signature recovery, replay guard, and time-window
checks. The buyer's key signs off-chain; a *different* account submits the
transaction — proving the gasless, third-party-submitted property.
"""

import boa
import pytest
from eth_account import Account

from contracts import snek_token
from script.deploy import INITIAL_SUPPLY
from market.eip3009 import (
    RECEIVE_TYPE,
    Authorization,
    new_nonce,
    sign_authorization,
)

CHAIN_ID = 31337
NAME = "snek_token"
VERSION = "1"
ONE = 10**18


@pytest.fixture
def buyer():
    return Account.create()


@pytest.fixture
def seller():
    return Account.create()


@pytest.fixture
def token(buyer):
    boa.env.evm.patch.chain_id = CHAIN_ID
    contract = snek_token.deploy(INITIAL_SUPPLY)
    contract.transfer(buyer.address, 100 * ONE)  # fund buyer with SNEK
    return contract


def _sign(token, buyer, to, value, *, valid_after=0, valid_before=None,
          nonce=None, primary_type="TransferWithAuthorization"):
    if valid_before is None:
        valid_before = boa.env.evm.patch.timestamp + 3600
    auth = Authorization(
        owner=buyer.address,
        to=to,
        value=value,
        valid_after=valid_after,
        valid_before=valid_before,
        nonce=nonce or new_nonce(),
    )
    return sign_authorization(
        buyer.key,
        name=NAME,
        version=VERSION,
        chain_id=CHAIN_ID,
        verifying_contract=token.address,
        auth=auth,
        primary_type=primary_type,
    )


def _submit_transfer(token, signed, submitter):
    a = signed.authorization
    with boa.env.prank(submitter):
        token.transferWithAuthorization(
            a.owner, a.to, a.value, a.valid_after, a.valid_before,
            a.nonce, signed.v, signed.r, signed.s,
        )


def test_transfer_with_authorization_succeeds(token, buyer, seller):
    submitter = boa.env.generate_address("submitter")
    signed = _sign(token, buyer, seller.address, 10 * ONE)

    _submit_transfer(token, signed, submitter)

    assert token.balanceOf(seller.address) == 10 * ONE
    assert token.balanceOf(buyer.address) == 90 * ONE
    assert token.authorizationState(buyer.address, signed.authorization.nonce) is True


def test_replay_is_rejected(token, buyer, seller):
    submitter = boa.env.generate_address("submitter")
    signed = _sign(token, buyer, seller.address, 10 * ONE)
    _submit_transfer(token, signed, submitter)

    with boa.reverts("snek: authorization already used"):
        _submit_transfer(token, signed, submitter)


def test_expired_authorization_rejected(token, buyer, seller):
    submitter = boa.env.generate_address("submitter")
    past = boa.env.evm.patch.timestamp - 1
    signed = _sign(token, buyer, seller.address, 10 * ONE, valid_before=past)

    with boa.reverts("snek: authorization expired"):
        _submit_transfer(token, signed, submitter)


def test_not_yet_valid_authorization_rejected(token, buyer, seller):
    submitter = boa.env.generate_address("submitter")
    future = boa.env.evm.patch.timestamp + 3600
    signed = _sign(token, buyer, seller.address, 10 * ONE, valid_after=future,
                   valid_before=future + 3600)

    with boa.reverts("snek: authorization not yet valid"):
        _submit_transfer(token, signed, submitter)


def test_tampered_amount_rejected(token, buyer, seller):
    submitter = boa.env.generate_address("submitter")
    signed = _sign(token, buyer, seller.address, 10 * ONE)
    a = signed.authorization

    # Submit a different amount than was signed -> signature won't recover.
    with boa.reverts("snek: invalid signature"):
        with boa.env.prank(submitter):
            token.transferWithAuthorization(
                a.owner, a.to, 99 * ONE, a.valid_after, a.valid_before,
                a.nonce, signed.v, signed.r, signed.s,
            )


def test_wrong_signer_rejected(token, buyer, seller):
    submitter = boa.env.generate_address("submitter")
    attacker = Account.create()
    # attacker signs an authorization draining the buyer
    auth = Authorization(
        owner=buyer.address, to=seller.address, value=10 * ONE,
        valid_after=0, valid_before=boa.env.evm.patch.timestamp + 3600,
        nonce=new_nonce(),
    )
    forged = sign_authorization(
        attacker.key, name=NAME, version=VERSION, chain_id=CHAIN_ID,
        verifying_contract=token.address, auth=auth,
    )
    with boa.reverts("snek: invalid signature"):
        _submit_transfer(token, forged, submitter)


def test_receive_with_authorization_requires_payee(token, buyer, seller):
    signed = _sign(token, buyer, seller.address, 10 * ONE,
                   primary_type=RECEIVE_TYPE)
    a = signed.authorization

    # A non-payee submitting receiveWithAuthorization must fail.
    with boa.reverts("snek: caller must be the payee"):
        with boa.env.prank(boa.env.generate_address("not_payee")):
            token.receiveWithAuthorization(
                a.owner, a.to, a.value, a.valid_after, a.valid_before,
                a.nonce, signed.v, signed.r, signed.s,
            )

    # The payee submitting it succeeds.
    with boa.env.prank(seller.address):
        token.receiveWithAuthorization(
            a.owner, a.to, a.value, a.valid_after, a.valid_before,
            a.nonce, signed.v, signed.r, signed.s,
        )
    assert token.balanceOf(seller.address) == 10 * ONE
