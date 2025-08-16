import json
import asyncio
from typing import List, Dict, Optional, Any
from datetime import datetime, timedelta
import redis.asyncio as redis
from models import Task, SubTask, TaskType, TaskStatus, Worker, WorkerStatus
import logging

logger = logging.getLogger(__name__)


class TaskManager:
    def __init__(self, redis_url: str):
        self.redis_client = None
        self.redis_url = redis_url
        self.task_queue = "claude:tasks:queue"
        self.task_store = "claude:tasks:store"
        self.worker_store = "claude:workers"
        self.result_store = "claude:results"
        
    async def connect(self):
        """Initialize Redis connection"""
        self.redis_client = await redis.from_url(self.redis_url)
        logger.info("Connected to Redis")
    
    async def disconnect(self):
        """Close Redis connection"""
        if self.redis_client:
            await self.redis_client.close()
    
    async def split_task(self, task: Task) -> List[SubTask]:
        """Split a task into subtasks based on type and files"""
        subtasks = []
        
        if task.type == TaskType.REFACTOR_TASK and task.files:
            # Split by files for refactoring
            for file in task.files:
                subtask = SubTask(
                    parent_task_id=task.id,
                    type=TaskType.FILE_TASK,
                    description=f"Refactor {file}",
                    files=[file],
                    context={"parent_description": task.description}
                )
                subtasks.append(subtask)
        
        elif task.type == TaskType.TEST_TASK:
            # Create test writing subtasks
            if task.files:
                for file in task.files:
                    subtask = SubTask(
                        parent_task_id=task.id,
                        type=TaskType.TEST_TASK,
                        description=f"Write tests for {file}",
                        files=[file],
                        context={"parent_description": task.description}
                    )
                    subtasks.append(subtask)
            else:
                # Single test task if no specific files
                subtask = SubTask(
                    parent_task_id=task.id,
                    type=TaskType.TEST_TASK,
                    description=task.description,
                    context=task.context
                )
                subtasks.append(subtask)
        
        elif task.type == TaskType.DOCUMENTATION_TASK:
            # Documentation can be done in parallel by file
            if task.files:
                for file in task.files:
                    subtask = SubTask(
                        parent_task_id=task.id,
                        type=TaskType.DOCUMENTATION_TASK,
                        description=f"Document {file}",
                        files=[file],
                        context={"parent_description": task.description}
                    )
                    subtasks.append(subtask)
        
        else:
            # Default: create single subtask
            subtask = SubTask(
                parent_task_id=task.id,
                type=task.type,
                description=task.description,
                files=task.files,
                context=task.context
            )
            subtasks.append(subtask)
        
        # Add dependencies if needed (example: tests depend on refactoring)
        if task.type == TaskType.REFACTOR_TASK and len(subtasks) > 1:
            # Could add review task that depends on all refactoring tasks
            review_task = SubTask(
                parent_task_id=task.id,
                type=TaskType.REVIEW_TASK,
                description="Review refactored code",
                dependencies=[st.id for st in subtasks],
                context={"parent_description": task.description}
            )
            subtasks.append(review_task)
        
        return subtasks
    
    async def submit_task(self, task: Task) -> str:
        """Submit a task to the queue"""
        # Store task
        await self.redis_client.hset(
            self.task_store,
            task.id,
            task.model_dump_json()
        )
        
        # Split into subtasks
        subtasks = await self.split_task(task)
        task.subtasks = subtasks
        
        # Update task with subtasks
        await self.redis_client.hset(
            self.task_store,
            task.id,
            task.model_dump_json()
        )
        
        # Queue subtasks without dependencies
        for subtask in subtasks:
            if not subtask.dependencies:
                await self.queue_subtask(subtask)
        
        logger.info(f"Task {task.id} submitted with {len(subtasks)} subtasks")
        return task.id
    
    async def queue_subtask(self, subtask: SubTask):
        """Add a subtask to the processing queue"""
        await self.redis_client.lpush(
            self.task_queue,
            subtask.model_dump_json()
        )
        logger.info(f"Subtask {subtask.id} queued")
    
    async def get_next_task(self, worker_id: str) -> Optional[SubTask]:
        """Get the next available task for a worker"""
        # Pop task from queue
        task_json = await self.redis_client.rpop(self.task_queue)
        if not task_json:
            return None
        
        subtask = SubTask.model_validate_json(task_json)
        subtask.assigned_worker = worker_id
        subtask.status = TaskStatus.ASSIGNED
        subtask.started_at = datetime.utcnow()
        
        # Update subtask in parent task
        await self.update_subtask_status(subtask)
        
        return subtask
    
    async def update_subtask_status(self, subtask: SubTask):
        """Update subtask status in the parent task"""
        # Get parent task
        task_json = await self.redis_client.hget(self.task_store, subtask.parent_task_id)
        if not task_json:
            return
        
        task = Task.model_validate_json(task_json)
        
        # Update subtask in list
        for i, st in enumerate(task.subtasks):
            if st.id == subtask.id:
                task.subtasks[i] = subtask
                break
        
        # Check if all subtasks are complete
        all_complete = all(st.status == TaskStatus.COMPLETED for st in task.subtasks)
        if all_complete:
            task.status = TaskStatus.COMPLETED
            task.completed_at = datetime.utcnow()
        elif any(st.status == TaskStatus.IN_PROGRESS for st in task.subtasks):
            task.status = TaskStatus.IN_PROGRESS
        
        # Check for newly unblocked tasks (dependencies satisfied)
        if subtask.status == TaskStatus.COMPLETED:
            for st in task.subtasks:
                if st.status == TaskStatus.PENDING and subtask.id in st.dependencies:
                    st.dependencies.remove(subtask.id)
                    if not st.dependencies:
                        await self.queue_subtask(st)
        
        # Save updated task
        await self.redis_client.hset(
            self.task_store,
            task.id,
            task.model_dump_json()
        )
    
    async def complete_subtask(self, subtask_id: str, result: Dict[str, Any], worker_id: str):
        """Mark a subtask as completed"""
        # Find and update subtask
        tasks = await self.redis_client.hgetall(self.task_store)
        
        for task_id, task_json in tasks.items():
            task = Task.model_validate_json(task_json)
            for subtask in task.subtasks:
                if subtask.id == subtask_id:
                    subtask.status = TaskStatus.COMPLETED
                    subtask.result = result
                    subtask.completed_at = datetime.utcnow()
                    await self.update_subtask_status(subtask)
                    
                    # Store result
                    await self.redis_client.hset(
                        self.result_store,
                        subtask_id,
                        json.dumps(result)
                    )
                    
                    logger.info(f"Subtask {subtask_id} completed by {worker_id}")
                    return
    
    async def fail_subtask(self, subtask_id: str, error: str, worker_id: str):
        """Mark a subtask as failed"""
        # Find and update subtask
        tasks = await self.redis_client.hgetall(self.task_store)
        
        for task_id, task_json in tasks.items():
            task = Task.model_validate_json(task_json)
            for subtask in task.subtasks:
                if subtask.id == subtask_id:
                    subtask.retry_count += 1
                    
                    if subtask.retry_count < 3:
                        # Retry the task
                        subtask.status = TaskStatus.PENDING
                        subtask.assigned_worker = None
                        await self.queue_subtask(subtask)
                        logger.info(f"Subtask {subtask_id} retry {subtask.retry_count}")
                    else:
                        # Mark as failed
                        subtask.status = TaskStatus.FAILED
                        subtask.error = error
                        subtask.completed_at = datetime.utcnow()
                        logger.error(f"Subtask {subtask_id} failed: {error}")
                    
                    await self.update_subtask_status(subtask)
                    return
    
    async def get_task_status(self, task_id: str) -> Optional[Task]:
        """Get the status of a task"""
        task_json = await self.redis_client.hget(self.task_store, task_id)
        if not task_json:
            return None
        return Task.model_validate_json(task_json)
    
    async def register_worker(self, worker: Worker):
        """Register a worker"""
        await self.redis_client.hset(
            self.worker_store,
            worker.id,
            worker.model_dump_json()
        )
        logger.info(f"Worker {worker.id} registered")
    
    async def update_worker_status(self, worker_id: str, status: WorkerStatus, current_task: Optional[str] = None):
        """Update worker status"""
        worker_json = await self.redis_client.hget(self.worker_store, worker_id)
        if not worker_json:
            return
        
        worker = Worker.model_validate_json(worker_json)
        worker.status = status
        worker.current_task = current_task
        worker.last_heartbeat = datetime.utcnow()
        
        await self.redis_client.hset(
            self.worker_store,
            worker_id,
            worker.model_dump_json()
        )
    
    async def get_workers_status(self) -> List[Worker]:
        """Get status of all workers"""
        workers = []
        worker_data = await self.redis_client.hgetall(self.worker_store)
        
        for worker_id, worker_json in worker_data.items():
            worker = Worker.model_validate_json(worker_json)
            # Check if worker is stale (no heartbeat for 30 seconds)
            if datetime.utcnow() - worker.last_heartbeat > timedelta(seconds=30):
                worker.status = WorkerStatus.OFFLINE
            workers.append(worker)
        
        return workers
    
    async def cleanup_stale_tasks(self):
        """Clean up tasks assigned to offline workers"""
        workers = await self.get_workers_status()
        offline_workers = [w.id for w in workers if w.status == WorkerStatus.OFFLINE]
        
        if not offline_workers:
            return
        
        tasks = await self.redis_client.hgetall(self.task_store)
        
        for task_id, task_json in tasks.items():
            task = Task.model_validate_json(task_json)
            for subtask in task.subtasks:
                if subtask.assigned_worker in offline_workers and subtask.status == TaskStatus.IN_PROGRESS:
                    # Requeue the task
                    subtask.status = TaskStatus.PENDING
                    subtask.assigned_worker = None
                    await self.queue_subtask(subtask)
                    logger.info(f"Requeued subtask {subtask.id} from offline worker {subtask.assigned_worker}")