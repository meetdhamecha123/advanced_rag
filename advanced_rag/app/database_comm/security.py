import re
from typing import Optional
from cryptography.fernet import Fernet
from loguru import logger


class CredentialEncryptor:
    def __init__(self, key: Optional[str] = None):
        if key:
            self._fernet = Fernet(key.encode() if isinstance(key, str) else key)
        else:
            logger.warning("DB_ENCRYPTION_KEY not set ??? generating ephemeral key.")
            self._fernet = Fernet(Fernet.generate_key())

    def encrypt(self, plaintext: str) -> str:
        return self._fernet.encrypt(plaintext.encode()).decode()

    def decrypt(self, ciphertext: str) -> str:
        return self._fernet.decrypt(ciphertext.encode()).decode()


_WRITE_PATTERNS = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|TRUNCATE|CREATE|REPLACE|GRANT|REVOKE|EXEC|EXECUTE|MERGE)\b",
    re.IGNORECASE,
)


class QuerySanitizer:
    MAX_RESULT_ROWS = 10_000

    @staticmethod
    def is_read_only(sql: str) -> bool:
        return not bool(_WRITE_PATTERNS.search(sql))

    @staticmethod
    def sanitize(sql: str, read_only: bool = True) -> str:
        sql = sql.strip().rstrip(";")
        if read_only and not QuerySanitizer.is_read_only(sql):
            raise ValueError(
                "Write operations blocked in read-only mode."
            )
        upper_sql = sql.upper()
        if "LIMIT" not in upper_sql and upper_sql.strip().startswith("SELECT"):
            sql = f"{sql} LIMIT {QuerySanitizer.MAX_RESULT_ROWS}"
        return sql

    @staticmethod
    def mask_connection_string(conn_str: str) -> str:
        return re.sub(r"(://[^:]+:)([^@]+)(@)", r"\1****\3", conn_str)
