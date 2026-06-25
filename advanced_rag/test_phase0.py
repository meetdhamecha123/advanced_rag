import asyncio
from app.database_comm.metadata_store import init_db, log_query, get_history, get_query, add_glossary_term, get_glossary, delete_glossary_term
import logging

logging.basicConfig(level=logging.INFO)

async def test():
    # Test initialization
    print("Testing DB initialization...")
    init_db()
    
    # Test logging a query
    print("Testing log_query...")
    await log_query("test_conn", "test_session", "What is life?", "SELECT 42;", "completed", 1, [{"42": 42}], "read", "SELECT", 12.5)
    
    # Test getting history
    print("Testing get_history...")
    history = await get_history("test_conn")
    print(f"History: {history}")
    
    # Test getting specific query
    print("Testing get_query...")
    query_id = history[0]["id"]
    query = await get_query(query_id, "test_conn")
    print(f"Query: {query}")
    
    # Test glossary
    print("Testing glossary...")
    await add_glossary_term("test_conn", "ROI", "Return on Investment")
    glossary = await get_glossary("test_conn")
    print(f"Glossary: {glossary}")
    
    await delete_glossary_term("test_conn", "ROI")
    glossary_after = await get_glossary("test_conn")
    print(f"Glossary after deletion: {glossary_after}")
    
    print("Phase 0 tests passed successfully.")

if __name__ == "__main__":
    asyncio.run(test())
