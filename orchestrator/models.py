from pydantic import BaseModel, Field
from typing import List, Optional, Dict, Any
from enum import Enum
from datetime import datetime
import uuid


class TaskType(str, Enum):
    FILE_TASK = "file_task"
    FUNCTION_TASK = "function_task"
    TEST_TASK = "test_task"
    REVIEW_TASK = "review_task"
    REFACTOR_TASK = "refactor_task"
    DOCUMENTATION_TASK = "documentation_task"


class TaskStatus(str, Enum):
    PENDING = "pending"
    ASSIGNED = "assigned"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class WorkerStatus(str, Enum):
    IDLE = "idle"
    BUSY = "busy"
    OFFLINE = "offline"
    ERROR = "error"


class SubTask(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    parent_task_id: str
    type: TaskType
    description: str
    assigned_worker: Optional[str] = None
    status: TaskStatus = TaskStatus.PENDING
    files: List[str] = []
    dependencies: List[str] = []  # List of subtask IDs that must complete first
    context: Dict[str, Any] = {}
    result: Optional[Dict[str, Any]] = None
    error: Optional[str] = None
    created_at: datetime = Field(default_factory=datetime.utcnow)
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    retry_count: int = 0


class Task(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    type: TaskType
    description: str
    files: List[str] = []
    status: TaskStatus = TaskStatus.PENDING
    subtasks: List[SubTask] = []
    context: Dict[str, Any] = {}
    result: Optional[Dict[str, Any]] = None
    error: Optional[str] = None
    created_at: datetime = Field(default_factory=datetime.utcnow)
    completed_at: Optional[datetime] = None


class TaskSubmission(BaseModel):
    type: TaskType
    description: str
    files: Optional[List[str]] = []
    context: Optional[Dict[str, Any]] = {}
    split_strategy: Optional[str] = "auto"  # auto, by_file, by_function, none


class Worker(BaseModel):
    id: str
    status: WorkerStatus = WorkerStatus.IDLE
    current_task: Optional[str] = None
    tasks_completed: int = 0
    tasks_failed: int = 0
    last_heartbeat: datetime = Field(default_factory=datetime.utcnow)
    capabilities: List[TaskType] = []
    metadata: Dict[str, Any] = {}


class TaskResult(BaseModel):
    task_id: str
    worker_id: str
    status: TaskStatus
    output: Optional[Dict[str, Any]] = None
    error: Optional[str] = None
    files_modified: List[str] = []
    execution_time: float
    metadata: Dict[str, Any] = {}


class WorkerHeartbeat(BaseModel):
    worker_id: str
    status: WorkerStatus
    current_task: Optional[str] = None
    cpu_usage: Optional[float] = None
    memory_usage: Optional[float] = None
    timestamp: datetime = Field(default_factory=datetime.utcnow)