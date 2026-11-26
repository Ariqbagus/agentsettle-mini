"""Small chain-interaction helpers shared by the AgentSettle agents."""

import json
import time

from ethlite import Rpc, keccak256, privkey_to_address, sign_legacy_tx


def load_key(path: str) -> bytes:
    with open(path) as f:
        return bytes.fromhex(f.read().strip().removeprefix("0x"))


def estimate_gas(rpc: Rpc, frm: str, to, value: int, data_hex: str, fallback: int) -> int:
    try:
        params = {"from": frm, "value": hex(value), "data": data_hex}
        if to:
            params["to"] = to
        est = int(rpc.call("eth_estimateGas", [params]), 16)
        return int(est * 1.3) + 10_000
    except Exception:
        return fallback


def send_tx(rpc: Rpc, privkey: bytes, chain_id: int, to, value: int, data_hex: str, gas_limit: int) -> str:
    """Sign and broadcast a legacy tx; returns the tx hash (no waiting)."""
    frm = privkey_to_address(privkey)
    nonce = rpc.get_transaction_count(frm)
    gas_price = rpc.gas_price()
    raw = sign_legacy_tx(
        privkey,
        nonce=nonce,
        gas_price=gas_price,
        gas_limit=gas_limit,
        to=to,
        value=value,
        data=bytes.fromhex(data_hex[2:]) if data_hex else b"",
        chain_id=chain_id,
    )
    try:
        return rpc.send_raw(raw)
    except RuntimeError as e:
        # Rpc.call retries the HTTP POST on connection errors. If the first
        # attempt actually reached the node, the retry of the identical raw
        # tx comes back as "nonce too low" / "already known" even though the
        # tx landed. Recover by looking up the local tx hash on-chain.
        msg = str(e)
        if "nonce too low" in msg or "already known" in msg:
            tx_hash = "0x" + keccak256(raw).hex()
            try:
                rpc.wait_receipt(tx_hash, timeout_s=60)
                return tx_hash
            except Exception:
                pass
        raise


def send_and_wait(rpc: Rpc, privkey: bytes, chain_id: int, to, value: int, data_hex: str, gas_limit: int) -> dict:
    tx = send_tx(rpc, privkey, chain_id, to, value, data_hex, gas_limit)
    receipt = rpc.wait_receipt(tx, timeout_s=240)
    if receipt is None:
        raise RuntimeError(f"tx {tx} not mined in time")
    if int(receipt["status"], 16) != 1:
        raise RuntimeError(f"tx {tx} reverted")
    receipt["_txHash"] = tx
    return receipt


def deploy_contract(rpc: Rpc, privkey: bytes, chain_id: int, bytecode_hex: str, ctor_args_hex: str = "") -> dict:
    frm = privkey_to_address(privkey)
    data = bytecode_hex + ctor_args_hex
    gas = estimate_gas(rpc, frm, None, 0, data, 3_000_000)
    receipt = send_and_wait(rpc, privkey, chain_id, None, 0, data, gas)
    return {"address": receipt["contractAddress"], "txHash": receipt["_txHash"], "gasUsed": int(receipt["gasUsed"], 16)}


def eth_call(rpc: Rpc, to: str, data_hex: str) -> str:
    return rpc.eth_call(to, data_hex)


def load_deployment(path: str) -> dict:
    with open(path) as f:
        return json.load(f)


def wait_for(predicate, timeout_s=120, poll_s=2.0, desc="condition"):
    start = time.time()
    while time.time() - start < timeout_s:
        out = predicate()
        if out:
            return out
        time.sleep(poll_s)
    raise TimeoutError(f"timed out waiting for {desc}")
