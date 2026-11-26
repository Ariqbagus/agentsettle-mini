#!/usr/bin/env python3
"""Deploy MandateReceiptRegistry to HSK Chain MAINNET (chain 177).

This is the one paid step of the whole project: deployment costs real HSK
gas (measured: 471,155 gas; at the chain's 500 gwei base fee that is
0.2356 HSK). The script refuses to broadcast anything unless ALL of these
hold:
  * the RPC really reports chain id 177,
  * the deployer balance is at least MIN_BALANCE_HSK,
  * the environment variable CONFIRM_MAINNET is set to exactly "1".

Optionally (--record-demo demo-results.json) it then anchors the testnet
demo's mandate receipts on mainnet, one recordReceipt tx per receipt.

Usage:
  CONFIRM_MAINNET=1 python3 deploy_mainnet.py \
      --deployer-key ~/.keys/hsk-chain.key \
      [--record-demo ../demo-results.json] [--out ../mainnet-deployment.json]
"""

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from chain import deploy_contract, estimate_gas, load_key, send_and_wait
from ethlite import Rpc, abi_address, abi_uint, privkey_to_address, selector

MAINNET_RPC = "https://mainnet.hsk.xyz"
MAINNET_CHAIN_ID = 177
MIN_BALANCE_HSK = 0.30
APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def b32(hexstr: str) -> bytes:
    return bytes.fromhex(hexstr[2:] if hexstr.startswith("0x") else hexstr)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rpc", default=MAINNET_RPC)
    ap.add_argument("--deployer-key", required=True)
    ap.add_argument("--record-demo", default=None, help="demo-results.json whose receipts get anchored on mainnet")
    ap.add_argument("--out", default=os.path.join(APP_DIR, "mainnet-deployment.json"))
    args = ap.parse_args()

    rpc = Rpc(args.rpc)
    chain_id = int(rpc.call("eth_chainId", []), 16)
    if chain_id != MAINNET_CHAIN_ID:
        raise SystemExit(f"REFUSING: RPC chain id is {chain_id}, not {MAINNET_CHAIN_ID}")

    key = load_key(os.path.expanduser(args.deployer_key))
    deployer = privkey_to_address(key)
    bal = int(rpc.call("eth_getBalance", [deployer, "latest"]), 16) / 1e18
    print(f"deployer {deployer} balance {bal:.6f} HSK on mainnet")
    if bal < MIN_BALANCE_HSK:
        raise SystemExit(f"REFUSING: balance below the {MIN_BALANCE_HSK} HSK minimum for deploy + receipts")
    if os.environ.get("CONFIRM_MAINNET") != "1":
        raise SystemExit("REFUSING: set CONFIRM_MAINNET=1 to broadcast the paid mainnet deployment")

    with open(os.path.join(APP_DIR, "out", "MandateReceiptRegistry.sol", "MandateReceiptRegistry.json")) as f:
        bytecode = json.load(f)["bytecode"]["object"]

    reg = deploy_contract(rpc, key, MAINNET_CHAIN_ID, bytecode)
    print(f"registry MAINNET {reg['address']}  tx {reg['txHash']}  gas {reg['gasUsed']}")
    out = {"chainId": MAINNET_CHAIN_ID, "registry": reg["address"], "deployTx": reg["txHash"], "deployGasUsed": reg["gasUsed"], "recordTxs": []}

    if args.record_demo:
        with open(args.record_demo) as f:
            demo = json.load(f)
        for rc in demo["receipts"]:
            data = "0x" + (
                selector("recordReceipt(bytes32,address,address,address,uint256,bytes32)")
                + b32(rc["mandateHash"])
                + abi_address(rc["payer"])
                + abi_address(rc["payee"])
                + abi_address(rc["token"])
                + abi_uint(rc["amount"])
                + b32(rc["paymentRef"])
            ).hex()
            gas = estimate_gas(rpc, deployer, reg["address"], 0, data, 200_000)
            r = send_and_wait(rpc, key, MAINNET_CHAIN_ID, reg["address"], 0, data, gas)
            out["recordTxs"].append(r["_txHash"])
            print(f"recordReceipt mandate {rc['mandateHash'][:18]}... tx {r['_txHash']}")

    with open(args.out, "w") as f:
        json.dump(out, f, indent=2)
    print(f"wrote {args.out}")
    print(f"explorer: https://hashkey.blockscout.com/address/{reg['address']}")


if __name__ == "__main__":
    main()
