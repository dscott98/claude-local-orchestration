from fastapi import FastAPI, HTTPException, BackgroundTasks
from fastapi.responses import JSONResponse
from contextlib import asynccontextmanager
import os
import json
import logging
from typing import List, Optional
from datetime import datetime

from models import (
    Task, TaskSubmission, TaskStatus, TaskType,
    Worker, WorkerStatus, WorkerHeartbeat,
    TaskResult
)
from task_manager import TaskManager

# Configure logging
logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Global task manager instance
task_manager = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Manage application lifecycle"""
    global task_manager
    
    # Startup
    redis_url = os.getenv("REDIS_URL", "redis://localhost:6379")
    task_manager = TaskManager(redis_url)
    await task_manager.connect()
    logger.info("Orchestrator started")
    
    yield
    
    # Shutdown
    await task_manager.disconnect()
    logger.info("Orchestrator stopped")


# Create FastAPI app
app = FastAPI(
    title="Claude Orchestration API",
    description="Orchestrate multiple Claude Code instances for parallel task processing",
    version="1.0.0",
    lifespan=lifespan
)


@app.get("/")
async def root():
    """Health check endpoint"""
    return {
        "status": "healthy",
        "service": "claude-orchestrator",
        "timestamp": datetime.utcnow().isoformat()
    }


@app.post("/tasks/submit")
async def submit_task(submission: TaskSubmission) -> dict:
    """Submit a new task for processing"""
    try:
        # Create task from submission
        task = Task(
            type=submission.type,
            description=submission.description,
            files=submission.files or [],
            context=submission.context or {}
        )
        
        # Submit to task manager
        task_id = await task_manager.submit_task(task)
        
        return {
            "task_id": task_id,
            "status": "submitted",
            "message": f"Task submitted successfully with ID {task_id}"
        }
    except Exception as e:
        logger.error(f"Error submitting task: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/tasks/{task_id}")
async def get_task_status(task_id: str) -> dict:
    """Get the status of a specific task"""
    try:
        task = await task_manager.get_task_status(task_id)
        
        if not task:
            raise HTTPException(status_code=404, detail="Task not found")
        
        # Calculate progress
        total_subtasks = len(task.subtasks)
        completed_subtasks = sum(1 for st in task.subtasks if st.status == TaskStatus.COMPLETED)
        progress = (completed_subtasks / total_subtasks * 100) if total_subtasks > 0 else 0
        
        return {
            "task_id": task.id,
            "type": task.type,
            "description": task.description,
            "status": task.status,
            "progress": f"{progress:.1f}%",
            "subtasks": [
                {
                    "id": st.id,
                    "description": st.description,
                    "status": st.status,
                    "assigned_worker": st.assigned_worker,
                    "files": st.files
                }
                for st in task.subtasks
            ],
            "created_at": task.created_at.isoformat(),
            "completed_at": task.completed_at.isoformat() if task.completed_at else None
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting task status: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/tasks")
async def list_tasks(status: Optional[TaskStatus] = None) -> dict:
    """List all tasks with optional status filter"""
    try:
        # Get all tasks from Redis
        tasks = []
        task_data = await task_manager.redis_client.hgetall(task_manager.task_store)
        
        for task_id, task_json in task_data.items():
            task = Task.model_validate_json(task_json)
            if status is None or task.status == status:
                tasks.append({
                    "id": task.id,
                    "type": task.type,
                    "description": task.description,
                    "status": task.status,
                    "created_at": task.created_at.isoformat()
                })
        
        return {
            "total": len(tasks),
            "tasks": tasks
        }
    except Exception as e:
        logger.error(f"Error listing tasks: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/workers/register")
async def register_worker(worker_id: str) -> dict:
    """Register a new worker"""
    try:
        worker = Worker(
            id=worker_id,
            status=WorkerStatus.IDLE,
            capabilities=[TaskType.FILE_TASK, TaskType.FUNCTION_TASK, TaskType.TEST_TASK, TaskType.REVIEW_TASK]
        )
        
        await task_manager.register_worker(worker)
        
        return {
            "worker_id": worker_id,
            "status": "registered",
            "message": f"Worker {worker_id} registered successfully"
        }
    except Exception as e:
        logger.error(f"Error registering worker: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/workers/{worker_id}/heartbeat")
async def worker_heartbeat(worker_id: str, heartbeat: WorkerHeartbeat) -> dict:
    """Receive heartbeat from a worker"""
    try:
        await task_manager.update_worker_status(
            worker_id,
            heartbeat.status,
            heartbeat.current_task
        )
        
        return {"status": "ok", "timestamp": datetime.utcnow().isoformat()}
    except Exception as e:
        logger.error(f"Error processing heartbeat: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/workers/status")
async def get_workers_status() -> dict:
    """Get status of all registered workers"""
    try:
        workers = await task_manager.get_workers_status()
        
        return {
            "total": len(workers),
            "workers": [
                {
                    "id": w.id,
                    "status": w.status,
                    "current_task": w.current_task,
                    "tasks_completed": w.tasks_completed,
                    "tasks_failed": w.tasks_failed,
                    "last_heartbeat": w.last_heartbeat.isoformat()
                }
                for w in workers
            ]
        }
    except Exception as e:
        logger.error(f"Error getting workers status: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/workers/{worker_id}/next-task")
async def get_next_task(worker_id: str) -> dict:
    """Get the next available task for a worker"""
    try:
        subtask = await task_manager.get_next_task(worker_id)
        
        if not subtask:
            return {"task": None, "message": "No tasks available"}
        
        # Update worker status
        await task_manager.update_worker_status(
            worker_id,
            WorkerStatus.BUSY,
            subtask.id
        )
        
        return {
            "task": {
                "id": subtask.id,
                "parent_task_id": subtask.parent_task_id,
                "type": subtask.type,
                "description": subtask.description,
                "files": subtask.files,
                "context": subtask.context
            }
        }
    except Exception as e:
        logger.error(f"Error getting next task: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/workers/{worker_id}/complete-task")
async def complete_task(worker_id: str, result: TaskResult) -> dict:
    """Mark a task as completed by a worker"""
    try:
        if result.status == TaskStatus.COMPLETED:
            await task_manager.complete_subtask(
                result.task_id,
                result.output or {},
                worker_id
            )
        else:
            await task_manager.fail_subtask(
                result.task_id,
                result.error or "Unknown error",
                worker_id
            )
        
        # Update worker status
        await task_manager.update_worker_status(
            worker_id,
            WorkerStatus.IDLE,
            None
        )
        
        return {
            "status": "accepted",
            "message": f"Task {result.task_id} result recorded"
        }
    except Exception as e:
        logger.error(f"Error completing task: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.delete("/tasks/{task_id}")
async def delete_task(task_id: str) -> dict:
    """Delete a specific task"""
    try:
        # Check if task exists
        task = await task_manager.get_task_status(task_id)
        if not task:
            raise HTTPException(status_code=404, detail="Task not found")
        
        # Remove from task store
        await task_manager.redis_client.hdel(task_manager.task_store, task_id)
        
        # Remove any subtasks from queue
        queue_data = await task_manager.redis_client.lrange(task_manager.task_queue, 0, -1)
        for item in queue_data:
            subtask = json.loads(item)
            if subtask.get("parent_task_id") == task_id:
                await task_manager.redis_client.lrem(task_manager.task_queue, 0, item)
        
        logger.info(f"Task {task_id} deleted")
        
        return {
            "status": "deleted",
            "task_id": task_id,
            "message": f"Task {task_id} and its subtasks have been removed"
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error deleting task: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.delete("/tasks")
async def clear_all_tasks() -> dict:
    """Clear all tasks from the system"""
    try:
        # Get count before clearing
        task_count = await task_manager.redis_client.hlen(task_manager.task_store)
        queue_length = await task_manager.redis_client.llen(task_manager.task_queue)
        
        # Clear task store
        await task_manager.redis_client.delete(task_manager.task_store)
        
        # Clear task queue
        await task_manager.redis_client.delete(task_manager.task_queue)
        
        # Clear results store
        await task_manager.redis_client.delete(task_manager.result_store)
        
        logger.info(f"Cleared {task_count} tasks and {queue_length} queued items")
        
        return {
            "status": "cleared",
            "tasks_removed": task_count,
            "queue_items_removed": queue_length,
            "message": "All tasks have been cleared from the system"
        }
    except Exception as e:
        logger.error(f"Error clearing tasks: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/tasks/{task_id}/retry")
async def retry_task(task_id: str) -> dict:
    """Retry a failed or stuck task"""
    try:
        task = await task_manager.get_task_status(task_id)
        if not task:
            raise HTTPException(status_code=404, detail="Task not found")
        
        # Reset task status
        task.status = TaskStatus.PENDING
        task.error = None
        
        # Reset all subtasks
        for subtask in task.subtasks:
            if subtask.status in [TaskStatus.FAILED, TaskStatus.IN_PROGRESS]:
                subtask.status = TaskStatus.PENDING
                subtask.assigned_worker = None
                subtask.error = None
                subtask.retry_count = 0
                
                # Re-queue the subtask
                await task_manager.queue_subtask(subtask)
        
        # Update task in store
        await task_manager.redis_client.hset(
            task_manager.task_store,
            task_id,
            task.model_dump_json()
        )
        
        logger.info(f"Task {task_id} queued for retry")
        
        return {
            "status": "retrying",
            "task_id": task_id,
            "message": f"Task {task_id} has been queued for retry"
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error retrying task: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/tasks/{task_id}/cancel")
async def cancel_task(task_id: str) -> dict:
    """Cancel a running or pending task"""
    try:
        task = await task_manager.get_task_status(task_id)
        if not task:
            raise HTTPException(status_code=404, detail="Task not found")
        
        if task.status == TaskStatus.COMPLETED:
            return {
                "status": "already_completed",
                "task_id": task_id,
                "message": "Task is already completed"
            }
        
        # Update task status
        task.status = TaskStatus.CANCELLED
        task.completed_at = datetime.utcnow()
        
        # Cancel all subtasks
        for subtask in task.subtasks:
            if subtask.status not in [TaskStatus.COMPLETED, TaskStatus.CANCELLED]:
                subtask.status = TaskStatus.CANCELLED
                subtask.completed_at = datetime.utcnow()
        
        # Update in store
        await task_manager.redis_client.hset(
            task_manager.task_store,
            task_id,
            task.model_dump_json()
        )
        
        # Remove from queue
        queue_data = await task_manager.redis_client.lrange(task_manager.task_queue, 0, -1)
        for item in queue_data:
            subtask = json.loads(item)
            if subtask.get("parent_task_id") == task_id:
                await task_manager.redis_client.lrem(task_manager.task_queue, 0, item)
        
        logger.info(f"Task {task_id} cancelled")
        
        return {
            "status": "cancelled",
            "task_id": task_id,
            "message": f"Task {task_id} has been cancelled"
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error cancelling task: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/maintenance/cleanup")
async def cleanup_stale_tasks(background_tasks: BackgroundTasks) -> dict:
    """Clean up stale tasks from offline workers"""
    try:
        background_tasks.add_task(task_manager.cleanup_stale_tasks)
        
        return {
            "status": "initiated",
            "message": "Cleanup task initiated in background"
        }
    except Exception as e:
        logger.error(f"Error initiating cleanup: {e}")
        raise HTTPException(status_code=500, detail=str(e))


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)