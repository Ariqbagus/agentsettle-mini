// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {MandateReceiptRegistry} from "./MandateReceiptRegistry.sol";

interface IERC3009 {
    function transferWithAuthorization(
        address from,
        address to,
        uint256 value,
        uint256 validAfter,
        uint256 validBefore,
        bytes32 nonce,
        uint8 v,
        bytes32 r,
        bytes32 s
    ) external;
}

/// @title HSPGateway — AgentSettle mini (HSK Chain Horizon, HSP track)
/// @notice A settlement gateway implementing the HSP payment pattern on
///         HSK Chain: a Payment Agent (buyer) signs a **Payment Mandate**
///         (EIP-712) that carries hard spending caps; the gateway verifies
///         the mandate and the payer's EIP-3009 authorization (the x402
///         "exact" scheme HSP is compatible with), executes the payment
///         on-chain, and writes an auditable receipt to the registry.
///         The payer never sends a transaction and pays no gas.
contract HSPGateway {
    /// @notice A Payment Mandate: a standing, capped payment authorization
    ///         issued by the paying agent's wallet.
    struct Mandate {
        address payer;
        address payee;
        address token;
        uint256 perTxCap; // max amount per single payment
        uint256 dailyCap; // max total amount per day
        uint256 expiry; // unix timestamp, mandate invalid after this
        uint256 nonce; // unique per mandate
        bytes32 resourceId; // hash identifying the resource/service paid for
    }

    /// @notice An EIP-3009 authorization signed by the payer (x402 "exact").
    struct Authorization {
        uint256 value;
        uint256 validAfter;
        uint256 validBefore;
        bytes32 nonce;
        uint8 v;
        bytes32 r;
        bytes32 s;
    }

    /// @notice A raw ECDSA signature triple.
    struct Signature {
        uint8 v;
        bytes32 r;
        bytes32 s;
    }

    bytes32 public constant MANDATE_TYPEHASH = keccak256(
        "Mandate(address payer,address payee,address token,uint256 perTxCap,uint256 dailyCap,uint256 expiry,uint256 nonce,bytes32 resourceId)"
    );
    bytes32 public constant DOMAIN_TYPEHASH =
        keccak256("EIP712Domain(string name,string version,uint256 chainId,address verifyingContract)");
    bytes32 public immutable DOMAIN_SEPARATOR;

    MandateReceiptRegistry public immutable registry;

    /// @dev mandate digest => amount already settled under it today
    mapping(bytes32 => uint256) public spentInDay;
    /// @dev mandate digest => the day index `spentInDay` refers to
    mapping(bytes32 => uint256) public spentDay;

    event PaymentSettled(
        bytes32 indexed mandateHash, address indexed payer, address indexed payee, uint256 value, bytes32 paymentRef
    );

    constructor(address registry_) {
        registry = MandateReceiptRegistry(registry_);
        DOMAIN_SEPARATOR = keccak256(
            abi.encode(
                DOMAIN_TYPEHASH,
                keccak256(bytes("AgentSettle HSP Gateway")),
                keccak256(bytes("1")),
                block.chainid,
                address(this)
            )
        );
    }

    /// @notice The EIP-712 digest of a mandate (its on-chain identity).
    function mandateDigest(Mandate calldata m) public view returns (bytes32) {
        bytes32 structHash = keccak256(
            abi.encode(
                MANDATE_TYPEHASH, m.payer, m.payee, m.token, m.perTxCap, m.dailyCap, m.expiry, m.nonce, m.resourceId
            )
        );
        return keccak256(abi.encodePacked("\x19\x01", DOMAIN_SEPARATOR, structHash));
    }

    /// @notice True when `sig` is the mandate payer's signature over the mandate.
    function verifyMandate(Mandate calldata m, Signature calldata sig) public view returns (bool) {
        return ecrecover(mandateDigest(m), sig.v, sig.r, sig.s) == m.payer;
    }

    /// @notice Read-only pre-flight of a settlement (the x402 /verify step):
    ///         returns (true, "") when `settle` would accept the payment.
    function checkSettle(Mandate calldata m, Signature calldata sig, uint256 value)
        public
        view
        returns (bool ok, string memory reason)
    {
        if (!verifyMandate(m, sig)) return (false, "invalid mandate signature");
        if (block.timestamp > m.expiry) return (false, "mandate expired");
        if (value == 0) return (false, "zero value");
        if (value > m.perTxCap) return (false, "amount exceeds per-transaction cap");
        bytes32 digest = mandateDigest(m);
        uint256 day = block.timestamp / 1 days;
        uint256 spent = spentDay[digest] == day ? spentInDay[digest] : 0;
        if (spent + value > m.dailyCap) return (false, "amount exceeds daily cap");
        return (true, "");
    }

    /// @notice Verify mandate + authorization and execute the payment.
    /// @param m     the Payment Mandate issued by the payer
    /// @param msig  payer's EIP-712 signature over the mandate
    /// @param a     payer's signed EIP-3009 authorization (value, validity
    ///              window, nonce, signature)
    function settle(Mandate calldata m, Signature calldata msig, Authorization calldata a) external {
        (bool ok, string memory reason) = checkSettle(m, msig, a.value);
        require(ok, reason);

        bytes32 digest = mandateDigest(m);
        uint256 day = block.timestamp / 1 days;
        if (spentDay[digest] != day) {
            spentDay[digest] = day;
            spentInDay[digest] = 0;
        }
        spentInDay[digest] += a.value;

        // The gateway submits the payer's signed authorization; funds move
        // payer -> payee inside the token contract (EIP-3009).
        IERC3009(m.token).transferWithAuthorization(
            m.payer, m.payee, a.value, a.validAfter, a.validBefore, a.nonce, a.v, a.r, a.s
        );

        registry.recordReceipt(digest, m.payer, m.payee, m.token, a.value, a.nonce);
        emit PaymentSettled(digest, m.payer, m.payee, a.value, a.nonce);
    }
}
