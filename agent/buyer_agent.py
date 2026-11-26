#!/usr/bin/env python3
"""Buyer agent for AgentSettle mini — the Payment Agent in the HSP flow.

Holds a wallet, issues a **Payment Mandate** (EIP-712, hard caps), and buys
resources from provider agents: on an HTTP 402 it answers with a
PAYMENT-SIGNATURE header carrying the mandate plus an EIP-3009
authorization (x402 "exact"). It never sends a transaction itself; the
gateway settles from the signed authorization alone.
"""

import json
import os
import time
import urllib.error
import urllib.request

import hsp
from chain import load_key
from ethlite import keccak256, privkey_to_address


def _get(url: str, headers: dict = None):
    req = urllib.request.Request(url, headers={"User-Agent": "agentsettle-buyer/1.0", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.status, dict(resp.headers), json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as e:
        body = e.read()
        return e.code, dict(e.headers), json.loads(body or b"{}")


class Buyer:
    def __init__(self, key_path: str, deployment: dict):
        self.key = load_key(key_path)
        self.address = privkey_to_address(self.key)
        self.dep = deployment

    def make_mandate(self, payee: str, resource_path: str, per_tx_cap: int, daily_cap: int, ttl_s: int = 3600):
        mandate = {
            "payer": self.address,
            "payee": payee,
            "token": self.dep["token"],
            "perTxCap": per_tx_cap,
            "dailyCap": daily_cap,
            "expiry": int(time.time()) + ttl_s,
            "nonce": int.from_bytes(os.urandom(8), "big"),
            "resourceId": "0x" + keccak256(resource_path.encode()).hex(),
        }
        digest = hsp.mandate_digest(mandate, self.dep["gateway"], self.dep["chainId"])
        return mandate, hsp.sign_digest(self.key, digest)

    def buy(self, url: str, resource_path: str, mandate: dict, msig: dict) -> dict:
        status, _, body = _get(url)
        if status != 402:
            return {"status": status, "body": body, "paid": False}
        challenge = body
        accepted = challenge["accepts"][0]
        amount = int(accepted["amount"])
        auth = {
            "from": self.address,
            "to": accepted["payTo"],
            "value": amount,
            "validAfter": 0,
            "validBefore": int(time.time()) + 280,
            "nonce": "0x" + os.urandom(32).hex(),
        }
        digest = hsp.transfer_auth_digest(auth, self.dep["token"], self.dep["chainId"])
        asig = hsp.sign_digest(self.key, digest)
        payload = {
            "x402Version": 2,
            "resource": {"url": resource_path},
            "accepted": accepted,
            "payload": {
                "mandate": mandate,
                "mandateSignature": msig,
                "authorization": auth,
                "authorizationSignature": asig,
            },
        }
        status, headers, body = _get(url, {"PAYMENT-SIGNATURE": hsp.b64json(payload)})
        out = {"status": status, "body": body, "paid": status == 200}
        if status == 200 and "PAYMENT-RESPONSE" in headers:
            out["paymentResponse"] = hsp.unb64json(headers["PAYMENT-RESPONSE"])
        if status == 402:
            out["error"] = body.get("error")
        return out
