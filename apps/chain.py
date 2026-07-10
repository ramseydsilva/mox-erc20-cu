"""``MODE=chain`` — settle x402 payments on an EVM chain *you* control.

Where ``live`` mode delegates settlement to a hosted facilitator (x402.org /
CDP) on a public network, ``chain`` mode runs the SDK's own facilitator
implementation in-process, pointed at any JSON-RPC endpoint: a local ``anvil``,
a Tenderly Virtual TestNet, or any other EVM chain. Verification is the real
thing (signature, recipient, amount, validity window, nonce, balance) and
settlement is a genuine on-chain ``transferWithAuthorization`` — the only
difference from production is who runs the facilitator and which chain it is.

The settlement asset is whatever EIP-3009 token you deploy or fork in; by
default the repo's own SNEK token (``script/setup_chain.py`` deploys it to a
local anvil). On a Tenderly Base-mainnet fork, point ``TOKEN_ADDRESS`` at the
real USDC contract instead (name "USD Coin", version "2", 6 decimals).

Environment (read by :func:`chain_settings_from_env`):

- ``RPC_URL``          JSON-RPC endpoint          (default http://127.0.0.1:8545)
- ``NETWORK``          CAIP-2 chain id            (default eip155:31337 — anvil)
- ``TOKEN_ADDRESS``    EIP-3009 token address     (required)
- ``TOKEN_NAME``       EIP-712 domain name        (default "snek_token")
- ``TOKEN_VERSION``    EIP-712 domain version     (default "1")
- ``TOKEN_DECIMALS``   token decimals             (default 18; USDC is 6)
- ``FACILITATOR_KEY``  gas-paying settlement key  (default anvil account #0)
"""

from __future__ import annotations

import os
from dataclasses import dataclass

DEFAULT_CHAIN_NETWORK = "eip155:31337"  # anvil's default chain id
DEFAULT_RPC_URL = "http://127.0.0.1:8545"
# anvil's well-known account #0 — prefunded with ETH on every anvil instance.
ANVIL_KEY_0 = "0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80"

_ERC20_MIN_ABI = [
    {"name": "transfer", "type": "function", "stateMutability": "nonpayable",
     "inputs": [{"name": "to", "type": "address"},
                {"name": "amount", "type": "uint256"}],
     "outputs": [{"name": "", "type": "bool"}]},
    {"name": "balanceOf", "type": "function", "stateMutability": "view",
     "inputs": [{"name": "owner", "type": "address"}],
     "outputs": [{"name": "", "type": "uint256"}]},
]


@dataclass
class ChainSettings:
    network: str
    rpc_url: str
    token_address: str
    token_name: str
    token_version: str
    token_decimals: int
    facilitator_key: str


def chain_settings_from_env() -> ChainSettings:
    token = os.environ.get("TOKEN_ADDRESS")
    if not token:
        raise SystemExit(
            "MODE=chain needs TOKEN_ADDRESS (an EIP-3009 token on your chain).\n"
            "For a local anvil: uv run python -m script.setup_chain")
    return ChainSettings(
        network=os.environ.get("NETWORK", DEFAULT_CHAIN_NETWORK),
        rpc_url=os.environ.get("RPC_URL", DEFAULT_RPC_URL),
        token_address=token,
        token_name=os.environ.get("TOKEN_NAME", "snek_token"),
        token_version=os.environ.get("TOKEN_VERSION", "1"),
        token_decimals=int(os.environ.get("TOKEN_DECIMALS", "18")),
        facilitator_key=os.environ.get("FACILITATOR_KEY", ANVIL_KEY_0),
    )


def register_chain_network(settings: ChainSettings) -> None:
    """Teach the x402 SDK about our chain so both the seller (payment
    requirements) and the buyer (EIP-712 signing domain) resolve the token.

    The SDK keeps a static CAIP-2 -> network registry; custom chains simply
    add an entry. Must run in every process that quotes, signs or verifies.
    """
    from x402.mechanisms.evm.constants import NETWORK_CONFIGS

    NETWORK_CONFIGS[settings.network] = {
        "chain_id": int(settings.network.rpartition(":")[2]),
        "default_asset": {
            "address": settings.token_address,
            "name": settings.token_name,
            "version": settings.token_version,
            "decimals": settings.token_decimals,
        },
    }


def make_chain_facilitator(settings: ChainSettings):
    """The SDK's own facilitator, bound to our RPC — verify + settle for the
    exact/EIP-3009 scheme, with the facilitator key paying settlement gas."""
    from x402.facilitator import x402Facilitator
    from x402.mechanisms.evm import FacilitatorWeb3Signer
    from x402.mechanisms.evm.exact import register_exact_evm_facilitator

    register_chain_network(settings)
    signer = FacilitatorWeb3Signer(private_key=settings.facilitator_key,
                                   rpc_url=settings.rpc_url)
    facilitator = x402Facilitator()
    register_exact_evm_facilitator(facilitator, signer, networks=settings.network)
    return facilitator


def fund_wallet(settings: ChainSettings, funder_key: str, to: str,
                amount_usd: float) -> str:
    """Transfer ``amount_usd`` of the settlement token to ``to`` (e.g. a fresh
    console-agent wallet on a throwaway chain). Returns the tx hash."""
    from eth_account import Account
    from web3 import Web3

    w3 = Web3(Web3.HTTPProvider(settings.rpc_url))
    funder = Account.from_key(funder_key)
    token = w3.eth.contract(
        address=Web3.to_checksum_address(settings.token_address),
        abi=_ERC20_MIN_ABI)
    atomic = int(round(amount_usd * 10 ** settings.token_decimals))
    tx = token.functions.transfer(
        Web3.to_checksum_address(to), atomic,
    ).build_transaction({
        "from": funder.address,
        "nonce": w3.eth.get_transaction_count(funder.address),
    })
    signed = w3.eth.account.sign_transaction(tx, funder.key)
    tx_hash = w3.eth.send_raw_transaction(signed.raw_transaction)
    w3.eth.wait_for_transaction_receipt(tx_hash)
    return tx_hash.hex()


def token_balance_usd(settings: ChainSettings, owner: str) -> float:
    from web3 import Web3

    w3 = Web3(Web3.HTTPProvider(settings.rpc_url))
    token = w3.eth.contract(
        address=Web3.to_checksum_address(settings.token_address),
        abi=_ERC20_MIN_ABI)
    raw = token.functions.balanceOf(Web3.to_checksum_address(owner)).call()
    return raw / 10 ** settings.token_decimals
