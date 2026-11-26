// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

/// @title MandateReceiptRegistry — AgentSettle mini (HSK Chain Horizon, HSP track)
/// @notice The one small contract this project deploys to HSK Chain MAINNET
///         (chain 177). It anchors HSP payment mandates and their settlements
///         on-chain: every Payment Mandate an agent issues and every payment
///         the gateway settles leaves a hash here, turning the on-chain record
///         into an auditable financial document (the core HSP idea).
///         On testnet (chain 133) the HSP gateway writes receipts
///         automatically; on mainnet the owner records them.
contract MandateReceiptRegistry {
    struct Receipt {
        bytes32 mandateHash; // EIP-712 hash of the Payment Mandate
        address payer; // agent wallet that signed the mandate
        address payee; // agent wallet that got paid
        address token; // settlement token
        uint256 amount; // settled amount (token base units)
        bytes32 paymentRef; // EIP-3009 authorization nonce of the settlement
        uint256 settledAt; // block timestamp of the record
    }

    address public owner;
    mapping(address => bool) public isRecorder;
    Receipt[] private _receipts;
    mapping(bytes32 => uint256) public receiptOfMandate; // mandateHash => receipt id + 1

    event ReceiptRecorded(
        uint256 indexed id,
        bytes32 indexed mandateHash,
        address indexed payer,
        address payee,
        uint256 amount,
        bytes32 paymentRef
    );
    event RecorderSet(address indexed recorder, bool allowed);

    modifier onlyOwner() {
        require(msg.sender == owner, "not owner");
        _;
    }

    modifier onlyRecorder() {
        require(msg.sender == owner || isRecorder[msg.sender], "not recorder");
        _;
    }

    constructor() {
        owner = msg.sender;
    }

    function setRecorder(address recorder, bool allowed) external onlyOwner {
        isRecorder[recorder] = allowed;
        emit RecorderSet(recorder, allowed);
    }

    /// @notice Record one settled mandate. Returns the receipt id.
    function recordReceipt(
        bytes32 mandateHash,
        address payer,
        address payee,
        address token,
        uint256 amount,
        bytes32 paymentRef
    ) external onlyRecorder returns (uint256 id) {
        id = _receipts.length;
        _receipts.push(
            Receipt({
                mandateHash: mandateHash,
                payer: payer,
                payee: payee,
                token: token,
                amount: amount,
                paymentRef: paymentRef,
                settledAt: block.timestamp
            })
        );
        receiptOfMandate[mandateHash] = id + 1;
        emit ReceiptRecorded(id, mandateHash, payer, payee, amount, paymentRef);
    }

    function receiptCount() external view returns (uint256) {
        return _receipts.length;
    }

    function getReceipt(uint256 id) external view returns (Receipt memory) {
        require(id < _receipts.length, "no receipt");
        return _receipts[id];
    }
}
