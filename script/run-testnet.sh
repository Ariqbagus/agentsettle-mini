#!/usr/bin/env bash
# AgentSettle mini — full testnet run (HSK Chain testnet, chain 133).
#
# Prerequisite: the deployer wallet (~/.keys/hsk-chain.key,
# 0x926ae39e5581a930fb1710c7A313702b41Af9c4A) holds testnet HSK from the
# official faucet (https://faucet.hskchain.net/faucet — enter the deployer
# address, solve the reCAPTCHA, "Send Me 1 HSK"; 1 HSK is ~250x the
# ~0.004 HSK this whole run consumes).
#
# Then this single command deploys the stack and runs the end-to-end demo.
set -euo pipefail
cd "$(dirname "$0")/.."
export PATH="$HOME/.foundry/bin:$PATH"

forge build
python3 agent/deploy.py \
  --rpc https://testnet.hsk.xyz --chain-id 133 \
  --deployer-key ~/.keys/hsk-chain.key \
  --buyer-key .keys/buyer.key --provider-key .keys/provider.key \
  --out deployment.json
python3 agent/run_demo.py \
  --deployment deployment.json \
  --buyer-key .keys/buyer.key --provider-key .keys/provider.key \
  --out demo-results.json
echo "TESTNET RUN COMPLETE — see deployment.json and demo-results.json"
