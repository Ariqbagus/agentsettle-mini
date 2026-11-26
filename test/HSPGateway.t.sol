// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Test} from "forge-std/Test.sol";
import {TestUSD} from "../src/TestUSD.sol";
import {MandateReceiptRegistry} from "../src/MandateReceiptRegistry.sol";
import {HSPGateway} from "../src/HSPGateway.sol";

contract HSPGatewayTest is Test {
    TestUSD token;
    MandateReceiptRegistry registry;
    HSPGateway gateway;

    uint256 payerKey = 0xB0B;
    uint256 payeeKey = 0xCAFE;
    address payer;
    address payee;
    address facilitator = address(0xFACC);

    bytes32 resourceId = keccak256("https://provider.example/price-feed?asset=HSK");

    function setUp() public {
        payer = vm.addr(payerKey);
        payee = vm.addr(payeeKey);
        token = new TestUSD();
        registry = new MandateReceiptRegistry();
        gateway = new HSPGateway(address(registry));
        registry.setRecorder(address(gateway), true);
        // fund the payer agent with settlement tokens
        vm.prank(payer);
        token.mint(100_000_000); // 100 tUSD
    }

    function _mandate(uint256 perTxCap, uint256 dailyCap, uint256 expiry)
        internal
        view
        returns (HSPGateway.Mandate memory)
    {
        return HSPGateway.Mandate({
            payer: payer,
            payee: payee,
            token: address(token),
            perTxCap: perTxCap,
            dailyCap: dailyCap,
            expiry: expiry,
            nonce: 1,
            resourceId: resourceId
        });
    }

    function _sig(uint256 key, bytes32 digest) internal pure returns (HSPGateway.Signature memory) {
        (uint8 v, bytes32 r, bytes32 s) = vm.sign(key, digest);
        return HSPGateway.Signature({v: v, r: r, s: s});
    }

    function _prepared(HSPGateway.Mandate memory m, uint256 value, bytes32 authNonce)
        internal
        view
        returns (HSPGateway.Signature memory msig, HSPGateway.Authorization memory a)
    {
        msig = _sig(payerKey, gateway.mandateDigest(m));
        bytes32 structHash = keccak256(
            abi.encode(
                token.TRANSFER_WITH_AUTHORIZATION_TYPEHASH(), payer, payee, value, 0, block.timestamp + 280, authNonce
            )
        );
        bytes32 digest = keccak256(abi.encodePacked("\x19\x01", token.DOMAIN_SEPARATOR(), structHash));
        HSPGateway.Signature memory asig = _sig(payerKey, digest);
        a = HSPGateway.Authorization({
            value: value,
            validAfter: 0,
            validBefore: block.timestamp + 280,
            nonce: authNonce,
            v: asig.v,
            r: asig.r,
            s: asig.s
        });
    }

    function _settle(HSPGateway.Mandate memory m, uint256 value, bytes32 authNonce) internal {
        (HSPGateway.Signature memory msig, HSPGateway.Authorization memory a) = _prepared(m, value, authNonce);
        vm.prank(facilitator);
        gateway.settle(m, msig, a);
    }

    function test_SettleHappyPath() public {
        HSPGateway.Mandate memory m = _mandate(2_000_000, 5_000_000, block.timestamp + 1 hours);
        _settle(m, 1_500_000, bytes32(uint256(101)));
        assertEq(token.balanceOf(payee), 1_500_000);
        assertEq(token.balanceOf(payer), 100_000_000 - 1_500_000);
        assertEq(registry.receiptCount(), 1);
        MandateReceiptRegistry.Receipt memory rc = registry.getReceipt(0);
        assertEq(rc.payer, payer);
        assertEq(rc.payee, payee);
        assertEq(rc.amount, 1_500_000);
        assertEq(rc.mandateHash, gateway.mandateDigest(m));
    }

    function test_PerTxCapEnforced() public {
        HSPGateway.Mandate memory m = _mandate(2_000_000, 50_000_000, block.timestamp + 1 hours);
        HSPGateway.Signature memory dummy = HSPGateway.Signature({v: 27, r: bytes32(0), s: bytes32(0)});
        (bool ok, string memory reason) = gateway.checkSettle(m, dummy, 3_000_000);
        assertTrue(!ok);
        assertEq(reason, "invalid mandate signature"); // signature checked first with dummy sig
        HSPGateway.Signature memory msig = _sig(payerKey, gateway.mandateDigest(m));
        (ok, reason) = gateway.checkSettle(m, msig, 3_000_000);
        assertTrue(!ok);
        assertEq(reason, "amount exceeds per-transaction cap");
        (HSPGateway.Signature memory s2, HSPGateway.Authorization memory a2) = _prepared(m, 3_000_000, bytes32(uint256(102)));
        vm.expectRevert("amount exceeds per-transaction cap");
        gateway.settle(m, s2, a2);
    }

    function test_DailyCapEnforced() public {
        HSPGateway.Mandate memory m = _mandate(2_000_000, 5_000_000, block.timestamp + 1 hours);
        _settle(m, 1_500_000, bytes32(uint256(201)));
        _settle(m, 1_500_000, bytes32(uint256(202)));
        _settle(m, 1_500_000, bytes32(uint256(203)));
        assertEq(token.balanceOf(payee), 4_500_000);
        (HSPGateway.Signature memory s4, HSPGateway.Authorization memory a4) = _prepared(m, 1_500_000, bytes32(uint256(204)));
        vm.expectRevert("amount exceeds daily cap");
        gateway.settle(m, s4, a4);
    }

    function test_ExpiredMandateRejected() public {
        HSPGateway.Mandate memory m = _mandate(2_000_000, 5_000_000, block.timestamp + 10);
        (HSPGateway.Signature memory s, HSPGateway.Authorization memory a) = _prepared(m, 1_000_000, bytes32(uint256(301)));
        vm.warp(block.timestamp + 11);
        vm.expectRevert("mandate expired");
        gateway.settle(m, s, a);
    }

    function test_ForeignSignatureRejected() public {
        HSPGateway.Mandate memory m = _mandate(2_000_000, 5_000_000, block.timestamp + 1 hours);
        HSPGateway.Signature memory msig = _sig(payeeKey, gateway.mandateDigest(m)); // wrong signer
        HSPGateway.Authorization memory a = HSPGateway.Authorization({
            value: 1_000_000,
            validAfter: 0,
            validBefore: block.timestamp + 280,
            nonce: bytes32(uint256(401)),
            v: 27,
            r: bytes32(0),
            s: bytes32(0)
        });
        vm.expectRevert("invalid mandate signature");
        gateway.settle(m, msig, a);
    }

    function test_RegistryOwnerOnlyRecorder() public {
        vm.prank(address(0xBEEF)); // neither owner nor recorder
        vm.expectRevert("not recorder");
        registry.recordReceipt(bytes32(uint256(1)), payer, payee, address(token), 1, bytes32(uint256(2)));
    }
}
