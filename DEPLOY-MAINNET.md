# Status & remaining steps — AgentSettle mini

Last updated: 2026-11-26 (WIB). All figures below were measured live, not estimated from docs.

## Done

- Contracts written and tested: `forge test` **6/6 pass** (happy-path settlement + receipt, per-tx cap, daily cap, expired mandate, foreign signature, recorder access control).
- Full stack deployed and the complete demo executed successfully against a local chain-id-133 instance (identical bytecode and code path as testnet):
  - 3 standard purchases settled on-chain (1.5 tUSD each), 3 registry receipts written;
  - 4th purchase rejected by the gateway: `amount exceeds daily cap`;
  - premium purchase rejected by the gateway: `amount exceeds per-transaction cap`;
  - live HSK/USD quote served after settlement (Gate.io HSK_USDT ticker).
- Mainnet deployment fully prepared: `agent/deploy_mainnet.py` deploys only `MandateReceiptRegistry`, verifies chain id 177, requires balance ≥ 0.30 HSK and `CONFIRM_MAINNET=1`, and can anchor the demo's receipts on mainnet (`--record-demo`). Its refusal path was exercised: with a 0 balance it stops before broadcasting anything.
- **Live testnet run completed 2026-11-26** (`./script/run-testnet.sh`, chain 133, full results in `deployment.json` + `demo-results.json`):
  - Faucet claimed via browser (tx `0x9357b17e1f9cb9aacdcda7213b085dbb5e26735b83e2a6f221e0f2757e076a74`); deployer received **0.1 testnet HSK**.
  - `MandateReceiptRegistry` `0xed5857abfe4e9152ef07ff7c68723b623a4e3404` (deploy tx `0x0e4f0423e1ce4cbda2706e3d214ba00c5e7f80ab9f79fc7365720008f940cfee`, gas 471,155)
  - `TestUSD` `0x08cb186ea3411d328c05c1081d0714a50d8736cf` (deploy tx `0x163fafa867b5a01c72e6a33d594cdf03b1890e8a5bc4559f39853a3d812d4e0b`, gas 724,688)
  - `HSPGateway` `0x61cb229108ce8c58ad7acf44ca4588619dfc11f9` (deploy tx `0x32b6f46cf5bf3d17aa6b54136e72c14b656fd5a9a95db209d131094e303c54e3`, gas 675,018)
  - Demo on the live testnet: 3 purchases settled on-chain (txs `0x6275143b…`, `0xf73fde66…`, `0x9502bffd…`), 3 registry receipts written; 4th purchase rejected `amount exceeds daily cap`; premium purchase rejected `amount exceeds per-transaction cap`. Final balances: buyer **95.50 tUSD**, provider **4.50 tUSD**.
  - One operational note: the first deploy attempt died mid-run with `nonce too low: next nonce 5, tx nonce 4` — the RPC client retries HTTP POSTs, so a retried `eth_sendRawTransaction` looked like a failure even though the mint had landed. `agent/chain.py` now recovers from that error by looking up the local tx hash on-chain; the rerun completed end to end. (The first attempt's orphaned contracts — registry `0xa6786df2…`, token `0xb92351e9…`, gateway `0x1f84024b…` — are unused.)

## Testnet gas (resolved)

The deployer wallet `0x926ae39e5581a930fb1710c7A313702b41Af9c4A` was funded from the official faucet (https://faucet.hskchain.net/faucet, reCAPTCHA solved in a browser session; 0.1 testnet HSK received, faucet tx above). The documented bridge alternative does not work from scratch: HSK Chain testnet uses a **custom gas token** (verified on-chain via SystemConfig `gasPayingToken()` = HSK ERC-20 `0x31BdaC8E4B897E470B70eBe286F94245baa793C2` on Sepolia, `isCustomGasToken = true`), and that token has an owner-gated mint — there is no permissionless way to obtain it.

## Mainnet: exact HSK requirement (measured)

| Item | Gas (measured) | Cost at 500.001 gwei |
|---|---|---|
| Deploy `MandateReceiptRegistry` | 471,155 | **0.2356 HSK** |
| Anchor 3 demo receipts (`recordReceipt` ×3) | ≈ 270,000 (est. from call shape) | ≈ 0.135 HSK |
| **Strict total** | | **≈ 0.37 HSK ≈ $0.03** |
| **Recommended purchase** | | **1 HSK ≈ $0.08** (≈ 2.7× margin) |

- Mainnet gas price measured 2026-11-26: base fee exactly **500 gwei** (chain floor), `eth_gasPrice` 500.001 gwei.
- HSK price measured 2026-11-26: **$0.0779** (CoinGecko) / $0.07803 (Gate.io HSK_USDT) → 1 HSK ≈ **$0.08**.
- Receiving address (deployer, key in `~/.keys/hsk-chain.key`, outside the repo):
  **`0x926ae39e5581a930fb1710c7A313702b41Af9c4A`** on HSK Chain mainnet (chain 177).
- Purchase route facts (verified): Binance spot does **not** list HSK (its own API returns "Invalid symbol" for HSKUSDT) and the Binance Agentic Wallet supports only Base/BSC/Ethereum/Polygon/Robinhood/Solana/Arbitrum — so buy HSK where it is listed with HashKey Chain withdrawals (e.g. Gate.io HSK_USDT) and withdraw to the address above on the **HashKey Chain** network.

## Remaining steps

1. ~~`./script/run-testnet.sh` → testnet deployment addresses + demo tx hashes~~ — **done 2026-11-26**, see above.
2. `CONFIRM_MAINNET=1 python3 agent/deploy_mainnet.py --deployer-key ~/.keys/hsk-chain.key --record-demo demo-results.json` → mainnet registry address + deploy tx. **(Waits on the mainnet HSK purchase in the table above.)**
3. Verify both on the explorers (testnet: hashkeychain-testnet-explorer.alt.technology; mainnet: hashkey.blockscout.com).
4. (Outside this work order: public GitHub repo, demo video, BUIDL submission before 3 Dec 2026 11:00 WIB.)
