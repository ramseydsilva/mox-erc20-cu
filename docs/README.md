# Documentation

This folder documents **ai-wallet** — the x402 Agent Payments Console — end to
end: the product and its interface, the token and protocol underneath, the test
strategy, and how it's deployed. It also records *why* each design choice was
made.

## Start here

| Doc | What it covers |
|---|---|
| [`architecture.md`](architecture.md) | **New to the project? Start here.** A layer-by-layer codebase walkthrough for someone with intermediate programming but basic blockchain experience — token → x402 → console → deploy, with jargon sidebars and a glossary. |
| [`web-ui.md`](web-ui.md) | **The flagship guide.** The product, the interface screen-by-screen, the underlying token + EIP-3009 + x402 machinery, a full end-to-end payment, and the design rationale. |
| [`x402-demo.md`](x402-demo.md) | The command-line demo, the x402 handshake in depth, and how this local setup maps to (and differs from) production x402. |
| [`web-console.md`](web-console.md) | Backend architecture, the REST API reference, and the Kubernetes/ArgoCD deployment. |

## What was built, and in what order

The repo began as the Cyfrin Updraft Vyper course's ERC-20 exercise and was
progressively turned into a working agent-payments product. Each step built on
the last:

1. **Landscape research** — surveyed how AI agents transact in crypto today
   (x402, Google AP2, A2A, L402, ERC-8004) to ground the design in real,
   emerging standards rather than invent a scheme.
2. **The token** — repurposed the course `SNEK` ERC-20 (snekmate-based) as the
   settlement asset; removed the course's planted bug and fuzz scaffolding so
   it's a clean, legitimate token.
3. **x402 demo (simplified)** — a buyer agent and a seller service transacting
   over real HTTP `402`, settling on a local `anvil` chain. First cut proved the
   payment with an on-chain `transfer` + a tx-hash receipt.
4. **EIP-3009 settlement (faithful)** — replaced that with the mechanism real
   x402 uses: **signed EIP-3009 authorizations**. The agent signs off-chain
   (gasless), the seller submits and pays gas, and the token contract enforces
   the signature, a one-time nonce, and a validity window.
5. **Web console** — a FastAPI + vanilla-JS interface to **register an agent,
   fund it, grant it a spending mandate, and watch it transact** — with the
   mandate enforced before every signature.
6. **Containerize & deploy** — packaged as a single image (Python + `anvil` +
   the compiled token) and deployed to a personal EKS lab via ArgoCD GitOps,
   served at `ai-wallet.ramseydsilva.com`.

## Design decisions at a glance

| Decision | Rationale |
|---|---|
| Settle in the repo's own `SNEK` token | Real, deployable ERC-20 as a local stand-in for USDC — no dependency on a public stablecoin. |
| Use the x402 protocol | The emerging open standard for agent payments; real HTTP semantics, transferable knowledge. |
| EIP-3009 signed authorizations (not a plain `transfer`) | Makes the agent **gasless**, the exchange **one round-trip**, and replay protection **contract-enforced** — what makes agent payments practical. |
| Reuse snekmate's EIP-712 domain + `ecdsa` | Signatures verify against the contract with no divergence; no hand-rolled crypto. |
| Enforce the mandate before signing | An over-limit request can't even become a signature — the trust story (AP2-style mandates). |
| FastAPI + vanilla JS, no build step | Minimal deps; the backend is a thin layer over the existing `x402/` package. |
| One-command bring-up (auto-starts anvil) | The whole stack runs from a single command / single pod — ideal for a live demo. |
| Ephemeral, in-pod chain | Throwaway `anvil` + in-memory agents → every run is a clean slate; no persistence to manage. |
| Two test layers (boa + fake chain) | Contract logic on boa's in-memory EVM; agent/console orchestration on a `FakeChainClient` — both fast and anvil-free. |
| Deploy via ECR + shared ALB + ArgoCD | Fits the lab's GitOps conventions; near-zero incremental cost; merging the manifests to the **GitOps cloud repo's default branch** is the deploy gate (this app repo uses `main`). |

## The codebase, briefly

```
contracts/snek_token.vy   SNEK ERC-20 + EIP-3009 (the settlement token)
x402/                     the protocol layer (types, eip3009 signing, chain
                          client, facilitator, buyer/seller agents); seller hosts
                          multiple Services — restaurant.py is the demo restaurant
                          seller with dynamic, date/time-based pricing
web/                      the console: FastAPI backend + agent registry/mandate
                          + the single-page UI; autonomous.py is the Claude-driven
                          buyer loop (goal in, autonomous purchases out)
script/run_x402_demo.py   the command-line demo
tests/                    boa contract tests + fake-chain agent/console tests
Dockerfile                the deployable image (Python + anvil + compiled token)
```

See the root [`../README.md`](../README.md) for quickstart and full project
layout.
