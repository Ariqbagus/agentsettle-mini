#!/usr/bin/env python3
"""Deploy the AgentSettle mini stack and prepare the demo accounts.

Deploys, from the deployer wallet:
  1. MandateReceiptRegistry   (the contract that also goes to mainnet)
  2. TestUSD                  (EIP-3009 settlement token, testnet only)
  3. HSPGateway(registry)     (mandate verifier + settlement gateway)
then wires the gateway as a registry recorder, mints TestUSD to the
deployer, funds the buyer agent with TestUSD and the provider/facilitator
agent with a little native HSK for settle gas.

Usage:
  python3 deploy.py --rpc https://testnet.hsk.xyz --chain-id 133 \
      --deployer-key ~/.keys/hsk-chain.key \
      --buyer-key ../.keys/buyer.key --provider-key ../.keys/provider.key \
      --out ../deployment.json
"""

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from chain import deploy_contract, estimate_gas, load_key, send_and_wait
from ethlite import Rpc, abi_address, abi_bool, privkey_to_address, selector
import hsp

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def artifact_bytecode(name: str) -> str:
    path = os.path.join(APP_DIR, "out", f"{name}.sol", f"{name}.json")
    with open(path) as f:
        return json.load(f)["bytecode"]["object"]


def call_data(sig: str, *args: bytes) -> str:
    return "0x" + (selector(sig) + b"".join(args)).hex()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rpc", required=True)
    ap.add_argument("--chain-id", type=int, required=True)
    ap.add_argument("--deployer-key", required=True)
    ap.add_argument("--buyer-key", required=True)
    ap.add_argument("--provider-key", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--provider-gas-hsk", type=float, default=0.05, help="native HSK sent to the provider/facilitator")
    args = ap.parse_args()

    rpc = Rpc(args.rpc)
    deployer_key = load_key(os.path.expanduser(args.deployer_key))
    buyer_key = load_key(args.buyer_key)
    provider_key = load_key(args.provider_key)
    deployer = privkey_to_address(deployer_key)
    buyer = privkey_to_address(buyer_key)
    provider = privkey_to_address(provider_key)

    bal = int(rpc.call("eth_getBalance", [deployer, "latest"]), 16)
    print(f"deployer {deployer} balance {bal / 1e18:.6f} HSK (chain {args.chain_id})")
    if bal == 0:
        raise SystemExit("deployer has no native balance; fund it first (testnet faucet)")

    out = {"chainId": args.chain_id, "rpc": args.rpc, "deployer": deployer, "buyer": buyer, "provider": provider, "txs": {}}

    reg = deploy_contract(rpc, deployer_key, args.chain_id, artifact_bytecode("MandateReceiptRegistry"))
    out["registry"] = reg["address"]
    out["txs"]["deployRegistry"] = reg
    print(f"registry  {reg['address']}  tx {reg['txHash']}  gas {reg['gasUsed']}")

    tok = deploy_contract(rpc, deployer_key, args.chain_id, artifact_bytecode("TestUSD"))
    out["token"] = tok["address"]
    out["txs"]["deployToken"] = tok
    print(f"token     {tok['address']}  tx {tok['txHash']}  gas {tok['gasUsed']}")

    gw = deploy_contract(
        rpc, deployer_key, args.chain_id, artifact_bytecode("HSPGateway"), abi_address(reg["address"]).hex()
    )
    out["gateway"] = gw["address"]
    out["txs"]["deployGateway"] = gw
    print(f"gateway   {gw['address']}  tx {gw['txHash']}  gas {gw['gasUsed']}")

    data = call_data("setRecorder(address,bool)", abi_address(gw["address"]), abi_bool(True))
    r = send_and_wait(rpc, deployer_key, args.chain_id, reg["address"], 0, data, estimate_gas(rpc, deployer, reg["address"], 0, data, 120_000))
    out["txs"]["setRecorder"] = r["_txHash"]
    print(f"setRecorder tx {r['_txHash']}")

    data = hsp.call_mint(1_000_000_000)  # 1,000 tUSD to deployer
    r = send_and_wait(rpc, deployer_key, args.chain_id, tok["address"], 0, data, estimate_gas(rpc, deployer, tok["address"], 0, data, 120_000))
    out["txs"]["mint"] = r["_txHash"]
    print(f"mint tx {r['_txHash']}")

    data = hsp.call_transfer(buyer, 100_000_000)  # 100 tUSD to the buyer agent
    r = send_and_wait(rpc, deployer_key, args.chain_id, tok["address"], 0, data, estimate_gas(rpc, deployer, tok["address"], 0, data, 120_000))
    out["txs"]["fundBuyer"] = r["_txHash"]
    print(f"fundBuyer tx {r['_txHash']}")

    wei = int(args.provider_gas_hsk * 1e18)
    r = send_and_wait(rpc, deployer_key, args.chain_id, provider, wei, "0x", 21_000)
    out["txs"]["fundProvider"] = r["_txHash"]
    print(f"fundProvider tx {r['_txHash']} ({args.provider_gas_hsk} HSK)")

    with open(args.out, "w") as f:
        json.dump(out, f, indent=2)
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
