@echo off
echo =======================================================
echo Starting Advanced RAG Backend API
echo =======================================================

echo.
echo WARNING: Since we are using local SQLite and local Qdrant 
echo (which use file locks), we MUST run with exactly 1 worker.
echo Using multiple workers locally will cause "database locked" crashes.
echo.

echo Activating environment (if applicable)...
REM Add any venv activation here if needed, e.g., call venv\Scripts\activate

echo Starting Uvicorn with 1 worker...
uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1 --reload

pause
