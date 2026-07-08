"""Execution Store — tracks MCP workflow execution state."""
import uuid, time, json, hashlib
from typing import Optional
from loguru import logger
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

class ExecutionStore:
    async def create(self, user_id, prompt, workflow_plan, db, execution_id=""):
        from app.db.models import MCPExecution
        if not execution_id: execution_id = str(uuid.uuid4())[:8]
        execution = MCPExecution(execution_id=execution_id, user_id=user_id, prompt=prompt, workflow_plan=json.dumps(workflow_plan), status="pending")
        db.add(execution); await db.commit()
        logger.info(f"📋 Created MCP execution {execution_id} for {user_id}")
        return execution_id

    async def update_status(self, execution_id, status, db):
        from app.db.models import MCPExecution
        stmt = update(MCPExecution).where(MCPExecution.execution_id == execution_id).values(status=status)
        await db.execute(stmt); await db.commit()

    async def complete(self, execution_id, result, db):
        from app.db.models import MCPExecution
        from datetime import datetime, timezone
        stmt = update(MCPExecution).where(MCPExecution.execution_id == execution_id).values(status="completed", result=json.dumps(result), completed_at=datetime.now(timezone.utc))
        await db.execute(stmt); await db.commit()

    async def fail(self, execution_id, error, db):
        from app.db.models import MCPExecution
        from datetime import datetime, timezone
        stmt = update(MCPExecution).where(MCPExecution.execution_id == execution_id).values(status="failed", result=json.dumps({"error": error}), completed_at=datetime.now(timezone.utc))
        await db.execute(stmt); await db.commit()

    async def get(self, execution_id, db):
        from app.db.models import MCPExecution
        stmt = select(MCPExecution).where(MCPExecution.execution_id == execution_id)
        result = await db.execute(stmt)
        e = result.scalar_one_or_none()
        if not e: return None
        return {"execution_id": e.execution_id, "user_id": e.user_id, "prompt": e.prompt, "status": e.status, "result": json.loads(e.result) if e.result else None, "created_at": e.created_at.isoformat() if e.created_at else "", "completed_at": e.completed_at.isoformat() if e.completed_at else ""}

    async def get_history(self, user_id, limit=20, db=None):
        from app.db.models import MCPExecution
        stmt = select(MCPExecution).where(MCPExecution.user_id == user_id).order_by(MCPExecution.created_at.desc()).limit(limit)
        result = await db.execute(stmt)
        return [{"execution_id": e.execution_id, "prompt": e.prompt, "status": e.status, "created_at": e.created_at.isoformat() if e.created_at else "", "completed_at": e.completed_at.isoformat() if e.completed_at else ""} for e in result.scalars().all()]

    async def get_failures(self, limit=50, db=None):
        """Recent FAILED executions with their tool/action/params + real error, for a
        failure-pattern view ('which tool, which action, which error keeps failing')."""
        from app.db.models import MCPExecution
        stmt = select(MCPExecution).where(MCPExecution.status == "failed").order_by(
            MCPExecution.created_at.desc()).limit(limit)
        result = await db.execute(stmt)
        out = []
        for e in result.scalars().all():
            try:
                plan = json.loads(e.workflow_plan) if e.workflow_plan else []
            except Exception:
                plan = []
            try:
                err = (json.loads(e.result) or {}).get("error") if e.result else None
            except Exception:
                err = e.result
            first = plan[0] if plan else {}
            out.append({
                "execution_id": e.execution_id,
                "provider": first.get("provider"), "action": first.get("action"),
                "params": first.get("params"), "error": err, "prompt": e.prompt,
                "created_at": e.created_at.isoformat() if e.created_at else "",
            })
        return out

    async def log_action(self, execution_id, user_id, provider, action, confirmed, result_status, db):
        from app.db.models import MCPAuditLog
        params_hash = hashlib.sha256(f"{provider}:{action}:{execution_id}".encode()).hexdigest()[:16]
        log = MCPAuditLog(execution_id=execution_id, user_id=user_id, provider=provider, action=action, params_hash=params_hash, confirmed=confirmed, result_status=result_status)
        db.add(log); await db.commit()
