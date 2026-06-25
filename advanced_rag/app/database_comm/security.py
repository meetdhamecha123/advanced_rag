"""
Database Security — credential encryption + SQL sanitization + safety analysis.

Expanded from the original read-only sanitizer to support:
  - Intent-aware validation (read vs write modes)
  - DuckDB-specific dangerous pattern blocking (COPY, LOAD, PRAGMA)
  - Risk assessment and impact analysis for DML/DDL operations
  - Safety rules for destructive operations (DELETE/UPDATE without WHERE)
  - Deterministic SQL classification via sqlparse (F6)
"""

import re
from enum import Enum
from typing import Optional
from dataclasses import dataclass, field
from cryptography.fernet import Fernet
from loguru import logger

try:
    import sqlparse
    from sqlparse.sql import Statement as _SqlparseStatement
    _HAS_SQLPARSE = True
except ImportError:
    _HAS_SQLPARSE = False
    _SqlparseStatement = None


# ── Credential Encryption ─────────────────────────────────────────────────────


class CredentialEncryptor:
    def __init__(self, key: Optional[str] = None):
        if key:
            self._fernet = Fernet(key.encode() if isinstance(key, str) else key)
        else:
            logger.warning("DB_ENCRYPTION_KEY not set — generating ephemeral key.")
            self._fernet = Fernet(Fernet.generate_key())

    def encrypt(self, plaintext: str) -> str:
        return self._fernet.encrypt(plaintext.encode()).decode()

    def decrypt(self, ciphertext: str) -> str:
        return self._fernet.decrypt(ciphertext.encode()).decode()


# ── Deterministic SQL Classification (F6) ─────────────────────────────────────
# Ported from Test_db_comm/engine.py — uses sqlparse to classify the *generated*
# SQL (not the NL question) so the LLM can never smuggle a write behind a read.

_DQL_KEYWORDS = {"SELECT", "SHOW", "DESCRIBE", "DESC", "EXPLAIN", "WITH", "VALUES", "TABLE", "PRAGMA"}
_DML_KEYWORDS = {"INSERT", "UPDATE", "DELETE", "REPLACE", "MERGE", "LOAD", "CALL",
                 "EXEC", "EXECUTE", "COPY", "UPSERT"}
_DDL_KEYWORDS = {"CREATE", "ALTER", "DROP", "TRUNCATE", "RENAME", "VACUUM", "ANALYZE", "REINDEX", "COMMENT"}
_DCL_KEYWORDS = {"GRANT", "REVOKE", "DENY"}
_TCL_KEYWORDS = {"COMMIT", "ROLLBACK", "SAVEPOINT", "START", "BEGIN", "SET", "USE"}


def _first_keyword(stmt) -> str:
    """Extract the first meaningful keyword from a sqlparse Statement."""
    if not _HAS_SQLPARSE:
        return ""
    for token in stmt.tokens:
        if token.is_whitespace:
            continue
        if token.ttype in (sqlparse.tokens.Keyword, sqlparse.tokens.Keyword.DDL,
                           sqlparse.tokens.Keyword.DML, sqlparse.tokens.Keyword.CTE):
            return token.value.upper()
        # sqlparse sometimes wraps the leading word differently
        val = str(token).strip().split()[0].upper() if str(token).strip() else ""
        if val:
            return val
    return ""


def classify_sql(sql: str) -> str:
    """
    Deterministically classify a single SQL statement using sqlparse.

    Returns one of: 'DQL', 'DML', 'DDL', 'DCL', 'TCL', 'UNKNOWN', 'EMPTY', 'MULTI'.

    'MULTI' is returned when more than one executable statement is present; we treat
    that as unsafe-by-default so the LLM cannot smuggle a write behind a read.
    """
    if not sql or not sql.strip():
        return "EMPTY"

    if not _HAS_SQLPARSE:
        # Fallback: regex-based classification when sqlparse is unavailable
        upper = sql.strip().upper()
        first_word = upper.split()[0] if upper.split() else ""
        if first_word in _DQL_KEYWORDS:
            return "DQL"
        if first_word in _DML_KEYWORDS:
            return "DML"
        if first_word in _DDL_KEYWORDS:
            return "DDL"
        if first_word in _DCL_KEYWORDS:
            return "DCL"
        if first_word in _TCL_KEYWORDS:
            return "TCL"
        return "UNKNOWN"

    statements = [s for s in sqlparse.parse(sql) if str(s).strip().rstrip(";").strip()]
    if len(statements) > 1:
        return "MULTI"
    if not statements:
        return "EMPTY"

    stmt = statements[0]
    first_kw = _first_keyword(stmt)

    # CTE special case: WITH ... SELECT is read-only; WITH ... DELETE/UPDATE is a write.
    if first_kw == "WITH":
        body = str(stmt).upper()
        if any(re.search(rf"\)\s*{w}\b", body) for w in ("INSERT", "UPDATE", "DELETE")):
            return "DML"
        return "DQL"

    if first_kw in _DQL_KEYWORDS:
        return "DQL"
    if first_kw in _DML_KEYWORDS:
        return "DML"
    if first_kw in _DDL_KEYWORDS:
        return "DDL"
    if first_kw in _DCL_KEYWORDS:
        return "DCL"
    if first_kw in _TCL_KEYWORDS:
        return "TCL"
    return "UNKNOWN"


# ── Pattern Definitions ───────────────────────────────────────────────────────

# Write operations (INSERT, UPDATE, DELETE, DDL, etc.)
_WRITE_PATTERNS = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|TRUNCATE|CREATE|REPLACE|GRANT|REVOKE|EXEC|EXECUTE|MERGE)\b",
    re.IGNORECASE,
)

# DuckDB-specific dangerous patterns — blocked in ALL modes
_DUCKDB_DANGEROUS = re.compile(
    r"\b(COPY|LOAD|PRAGMA|INSTALL|ATTACH|DETACH)\b",
    re.IGNORECASE,
)

# File I/O patterns — DuckDB can read/write arbitrary files
_FILE_IO_PATTERNS = re.compile(
    r"""
    \bCOPY\b.*\bTO\b           |   # COPY ... TO '/path'
    \bread_csv\b               |   # read_csv('/path')
    \bread_parquet\b           |   # read_parquet('/path')
    \bread_json\b              |   # read_json('/path')
    \bwrite_csv\b              |   # write_csv(...)
    \bwrite_parquet\b          |   # write_parquet(...)
    \bLOAD\b\s+\w+                 # LOAD extension_name
    """,
    re.IGNORECASE | re.VERBOSE,
)

# SQL injection patterns
_INJECTION_PATTERNS = re.compile(
    r"""
    ;\s*(DROP|DELETE|INSERT|UPDATE|ALTER|CREATE|TRUNCATE)   |   # multi-statement injection
    '--                                                     |   # comment injection
    /\*.*\*/                                                |   # block comment injection
    \bUNION\s+ALL\s+SELECT\b.*\bFROM\s+information_schema  |   # schema exfiltration
    \bsqlite_master\b                                       |   # SQLite metadata access
    \bduckdb_\w+\(\)                                            # DuckDB internal functions
    """,
    re.IGNORECASE | re.VERBOSE,
)


# ── Risk Level Enum ───────────────────────────────────────────────────────────


class RiskLevel(str, Enum):
    """Risk level for SQL operations."""
    SAFE = "safe"           # Pure SELECT
    LOW = "low"             # INSERT with WHERE, limited scope
    MEDIUM = "medium"       # UPDATE with WHERE, DELETE with WHERE
    HIGH = "high"           # DROP TABLE, DELETE without WHERE, UPDATE without WHERE
    CRITICAL = "critical"   # DROP DATABASE, TRUNCATE, multi-table operations


# ── Safety Analysis Result ────────────────────────────────────────────────────


@dataclass
class SafetyAnalysis:
    """Result of analyzing a SQL statement for safety."""
    operation: str = ""              # INSERT, UPDATE, DELETE, DROP, etc.
    target_tables: list[str] = field(default_factory=list)
    risk_level: RiskLevel = RiskLevel.SAFE
    estimated_affected_rows: Optional[int] = None
    warnings: list[str] = field(default_factory=list)
    is_safe: bool = True
    blocked_reason: Optional[str] = None


# ── Query Sanitizer ───────────────────────────────────────────────────────────


class QuerySanitizer:
    """
    SQL sanitization with intent-aware validation and DuckDB-specific protections.

    Modes:
      - read_only=True:  Only SELECT allowed (original behavior)
      - read_only=False: DML/DDL allowed after confirmation, but still blocks
                         dangerous DuckDB operations (COPY, LOAD, PRAGMA)
    """

    MAX_RESULT_ROWS = 10_000

    # ── Core Validation ───────────────────────────────────────────────────

    @staticmethod
    def is_read_only(sql: str) -> bool:
        """Check if the SQL contains only read operations."""
        return not bool(_WRITE_PATTERNS.search(sql))

    @staticmethod
    def sanitize(sql: str, read_only: bool = True) -> str:
        """
        Sanitize and validate SQL for execution.

        Args:
            sql: The SQL statement to sanitize.
            read_only: If True, block all write operations.
                       If False, allow DML/DDL but still block dangerous patterns.

        Returns:
            The sanitized SQL string.

        Raises:
            ValueError: If the SQL contains blocked patterns.
        """
        sql = sql.strip().rstrip(";")

        # ── Always blocked: DuckDB-specific dangerous operations ──────────
        QuerySanitizer._check_dangerous_patterns(sql)

        # ── Deterministic SQL classification (F6) ─────────────────────────
        sql_class = classify_sql(sql)
        if sql_class == "MULTI":
            raise ValueError(
                "Multiple SQL statements detected. Submit one statement at a time. "
                "This prevents write operations from being smuggled behind a read."
            )
        if sql_class == "EMPTY":
            raise ValueError("Empty SQL statement.")
        if sql_class == "UNKNOWN":
            raise ValueError(
                "Unrecognized SQL statement type. The query could not be classified "
                "as a known safe operation."
            )

        # ── Mode-specific checks ─────────────────────────────────────────
        if read_only:
            if sql_class not in ("DQL",):
                raise ValueError(
                    f"Write operation ({sql_class}) blocked in read-only mode. "
                    f"Only SELECT/read queries are allowed."
                )
            if not QuerySanitizer.is_read_only(sql):
                raise ValueError(
                    "Write operations blocked in read-only mode."
                )

        if not read_only:
            # Even in write mode, apply safety checks
            QuerySanitizer._check_write_safety(sql)

        # ── Auto-add LIMIT for unbounded SELECTs ─────────────────────────
        upper_sql = sql.upper()
        if "LIMIT" not in upper_sql and upper_sql.strip().startswith("SELECT"):
            sql = f"{sql} LIMIT {QuerySanitizer.MAX_RESULT_ROWS}"

        return sql

    # ── DuckDB-Specific Protections ───────────────────────────────────────

    @staticmethod
    def _check_dangerous_patterns(sql: str) -> None:
        """
        Block DuckDB-specific dangerous operations.

        These are blocked in ALL modes (read-only and write) because they
        allow arbitrary file I/O, extension loading, or database manipulation
        that bypasses the normal query path.
        """
        # Block file I/O
        if _FILE_IO_PATTERNS.search(sql):
            raise ValueError(
                "File I/O operations (COPY, read_csv, write_csv, etc.) are not allowed. "
                "Use the document upload API instead."
            )

        # Block extension loading
        if re.search(r"\bLOAD\b", sql, re.IGNORECASE):
            raise ValueError(
                "LOAD commands are not allowed. Extensions cannot be loaded via queries."
            )

        # Block PRAGMA
        if re.search(r"\bPRAGMA\b", sql, re.IGNORECASE):
            raise ValueError(
                "PRAGMA statements are not allowed."
            )

        # Block ATTACH/DETACH (prevent connecting to arbitrary databases)
        if re.search(r"\b(ATTACH|DETACH)\b", sql, re.IGNORECASE):
            raise ValueError(
                "ATTACH/DETACH operations are not allowed. "
                "Use the connection management API instead."
            )

        # Block SQL injection patterns
        if _INJECTION_PATTERNS.search(sql):
            raise ValueError(
                "Potentially dangerous SQL pattern detected."
            )

        # Block multiple statements (semicolon-separated)
        # Allow semicolons inside string literals by checking outside quotes
        stripped = re.sub(r"'[^']*'", "", sql)  # Remove string literals
        stripped = re.sub(r'"[^"]*"', "", stripped)  # Remove quoted identifiers
        if ";" in stripped:
            raise ValueError(
                "Multiple SQL statements are not allowed. Submit one statement at a time."
            )

    @staticmethod
    def _check_write_safety(sql: str) -> None:
        """
        Safety checks for write operations (DML/DDL).
        Blocks dangerous patterns even when write mode is enabled.
        """
        upper = sql.upper().strip()

        # Block DROP DATABASE — always
        if re.search(r"\bDROP\s+DATABASE\b", upper):
            raise ValueError(
                "DROP DATABASE is permanently blocked for safety."
            )

        # Block DELETE without WHERE
        if re.search(r"\bDELETE\s+FROM\b", upper) and "WHERE" not in upper:
            raise ValueError(
                "DELETE without a WHERE clause would delete all rows. "
                "Add a WHERE clause to limit the scope, or use TRUNCATE if intentional."
            )

        # Block UPDATE without WHERE
        if re.search(r"\bUPDATE\b.*\bSET\b", upper) and "WHERE" not in upper:
            raise ValueError(
                "UPDATE without a WHERE clause would modify all rows. "
                "Add a WHERE clause to limit the scope."
            )

    # ── Impact Analysis ───────────────────────────────────────────────────

    @staticmethod
    def analyze_impact(sql: str) -> SafetyAnalysis:
        """
        Analyze a SQL statement's potential impact.

        Returns a SafetyAnalysis with operation type, target tables,
        risk level, and warnings for the confirmation UI.
        """
        analysis = SafetyAnalysis()
        upper = sql.upper().strip()

        # Detect operation type
        if upper.startswith("SELECT"):
            analysis.operation = "SELECT"
            analysis.risk_level = RiskLevel.SAFE
            return analysis

        # Extract operation
        op_match = re.match(
            r"\b(INSERT|UPDATE|DELETE|DROP|CREATE|ALTER|TRUNCATE|REPLACE)\b",
            upper,
        )
        if op_match:
            analysis.operation = op_match.group(1)

        # Extract target tables
        table_patterns = [
            r"\bINSERT\s+INTO\s+(\w+(?:\.\w+)?)",
            r"\bUPDATE\s+(\w+(?:\.\w+)?)",
            r"\bDELETE\s+FROM\s+(\w+(?:\.\w+)?)",
            r"\bDROP\s+TABLE\s+(?:IF\s+EXISTS\s+)?(\w+(?:\.\w+)?)",
            r"\bCREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?(\w+(?:\.\w+)?)",
            r"\bALTER\s+TABLE\s+(\w+(?:\.\w+)?)",
            r"\bTRUNCATE\s+(?:TABLE\s+)?(\w+(?:\.\w+)?)",
        ]
        for pattern in table_patterns:
            match = re.search(pattern, upper)
            if match:
                analysis.target_tables.append(match.group(1).lower())

        # Assess risk level and generate warnings
        if analysis.operation in ("DROP",):
            analysis.risk_level = RiskLevel.HIGH
            analysis.warnings.append(
                f"⚠️ DROP will permanently remove the table and all its data"
            )

        elif analysis.operation == "TRUNCATE":
            analysis.risk_level = RiskLevel.CRITICAL
            analysis.warnings.append(
                "⚠️ TRUNCATE will delete ALL rows from the table"
            )

        elif analysis.operation == "DELETE":
            if "WHERE" not in upper:
                analysis.risk_level = RiskLevel.HIGH
                analysis.is_safe = False
                analysis.blocked_reason = "DELETE without WHERE clause"
                analysis.warnings.append(
                    "🚫 DELETE without WHERE would delete all rows"
                )
            else:
                analysis.risk_level = RiskLevel.MEDIUM
                analysis.warnings.append(
                    "⚠️ Verify the WHERE clause targets the correct rows"
                )

        elif analysis.operation == "UPDATE":
            if "WHERE" not in upper:
                analysis.risk_level = RiskLevel.HIGH
                analysis.is_safe = False
                analysis.blocked_reason = "UPDATE without WHERE clause"
                analysis.warnings.append(
                    "🚫 UPDATE without WHERE would modify all rows"
                )
            else:
                analysis.risk_level = RiskLevel.MEDIUM
                analysis.warnings.append(
                    "⚠️ Verify the WHERE clause targets the correct rows"
                )

        elif analysis.operation == "INSERT":
            analysis.risk_level = RiskLevel.LOW
            # Try to estimate row count from VALUES clause
            values_count = len(re.findall(r"\((?:[^()]*)\)", sql))
            if values_count > 0:
                analysis.estimated_affected_rows = values_count

        elif analysis.operation in ("CREATE", "ALTER"):
            analysis.risk_level = RiskLevel.MEDIUM
            analysis.warnings.append(
                "⚠️ Schema modification — verify this is intentional"
            )

        return analysis

    # ── Utility ───────────────────────────────────────────────────────────

    @staticmethod
    def mask_connection_string(conn_str: str) -> str:
        """Mask password in connection strings for safe logging."""
        return re.sub(r"(://[^:]+:)([^@]+)(@)", r"\1****\3", conn_str)
