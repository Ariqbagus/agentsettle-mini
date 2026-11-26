#!/usr/bin/env python3
"""End-to-end AgentSettle mini demo.

Starts the provider agent, then runs the buyer agent through the full HSP
flow on-chain:

  1-3. three standard purchases (1.5 tUSD each)      -> settled on-chain
  4.   a fourth standard purchase                    -> rejected: the
       mandate's DAILY cap (5 tUSD) is enforced by the gateway
  5.   a premium purchase (3 tUSD) under a mandate
       with a 2 tUSD per-transaction cap             -> rejected: the
       PER-TRANSACTION cap is enforced by the gateway

Prints and saves every settlement tx hash, the final token balances and
the registry receipts (the auditable on-chain record).

Usage:
  python3 run_demo.py --deployment ../deployment.json \
      --buyer-key ../.keys/buyer.key --provider-key ../.keys/provider.key
"""

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import hsp
from buyer_agent import Buyer
from chain import load_deployment
from ethlite import Rpc

BASE = "http://127.0.0.1:{port}"
STD = "/price-feed?asset=HSK"
PREMIUM = "/premium-feed?asset=HSK"


def tusd(raw: int) -> str:
    return f"{raw / 1e6:.2f} tUSD"


def balance(rpc: Rpc, token: str, owner: str) -> int:
    return int(rpc.eth_call(token, hsp.call_balance_of(owner)), 16)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--deployment", required=True)
    ap.add_argument("--buyer-key", required=True)
    ap.add_argument("--provider-key", required=True)
    ap.add_argument("--port", type=int, default=8402)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    dep = load_deployment(args.deployment)
    rpc = Rpc(dep["rpc"])
    buyer = Buyer(args.buyer_key, dep)
    base = BASE.format(port=args.port)

    env = dict(os.environ, DEPLOYMENT=os.path.abspath(args.deployment), PROVIDER_KEY=os.path.abspath(args.provider_key), PORT=str(args.port))
    proc = subprocess.Popen(
        [sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "provider_agent.py")],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    results = {"chainId": dep["chainId"], "contracts": {k: dep[k] for k in ("registry", "token", "gateway")}, "steps": []}
    try:
        for _ in range(60):
            try:
                with urllib.request.urlopen(base + "/health", timeout=3) as r:
                    if r.status == 200:
                        break
            except Exception:
                time.sleep(1)
        else:
            raise RuntimeError("provider agent did not come up")

        print(f"buyer {buyer.address}  provider {dep['provider']}  chain {dep['chainId']}")
        b0 = balance(rpc, dep["token"], buyer.address)
        p0 = balance(rpc, dep["token"], dep["provider"])
        print(f"balances before: buyer {tusd(b0)}, provider {tusd(p0)}")

        # Standing mandate for the standard feed: 2 tUSD/tx, 5 tUSD/day.
        mandate, msig = buyer.make_mandate(dep["provider"], STD, per_tx_cap=2_000_000, daily_cap=5_000_000)
        results["mandate"] = mandate
        results["mandateDigest"] = "0x" + hsp.mandate_digest(mandate, dep["gateway"], dep["chainId"]).hex()
        print(f"mandate digest {results['mandateDigest']}")

        def step(name, url, resource, m, s):
            r = buyer.buy(base + url, resource, m, s)
            entry = {"step": name, "status": r["status"], "paid": r["paid"]}
            if r["paid"]:
                entry["tx"] = r["paymentResponse"]["transaction"]
                entry["priceUsd"] = r["body"].get("priceUsd")
                entry["priceSource"] = r["body"].get("source")
                print(f"[{name}] 200 OK  settled in tx {entry['tx']}  (HSK/USD {entry['priceUsd']}, {entry['priceSource']})")
            else:
                entry["error"] = r.get("error")
                print(f"[{name}] {r['status']} rejected: {entry['error']}")
            results["steps"].append(entry)
            return r

        step("buy-1", STD, STD, mandate, msig)
        step("buy-2", STD, STD, mandate, msig)
        step("buy-3", STD, STD, mandate, msig)
        step("buy-4-over-daily-cap", STD, STD, mandate, msig)

        # Premium feed under its own mandate, same 2 tUSD per-tx policy cap.
        mandate2, msig2 = buyer.make_mandate(dep["provider"], PREMIUM, per_tx_cap=2_000_000, daily_cap=50_000_000)
        results["premiumMandateDigest"] = "0x" + hsp.mandate_digest(mandate2, dep["gateway"], dep["chainId"]).hex()
        step("buy-premium-over-per-tx-cap", PREMIUM, PREMIUM, mandate2, msig2)

        b1 = balance(rpc, dep["token"], buyer.address)
        p1 = balance(rpc, dep["token"], dep["provider"])
        print(f"balances after:  buyer {tusd(b1)}, provider {tusd(p1)}")
        results["balances"] = {"buyerBefore": b0, "buyerAfter": b1, "providerBefore": p0, "providerAfter": p1}

        count = int(rpc.eth_call(dep["registry"], hsp.call_receipt_count()), 16)
        receipts = [hsp.decode_receipt(rpc.eth_call(dep["registry"], hsp.call_get_receipt(i))) for i in range(count)]
        results["receipts"] = receipts
        print(f"registry receipts: {count}")
        for i, rc in enumerate(receipts):
            print(f"  #{i} mandate {rc['mandateHash'][:18]}... amount {tusd(rc['amount'])} ref {rc['paymentRef'][:18]}...")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except Exception:
            proc.kill()

    out_path = args.out or os.path.join(os.path.dirname(os.path.abspath(args.deployment)), "demo-results.json")
    with open(out_path, "w") as f:
        json.dump(results, f, indent=2)
    print(f"wrote {out_path}")

    ok = [s for s in results["steps"] if s["paid"]]
    rejected = [s for s in results["steps"] if not s["paid"]]
    assert len(ok) == 3 and len(rejected) == 2, "demo expectations not met"
    print("DEMO OK: 3 settlements on-chain, 2 cap rejections enforced by the gateway")


if __name__ == "__main__":
    main()
