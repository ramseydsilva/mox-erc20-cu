# pragma version 0.4.1
"""
@license MIT
@title snek_token
@author You!
@notice ERC-20 settlement token for the x402 agent-payment demo.

         In addition to the standard ERC-20 + permit surface from snekmate,
         this token implements EIP-3009 ("Transfer With Authorization"), the
         same standard USDC uses. EIP-3009 lets a holder *sign* a transfer
         off-chain (no gas, no prior transaction) and have a third party — in
         x402, the seller or its facilitator — submit and pay for it. That is
         what makes a one-round-trip, gasless agent payment possible.
"""

# ------------------------------------------------------------------
#                             IMPORTS
# ------------------------------------------------------------------
from ethereum.ercs import IERC20

implements: IERC20
from ethereum.ercs import IERC20Detailed

implements: IERC20Detailed
from snekmate.auth import ownable as ow

initializes: ow
from snekmate.tokens import erc20

initializes: erc20[ownable := ow]

exports: erc20.__interface__

# EIP-3009 reuses the EIP-712 domain snekmate already builds for `permit`
# (so signatures verify against the contract's DOMAIN_SEPARATOR()), plus the
# stateless ECDSA recovery helper.
from snekmate.utils import ecdsa
from snekmate.utils import eip712_domain_separator as eip712

uses: eip712

# ------------------------------------------------------------------
#                         STATE VARIABLES
# ------------------------------------------------------------------
# Constants & Immutables
NAME: constant(String[25]) = "snek_token"
SYMBOL: constant(String[5]) = "SNEK"
DECIMALS: constant(uint8) = 18
EIP712_VERSION: constant(String[20]) = "1"

# EIP-3009 type hashes.
_TRANSFER_WITH_AUTHORIZATION_TYPE_HASH: constant(bytes32) = keccak256(
    "TransferWithAuthorization(address from,address to,uint256 value,uint256 validAfter,uint256 validBefore,bytes32 nonce)"
)
_RECEIVE_WITH_AUTHORIZATION_TYPE_HASH: constant(bytes32) = keccak256(
    "ReceiveWithAuthorization(address from,address to,uint256 value,uint256 validAfter,uint256 validBefore,bytes32 nonce)"
)
_CANCEL_AUTHORIZATION_TYPE_HASH: constant(bytes32) = keccak256(
    "CancelAuthorization(address authorizer,bytes32 nonce)"
)

# EIP-3009 uses *random* nonces (not the sequential permit nonce), so they get
# their own state: authorizer => nonce => already-used?
authorizationState: public(HashMap[address, HashMap[bytes32, bool]])

# ------------------------------------------------------------------
#                             EVENTS
# ------------------------------------------------------------------
event AuthorizationUsed:
    authorizer: indexed(address)
    nonce: indexed(bytes32)


event AuthorizationCanceled:
    authorizer: indexed(address)
    nonce: indexed(bytes32)


# ------------------------------------------------------------------
#                            FUNCTIONS
# ------------------------------------------------------------------
@deploy
def __init__(initial_supply: uint256):
    ow.__init__()
    erc20.__init__(NAME, SYMBOL, DECIMALS, NAME, EIP712_VERSION)
    erc20._mint(msg.sender, initial_supply)


@internal
def _consume_authorization(
    type_hash: bytes32,
    owner: address,
    to: address,
    amount: uint256,
    valid_after: uint256,
    valid_before: uint256,
    nonce: bytes32,
    v: uint8,
    r: bytes32,
    s: bytes32,
):
    """
    @dev Validates an EIP-3009 transfer authorization and marks its nonce
         spent. Reverts on a bad time window, a reused nonce, or a signature
         that does not recover to `owner`.
    """
    assert block.timestamp > valid_after, "snek: authorization not yet valid"
    assert block.timestamp < valid_before, "snek: authorization expired"
    assert not self.authorizationState[owner][nonce], "snek: authorization already used"

    struct_hash: bytes32 = keccak256(
        abi_encode(type_hash, owner, to, amount, valid_after, valid_before, nonce)
    )
    digest: bytes32 = eip712._hash_typed_data_v4(struct_hash)
    signer: address = ecdsa._recover_vrs(
        digest, convert(v, uint256), convert(r, uint256), convert(s, uint256)
    )
    assert signer == owner, "snek: invalid signature"

    self.authorizationState[owner][nonce] = True
    log AuthorizationUsed(authorizer=owner, nonce=nonce)


@external
def transferWithAuthorization(
    owner: address,
    to: address,
    amount: uint256,
    valid_after: uint256,
    valid_before: uint256,
    nonce: bytes32,
    v: uint8,
    r: bytes32,
    s: bytes32,
):
    """
    @dev Executes a transfer that `owner` authorized off-chain. Anyone may
         submit it (and pays the gas); the funds move from `owner` to `to`.
    """
    self._consume_authorization(
        _TRANSFER_WITH_AUTHORIZATION_TYPE_HASH,
        owner,
        to,
        amount,
        valid_after,
        valid_before,
        nonce,
        v,
        r,
        s,
    )
    erc20._transfer(owner, to, amount)


@external
def receiveWithAuthorization(
    owner: address,
    to: address,
    amount: uint256,
    valid_after: uint256,
    valid_before: uint256,
    nonce: bytes32,
    v: uint8,
    r: bytes32,
    s: bytes32,
):
    """
    @dev Like `transferWithAuthorization`, but the payee must submit it
         (`msg.sender == to`). This prevents a third party from front-running
         the submission to grief the payer.
    """
    assert msg.sender == to, "snek: caller must be the payee"
    self._consume_authorization(
        _RECEIVE_WITH_AUTHORIZATION_TYPE_HASH,
        owner,
        to,
        amount,
        valid_after,
        valid_before,
        nonce,
        v,
        r,
        s,
    )
    erc20._transfer(owner, to, amount)


@external
def cancelAuthorization(
    authorizer: address, nonce: bytes32, v: uint8, r: bytes32, s: bytes32
):
    """
    @dev Lets a signer void an as-yet-unused authorization nonce.
    """
    assert not self.authorizationState[authorizer][nonce], "snek: authorization already used"
    struct_hash: bytes32 = keccak256(
        abi_encode(_CANCEL_AUTHORIZATION_TYPE_HASH, authorizer, nonce)
    )
    digest: bytes32 = eip712._hash_typed_data_v4(struct_hash)
    signer: address = ecdsa._recover_vrs(
        digest, convert(v, uint256), convert(r, uint256), convert(s, uint256)
    )
    assert signer == authorizer, "snek: invalid signature"

    self.authorizationState[authorizer][nonce] = True
    log AuthorizationCanceled(authorizer=authorizer, nonce=nonce)
