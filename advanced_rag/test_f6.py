"""Test F6 — Deterministic SQL Classification."""
from app.database_comm.security import classify_sql, QuerySanitizer

def test_classify_sql():
    tests = [
        # (sql, expected_class)
        ("SELECT * FROM users", "DQL"),
        ("SELECT COUNT(*) FROM orders WHERE status = 'active'", "DQL"),
        ("WITH cte AS (SELECT * FROM t) SELECT * FROM cte", "DQL"),
        ("SHOW TABLES", "DQL"),
        ("DESCRIBE users", "DQL"),
        ("EXPLAIN SELECT 1", "DQL"),
        ("INSERT INTO users (name) VALUES ('test')", "DML"),
        ("UPDATE users SET name = 'x' WHERE id = 1", "DML"),
        ("DELETE FROM users WHERE id = 1", "DML"),
        ("CREATE TABLE test (id INT)", "DDL"),
        ("DROP TABLE test", "DDL"),
        ("ALTER TABLE users ADD COLUMN age INT", "DDL"),
        ("TRUNCATE TABLE users", "DDL"),
        ("GRANT SELECT ON users TO admin", "DCL"),
        ("", "EMPTY"),
        ("   ", "EMPTY"),
        # MULTI: two statements smuggled together
        ("SELECT 1; DROP TABLE users", "MULTI"),
        # CTE with write = DML
        ("WITH cte AS (SELECT id FROM users) DELETE FROM orders WHERE user_id IN (SELECT id FROM cte)", "DML"),
    ]
    
    passed = 0
    failed = 0
    for sql, expected in tests:
        result = classify_sql(sql)
        status = "✅" if result == expected else "❌"
        if result != expected:
            print(f"  {status} classify_sql({sql!r:.50}) = {result!r}, expected {expected!r}")
            failed += 1
        else:
            passed += 1
    
    print(f"\nclassify_sql: {passed} passed, {failed} failed")
    return failed == 0


def test_sanitizer_rejects_multi():
    """Verify QuerySanitizer.sanitize rejects MULTI statements."""
    tests_should_reject = [
        "SELECT 1; DROP TABLE users",
        "",
        "   ",
    ]
    
    passed = 0
    for sql in tests_should_reject:
        try:
            QuerySanitizer.sanitize(sql, read_only=True)
            print(f"  ❌ Expected rejection for: {sql!r:.50}")
        except ValueError as e:
            passed += 1
    
    print(f"sanitizer rejection: {passed}/{len(tests_should_reject)} correctly rejected")
    return passed == len(tests_should_reject)


def test_sanitizer_blocks_write_in_readonly():
    """Verify that a DML SQL in read-only mode is blocked by classify_sql."""
    try:
        QuerySanitizer.sanitize("DELETE FROM users WHERE id = 1", read_only=True)
        print("  ❌ Expected rejection for DELETE in read-only mode")
        return False
    except ValueError as e:
        print(f"  ✅ Correctly blocked DELETE in read-only: {e}")
        return True


def test_sanitizer_allows_select():
    """Verify that a normal SELECT still works fine."""
    try:
        result = QuerySanitizer.sanitize("SELECT * FROM users", read_only=True)
        print(f"  ✅ SELECT allowed: {result}")
        return True
    except ValueError as e:
        print(f"  ❌ SELECT incorrectly blocked: {e}")
        return False


if __name__ == "__main__":
    print("=" * 60)
    print("F6 — Deterministic SQL Classification Tests")
    print("=" * 60)
    
    all_ok = True
    all_ok &= test_classify_sql()
    all_ok &= test_sanitizer_rejects_multi()
    all_ok &= test_sanitizer_blocks_write_in_readonly()
    all_ok &= test_sanitizer_allows_select()
    
    print("\n" + "=" * 60)
    if all_ok:
        print("ALL F6 TESTS PASSED ✅")
    else:
        print("SOME TESTS FAILED ❌")
    print("=" * 60)
