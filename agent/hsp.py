"""HSP (HashKey Settlement Protocol) payment helpers for AgentSettle mini.

Implements the off-chain half of the HSP flow on top of ethlite.py:

  * Payment Mandate — an EIP-712 structure signed by the paying agent's
    wallet, carrying hard spending caps (per-transaction and daily), an
    expiry and the resource it pays for. Mirrors `HSPGateway.Mandate`.
  * x402 "exact" payment payloads — HTTP 402 challenges (PAYMENT-REQUIRED)
    and signed retries (PAYMENT-SIGNATURE) whose on-chain leg is an
    EIP-3009 `transferWithAuthorization`, exactly the scheme HSP builds on.
  * ABI encoders for the gateway / registry / token calls the agents make.

Pure stdlib. Keys are always read from files by the callers, never logged.
"""

import base64
import json

from ethlite import abi_address, abi_uint, ecdsa_sign, keccak256, selector

# ---------------------------------------------------------------- EIP-712

DOMAIN_TYPEHASH = keccak256(
    b"EIP712Domain(string name,string version,uint256 chainId,address verifyingContract)"
)
MANDATE_TYPEHASH = keccak256(
    b"Mandate(address payer,address payee,address token,uint256 perTxCap,uint256 dailyCap,uint256 expiry,uint256 nonce,bytes32 resourceId)"
)
TRANSFER_WITH_AUTHORIZATION_TYPEHASH = keccak256(
    b"TransferWithAuthorization(address from,address to,uint256 value,uint256 validAfter,uint256 validBefore,bytes32 nonce)"
)


def _b32(hexstr: str) -> bytes:
    h = hexstr[2:] if hexstr.startswith("0x") else hexstr
    return bytes.fromhex(h.rjust(64, "0"))


def domain_separator(name: str, version: str, chain_id: int, contract: str) -> bytes:
    return keccak256(
        DOMAIN_TYPEHASH
        + keccak256(name.encode())
        + keccak256(version.encode())
        + abi_uint(chain_id)
        + abi_address(contract)
    )


def mandate_struct_hash(m: dict) -> bytes:
    return keccak256(
        MANDATE_TYPEHASH
        + abi_address(m["payer"])
        + abi_address(m["payee"])
        + abi_address(m["token"])
        + abi_uint(m["perTxCap"])
        + abi_uint(m["dailyCap"])
        + abi_uint(m["expiry"])
        + abi_uint(m["nonce"])
        + _b32(m["resourceId"])
    )


def mandate_digest(m: dict, gateway: str, chain_id: int) -> bytes:
    sep = domain_separator("AgentSettle HSP Gateway", "1", chain_id, gateway)
    return keccak256(b"\x19\x01" + sep + mandate_struct_hash(m))


def transfer_auth_digest(a: dict, token: str, chain_id: int) -> bytes:
    sep = domain_separator("Test USD", "1", chain_id, token)
    struct_hash = keccak256(
        TRANSFER_WITH_AUTHORIZATION_TYPEHASH
        + abi_address(a["from"])
        + abi_address(a["to"])
        + abi_uint(a["value"])
        + abi_uint(a["validAfter"])
        + abi_uint(a["validBefore"])
        + _b32(a["nonce"])
    )
    return keccak256(b"\x19\x01" + sep + struct_hash)


def sign_digest(privkey: bytes, digest: bytes) -> dict:
    """ECDSA-sign a 32-byte digest; returns {v, r, s} with v in {27, 28}."""
    recid, r, s = ecdsa_sign(privkey, digest)
    return {"v": recid + 27, "r": "0x%064x" % r, "s": "0x%064x" % s}


# ------------------------------------------------------------ ABI encoding
# All gateway structs are static types, so calldata is a plain concat of
# 32-byte words in declaration order.

def enc_mandate(m: dict) -> bytes:
    return (
        abi_address(m["payer"])
        + abi_address(m["payee"])
        + abi_address(m["token"])
        + abi_uint(m["perTxCap"])
        + abi_uint(m["dailyCap"])
        + abi_uint(m["expiry"])
        + abi_uint(m["nonce"])
        + _b32(m["resourceId"])
    )


def enc_signature(sig: dict) -> bytes:
    return abi_uint(sig["v"]) + _b32(sig["r"]) + _b32(sig["s"])


def enc_authorization(a: dict, sig: dict) -> bytes:
    return (
        abi_uint(a["value"])
        + abi_uint(a["validAfter"])
        + abi_uint(a["validBefore"])
        + _b32(a["nonce"])
        + abi_uint(sig["v"])
        + _b32(sig["r"])
        + _b32(sig["s"])
    )


def call_settle(gateway: str, m: dict, msig: dict, a: dict, asig: dict) -> str:
    data = (
        selector(
            "settle((address,address,address,uint256,uint256,uint256,uint256,bytes32),(uint8,bytes32,bytes32),(uint256,uint256,uint256,bytes32,uint8,bytes32,bytes32))"
        )
        + enc_mandate(m)
        + enc_signature(msig)
        + enc_authorization(a, asig)
    )
    return "0x" + data.hex()


def call_check_settle(m: dict, msig: dict, value: int) -> str:
    data = (
        selector("checkSettle((address,address,address,uint256,uint256,uint256,uint256,bytes32),(uint8,bytes32,bytes32),uint256)")
        + enc_mandate(m)
        + enc_signature(msig)
        + abi_uint(value)
    )
    return "0x" + data.hex()


def call_mandate_digest(m: dict) -> str:
    data = selector("mandateDigest((address,address,address,uint256,uint256,uint256,uint256,bytes32))") + enc_mandate(m)
    return "0x" + data.hex()


def call_balance_of(owner: str) -> str:
    return "0x" + (selector("balanceOf(address)") + abi_address(owner)).hex()


def call_transfer(to: str, amount: int) -> str:
    return "0x" + (selector("transfer(address,uint256)") + abi_address(to) + abi_uint(amount)).hex()


def call_mint(amount: int) -> str:
    return "0x" + (selector("mint(uint256)") + abi_uint(amount)).hex()


def call_receipt_count() -> str:
    return "0x" + selector("receiptCount()").hex()


def call_get_receipt(idx: int) -> str:
    return "0x" + (selector("getReceipt(uint256)") + abi_uint(idx)).hex()


def decode_check_settle(ret_hex: str):
    """checkSettle returns (bool, string) — dynamic, so parse the ABI blob."""
    raw = bytes.fromhex(ret_hex[2:])
    ok = int.from_bytes(raw[0:32], "big") != 0
    off = int.from_bytes(raw[32:64], "big")
    ln = int.from_bytes(raw[off : off + 32], "big")
    reason = raw[off + 32 : off + 32 + ln].decode("utf-8", "replace")
    return ok, reason


def decode_receipt(ret_hex: str) -> dict:
    raw = bytes.fromhex(ret_hex[2:])
    words = [raw[i : i + 32] for i in range(0, 7 * 32, 32)]
    addr = lambda w: "0x" + w[-20:].hex()
    return {
        "mandateHash": "0x" + words[0].hex(),
        "payer": addr(words[1]),
        "payee": addr(words[2]),
        "token": addr(words[3]),
        "amount": int.from_bytes(words[4], "big"),
        "paymentRef": "0x" + words[5].hex(),
        "settledAt": int.from_bytes(words[6], "big"),
    }


# ------------------------------------------------------------------- x402

def b64json(obj) -> str:
    return base64.b64encode(json.dumps(obj).encode()).decode()


def unb64json(s: str):
    return json.loads(base64.b64decode(s.encode()))
