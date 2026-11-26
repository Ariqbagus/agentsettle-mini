# AgentSettle mini

**Agent-to-agent payments with HSP (HashKey Settlement Protocol) on HSK Chain.**
Built for the HSK Chain Horizon Hackathon · Seoul, track **Agent Payments and A2A Settlement (HSP)**.

A buyer agent (Payment Agent) purchases a live HSK/USD price feed from a provider agent. Payment follows the HSP pattern end to end:

1. **Payment terms.** The provider answers an unpaid request with HTTP `402` and an x402 `PAYMENT-REQUIRED` header (HSP is x402-compatible): price, settlement token, and the Payment Mandate terms it accepts.
2. **Payment Mandate.** The buyer agent's wallet signs an EIP-712 **Payment Mandate** carrying hard spending policy: a per-transaction cap, a daily cap, an expiry, and the resource it pays for.
3. **Authorization.** The buyer also signs an EIP-3009 `transferWithAuthorization` (the x402 "exact" scheme) and retries with a `PAYMENT-SIGNATURE` header. The buyer never sends a transaction and pays no gas.
4. **Gateway settlement.** The provider (acting as its own x402 facilitator) runs the gateway's read-only `/verify` step (`checkSettle`), then submits `HSPGateway.settle`. The gateway verifies the mandate signature, enforces both caps on-chain, executes the transfer inside the token contract, and writes an auditable receipt to `MandateReceiptRegistry` — the HSP idea of turning an on-chain hash into a financial document.
5. **Service.** Only after the settlement is mined does the provider serve the data, with a `PAYMENT-RESPONSE` header carrying the settlement tx hash.

## Contracts (`src/`)

| Contract | Role |
|---|---|
| `HSPGateway.sol` | Verifies Payment Mandates (EIP-712), enforces per-tx and daily caps, settles EIP-3009 authorizations, writes receipts. |
| `MandateReceiptRegistry.sol` | The audit anchor: one receipt per settled mandate (mandate hash, payer, payee, amount, payment reference). **This is the contract that goes to HSK Chain mainnet (chain 177)** — the hackathon's eligibility requirement; see Deployments below for its current status. |
| `TestUSD.sol` | Testnet-only settlement token: ERC-20 + EIP-3009, 6 decimals, capped public mint for the demo. |

## Agents (`agent/`, pure Python stdlib)

| File | Role |
|---|---|
| `provider_agent.py` | Sells the price feed; issues 402 challenges; verifies mandates and settles through the gateway (facilitator role). |
| `buyer_agent.py` | The Payment Agent: issues/signs the mandate, signs authorizations, buys resources. |
| `run_demo.py` | Orchestrates the demo below and records every tx hash. |
| `deploy.py` | Deploys the stack + funds the demo accounts. |
| `deploy_mainnet.py` | Deploys **only** the registry to mainnet; refuses to broadcast unless the deployer is funded and `CONFIRM_MAINNET=1`. |
| `hsp.py`, `ethlite.py`, `chain.py` | EIP-712/x402 helpers and a minimal stdlib EVM toolkit (Keccak, secp256k1, RLP, JSON-RPC). `ethlite.py` is shared with the author's Reactive Omni project. |

## The demo (`agent/run_demo.py`)

Against the deployed testnet stack:

| Step | Expected | Enforced by |
|---|---|---|
| Buy standard feed ×3 (1.5 tUSD each) | 200, settled on-chain, 3 registry receipts | gateway `settle` |
| 4th standard buy (cumulative 6.0 > 5.0 daily cap) | 402 `amount exceeds daily cap` | gateway `checkSettle` |
| Premium buy (3.0 tUSD) under a 2.0 tUSD per-tx cap mandate | 402 `amount exceeds per-transaction cap` | gateway `checkSettle` |

This exact flow was executed live on HSK Chain testnet (chain 133) on 2026-11-26: registry `0xed5857abfe4e9152ef07ff7c68723b623a4e3404`, token `0x08cb186ea3411d328c05c1081d0714a50d8736cf`, gateway `0x61cb229108ce8c58ad7acf44ca4588619dfc11f9`; 3 settlements + 3 receipts on-chain, both cap rejections enforced, final balances buyer 95.50 / provider 4.50 tUSD. Full tx hashes in `deployment.json` and `demo-results.json`; status in `DEPLOY-MAINNET.md`.

## Deployments

### Testnet (chain 133) — deployed, demo executed live on 2026-11-26

| Contract | Address | Deploy tx | Gas used |
|---|---|---|---|
| `MandateReceiptRegistry` | `0xed5857abfe4e9152ef07ff7c68723b623a4e3404` | `0x0e4f0423e1ce4cbda2706e3d214ba00c5e7f80ab9f79fc7365720008f940cfee` | 471,155 |
| `TestUSD` | `0x08cb186ea3411d328c05c1081d0714a50d8736cf` | `0x163fafa867b5a01c72e6a33d594cdf03b1890e8a5bc4559f39853a3d812d4e0b` | 724,688 |
| `HSPGateway` | `0x61cb229108ce8c58ad7acf44ca4588619dfc11f9` | `0x32b6f46cf5bf3d17aa6b54136e72c14b656fd5a9a95db209d131094e303c54e3` | 675,018 |

Demo results on this deployment (full data in `deployment.json` and `demo-results.json`):

| Step | Result |
|---|---|
| Buy standard feed ×3 (1.5 tUSD each) | Settled on-chain: `0x6275143b…`, `0xf73fde66…`, `0x9502bffd…`; 3 registry receipts written |
| 4th standard buy (cumulative 6.0 > 5.0 daily cap) | Rejected by the gateway: `amount exceeds daily cap` |
| Premium buy (3.0 tUSD, per-tx cap 2.0 tUSD) | Rejected by the gateway: `amount exceeds per-transaction cap` |
| Final balances | Buyer **95.50 tUSD** · Provider **4.50 tUSD** |

### Mainnet (chain 177)

**Status: DEPLOYED 2026-11-26.** The hackathon requires `MandateReceiptRegistry` on HSK Chain mainnet; it is live there with bytecode identical to the testnet registry above (deploy gas 471,155, matching the testnet measurement exactly), and the 3 demo receipts from the testnet run are anchored on it.

- Registry address: `0xa6786df2cef830a79fe633e61dedc173e30d95ff`
- Deploy tx: `0x2e80bcc874f875233d3fbd51e3dc3de98445218bef287db03c2c84a02a8f0d8c`
- Explorer: https://hashkey.blockscout.com/address/0xa6786df2cef830a79fe633e61dedc173e30d95ff
- Receipt anchors: `0x093496cf…`, `0x5ec11927…`, `0xb9d485f4…` (full data in `mainnet-deployment.json`)
- Funding path: the deployer was funded with 4.396 HSK withdrawn from Gate.io over the HashKey Chain network (5 HSK sent, 0.604 HSK fee); total mainnet spend ≈0.544 HSK, deployer keeps ≈3.85 HSK.

## Run it

```bash
forge build && forge test        # 6/6 contract tests
./script/run-testnet.sh          # deploy to HSK testnet (133) + full demo
CONFIRM_MAINNET=1 python3 agent/deploy_mainnet.py --deployer-key ~/.keys/hsk-chain.key --record-demo demo-results.json
```

## Networks

| | Testnet | Mainnet |
|---|---|---|
| Chain ID | 133 | 177 |
| RPC | https://testnet.hsk.xyz | https://mainnet.hsk.xyz |
| Explorer | https://hashkeychain-testnet-explorer.alt.technology | https://hashkey.blockscout.com |
| Gas token | HSK (faucet) | HSK (real) |

## Notes on HSP fidelity

The organizers' HSP API documentation is distributed to participants only and is not fully public, so the gateway here is a faithful on-chain implementation of the published HSP pattern — mandate-based authorization, x402 (HTTP 402) transport, gateway verification + settlement, hash-anchored auditable receipts — built from HashKey Group's public HSP description and the public x402 specification. If the official HSP gateway endpoint is provisioned for this event, the provider agent's facilitator step is the single seam that would call it instead of `HSPGateway.settle`; mandates, authorizations and receipts are unchanged.

Agent keys for the testnet demo live in `.keys/` (git-ignored). The mainnet deployer key lives outside this repository.
