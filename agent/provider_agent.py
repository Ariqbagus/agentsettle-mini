#!/usr/bin/env python3
"""Provider agent for AgentSettle mini.

Sells an HSK/USD price feed over HTTP, protected by the HSP payment flow
(x402-compatible):

  * Unpaid request  -> HTTP 402 with a PAYMENT-REQUIRED header describing
    the price, the settlement token, and the Payment Mandate terms the
    provider accepts (the HSP extension to x402).
  * Paid request    -> the buyer retries with a PAYMENT-SIGNATURE header
    carrying its signed Payment Mandate plus an EIP-3009 authorization.
    This agent acts as its own facilitator (allowed by x402): it runs the
    gateway's /verify step (`checkSettle`), submits the settlement to the
    HSP gateway on-chain, and only then serves the data, answering with a
    PAYMENT-RESPONSE header containing the settlement tx hash.

Config (env):
  DEPLOYMENT   path to deployment.json   (default ../deployment.json)
  PROVIDER_KEY path to the provider private key file
  PORT         listen port               (default 8402)
"""

import json
import os
import sys
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import hsp
from chain import load_deployment, load_key, send_and_wait, estimate_gas
from ethlite import Rpc, keccak256, privkey_to_address

HERE = os.path.dirname(os.path.abspath(__file__))
DEPLOYMENT = load_deployment(os.environ.get("DEPLOYMENT", os.path.join(HERE, "..", "deployment.json")))
PROVIDER_KEY = load_key(os.environ["PROVIDER_KEY"])
PROVIDER = privkey_to_address(PROVIDER_KEY)
RPC = Rpc(DEPLOYMENT["rpc"])
CHAIN_ID = DEPLOYMENT["chainId"]
TOKEN = DEPLOYMENT["token"]
GATEWAY = DEPLOYMENT["gateway"]

FEEDS = {
    "/price-feed": {"amount": 1_500_000, "label": "HSK/USD price feed (standard)"},
    "/premium-feed": {"amount": 3_000_000, "label": "HSK/USD price feed + order-book depth (premium)"},
}


def resource_id(path_with_query: str) -> str:
    return "0x" + keccak256(path_with_query.encode()).hex()


def fetch_hsk_price() -> dict:
    """Live HSK/USDT quote from a public exchange API (no key needed)."""
    try:
        req = urllib.request.Request(
            "https://api.gateio.ws/api/v4/spot/tickers?currency_pair=HSK_USDT",
            headers={"Accept": "application/json", "User-Agent": "agentsettle-provider/1.0"},
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            row = json.loads(resp.read())[0]
        return {"priceUsd": float(row["last"]), "source": "Gate.io HSK_USDT spot ticker", "changePct24h": float(row["change_percentage"])}
    except Exception as exc:
        return {"priceUsd": None, "source": f"upstream unavailable ({type(exc).__name__})", "changePct24h": None}


def payment_required(path: str, amount: int, label: str, error: str = "Payment required") -> dict:
    return {
        "x402Version": 2,
        "error": error,
        "resource": {"url": path, "description": label, "mimeType": "application/json"},
        "accepts": [
            {
                "scheme": "exact",
                "network": f"eip155:{CHAIN_ID}",
                "amount": str(amount),
                "asset": TOKEN,
                "payTo": PROVIDER,
                "maxTimeoutSeconds": 300,
                "extra": {
                    "name": "Test USD",
                    "version": "1",
                    "gateway": GATEWAY,
                    "mandateTerms": {
                        "resourceId": resource_id(path),
                        "note": "HSP: attach a Payment Mandate (EIP-712, signed by the payer) "
                        "with perTxCap >= amount and a dailyCap of your choosing; the gateway "
                        "enforces both caps on-chain.",
                    },
                },
            }
        ],
    }


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):  # keep stdout clean
        pass

    def _send(self, code: int, obj: dict, headers: dict = None):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _challenge(self, path: str, amount: int, label: str, error: str):
        challenge = payment_required(path, amount, label, error)
        self._send(402, challenge, {"PAYMENT-REQUIRED": hsp.b64json(challenge)})

    def do_GET(self):
        path = self.path
        if path == "/health":
            return self._send(200, {"ok": True, "provider": PROVIDER, "chainId": CHAIN_ID})
        feed_path = path.split("?")[0]
        if feed_path not in FEEDS:
            return self._send(404, {"error": "unknown resource"})
        feed = FEEDS[feed_path]
        amount, label = feed["amount"], feed["label"]

        sig_header = self.headers.get("PAYMENT-SIGNATURE")
        if not sig_header:
            return self._challenge(path, amount, label, "Payment required")

        # ---- paid retry: verify the HSP mandate, settle on-chain, then serve
        try:
            payload = hsp.unb64json(sig_header)
            p = payload["payload"]
            mandate = p["mandate"]
            msig = p["mandateSignature"]
            auth = p["authorization"]
            asig = p["authorizationSignature"]
        except Exception:
            return self._challenge(path, amount, label, "malformed PAYMENT-SIGNATURE")

        problems = []
        if auth["to"].lower() != PROVIDER.lower():
            problems.append("authorization payee is not this provider")
        if int(auth["value"]) != amount:
            problems.append("authorization amount does not match the price")
        if auth["from"].lower() != mandate["payer"].lower():
            problems.append("mandate payer != authorization sender")
        if mandate["payee"].lower() != PROVIDER.lower():
            problems.append("mandate payee is not this provider")
        if mandate["token"].lower() != TOKEN.lower():
            problems.append("mandate token mismatch")
        if mandate["resourceId"].lower() != resource_id(path).lower():
            problems.append("mandate resourceId mismatch")
        if problems:
            return self._challenge(path, amount, label, "; ".join(problems))

        # x402 /verify step: the gateway pre-flights mandate + caps read-only.
        ret = RPC.eth_call(GATEWAY, hsp.call_check_settle(mandate, msig, amount))
        ok, reason = hsp.decode_check_settle(ret)
        if not ok:
            return self._challenge(path, amount, label, f"gateway rejected the mandate: {reason}")

        # Settle on-chain through the HSP gateway (facilitator submits).
        data = hsp.call_settle(GATEWAY, mandate, msig, auth, asig)
        try:
            gas = estimate_gas(RPC, PROVIDER, GATEWAY, 0, data, 600_000)
            receipt = send_and_wait(RPC, PROVIDER_KEY, CHAIN_ID, GATEWAY, 0, data, gas)
        except Exception as exc:
            return self._challenge(path, amount, label, f"settlement failed: {exc}")
        tx_hash = receipt["_txHash"]

        quote = fetch_hsk_price()
        body = {
            "asset": "HSK",
            **quote,
            "servedAt": int(time.time()),
            "paidWith": {"amount": amount, "token": TOKEN, "network": f"eip155:{CHAIN_ID}", "tx": tx_hash},
        }
        response = {"success": True, "transaction": tx_hash, "network": f"eip155:{CHAIN_ID}", "payer": auth["from"]}
        return self._send(200, body, {"PAYMENT-RESPONSE": hsp.b64json(response)})


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8402"))
    print(f"provider agent {PROVIDER} listening on :{port} (chain {CHAIN_ID})", flush=True)
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
