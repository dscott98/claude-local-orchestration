# Claude Local Orchestration System

Run multiple Claude Code CLI instances locally on your machine with containerized orchestration. This approach uses your existing Claude login (no API keys required) and runs Claude instances on your host machine while using Docker only for task orchestration.

## Key Advantages

✅ **No API Keys Required** - Uses your existing Claude Code CLI login  
✅ **Local Execution** - Claude runs on your host machine with full access  
✅ **Parallel Processing** - Run multiple Claude instances simultaneously  
✅ **Containerized Orchestration** - Clean separation of orchestration logic  
✅ **Shared Workspace** - All workers operate on the same codebase  

## Architecture

```
┌─────────────────────────────────────────────────┐
│              Host Machine                        │
│                                                  │
│  ┌──────────┐ ┌──────────┐ ┌──────────┐        │
│  │ Claude   │ │ Claude   │ │ Claude   │        │
│  │ Worker 1 │ │ Worker 2 │ │ Worker 3 │        │
│  └────┬─────┘ └────┬─────┘ └────┬─────┘        │
│       │            │            │               │
│       └────────────┼────────────┘               │
│                    │                            │
│            Shared Workspace                     │
│                    │                            │
└────────────────────┼────────────────────────────┘
                     │ HTTP/Redis
┌────────────────────┼────────────────────────────┐
│              Docker Containers                   │
│                    │                            │
│     ┌──────────────▼──────────────┐            │
│     │       Orchestrator API       │            │
│     └──────────────┬───────────────┘            │
│                    │                            │
│     ┌──────────────▼──────────────┐            │
│     │         Redis Queue          │            │
│     └──────────────────────────────┘            │
│                                                 │
└─────────────────────────────────────────────────┘
```

## Prerequisites

### On Your Host Machine
- Claude Code CLI installed and logged in
- Python 3.8+ 
- Node.js (for Claude CLI)

### For Orchestration
- Docker and Docker Compose
- 4GB RAM minimum
- Available ports: 8000, 8081, 6379

## Installation

### 1. Install Claude Code CLI (if not already installed)

```bash
# Install globally
npm install -g claude-code

# Login to Claude
claude login
```

### 2. Install Python Dependencies

```bash
pip3 install httpx psutil
```

### 3. Clone/Navigate to Project

```bash
cd claude-local-orchestration
```

## Quick Start

### Step 1: Start Orchestration Services

```bash
# Start Redis and Orchestrator in Docker
docker-compose up -d

# Verify services are running
docker-compose ps
```

### Step 2: Launch Local Workers

```bash
# Make scripts executable
chmod +x scripts/*.sh

# Launch 3 Claude workers on your host machine
./scripts/launch_workers.sh

# Or specify custom worker count
WORKER_COUNT=5 ./scripts/launch_workers.sh
```

### Step 3: Submit Tasks

```bash
# Submit a task via curl
curl -X POST http://localhost:8000/tasks/submit \
  -H "Content-Type: application/json" \
  -d '{
    "type": "refactor_task",
    "description": "Refactor the authentication module for better security",
    "files": ["auth.py", "login.py", "session.py"]
  }'
```

### Step 4: Monitor Progress

- **API Dashboard**: http://localhost:8000/docs
- **Redis Queue**: http://localhost:8081
- **Worker Logs**: `tail -f logs/worker_*.log`

## Usage Examples

### Submit Different Task Types

```python
import httpx
import asyncio

async def submit_tasks():
    async with httpx.AsyncClient() as client:
        
        # Refactoring task
        await client.post("http://localhost:8000/tasks/submit", json={
            "type": "refactor_task",
            "description": "Improve code organization and performance",
            "files": ["src/main.py", "src/utils.py"]
        })
        
        # Test writing task
        await client.post("http://localhost:8000/tasks/submit", json={
            "type": "test_task",
            "description": "Write unit tests for the API endpoints",
            "files": ["api/endpoints.py"]
        })
        
        # Documentation task
        await client.post("http://localhost:8000/tasks/submit", json={
            "type": "documentation_task",
            "description": "Generate API documentation",
            "files": ["api/*.py"]
        })

asyncio.run(submit_tasks())
```

### Monitor Task Status

```bash
# Get task status
curl http://localhost:8000/tasks/{task_id}

# List all tasks
curl http://localhost:8000/tasks

# Check worker status
curl http://localhost:8000/workers/status
```

## File Structure

```
claude-local-orchestration/
├── docker-compose.yml       # Orchestration services only
├── orchestrator/           # Containerized orchestrator
│   ├── Dockerfile
│   ├── main.py            # FastAPI application
│   ├── task_manager.py    # Task distribution
│   └── models.py          # Data models
├── local-workers/          # Host machine workers
│   └── local_worker.py    # Worker agent script
├── shared/workspace/       # Shared code workspace
│   └── worker_*/          # Individual worker directories
├── scripts/
│   ├── launch_workers.sh  # Start local workers
│   └── stop_workers.sh    # Stop all workers
└── logs/                  # Worker log files
```

## How It Works

1. **Task Submission**: Tasks are submitted to the containerized orchestrator API
2. **Task Distribution**: Orchestrator splits tasks and queues them in Redis
3. **Worker Polling**: Local Python workers poll for tasks from the orchestrator
4. **Claude Execution**: Workers execute Claude CLI commands on your host machine
5. **Workspace Isolation**: Each worker has its own subdirectory to avoid conflicts
6. **Result Aggregation**: Workers report results back to the orchestrator
7. **Workspace Sync**: Modified files are synced to the main workspace

## Configuration

### Environment Variables

```bash
# Number of workers to launch
export WORKER_COUNT=3

# Workspace location
export WORKSPACE_PATH="./shared/workspace"

# Orchestrator URL (if not localhost)
export ORCHESTRATOR_URL="http://localhost:8000"

# Log level
export LOG_LEVEL=INFO
```

### Worker Configuration

Each worker:
- Gets a unique ID (worker-1, worker-2, etc.)
- Has its own workspace subdirectory
- Runs independently on the host
- Can access all host resources

## Managing Workers

### Start Workers
```bash
./scripts/launch_workers.sh
```

### Stop All Workers
```bash
./scripts/stop_workers.sh
```

### Restart Specific Worker
```bash
# Stop
kill $(cat logs/worker_worker-1.pid)

# Start
python3 local-workers/local_worker.py --worker-id worker-1 --workspace ./shared/workspace &
```

### View Worker Logs
```bash
# All workers
tail -f logs/worker_*.log

# Specific worker
tail -f logs/worker_worker-1.log
```

## Monitoring

### Real-time Dashboard
```bash
# Watch worker status
watch -n 2 'curl -s http://localhost:8000/workers/status | python3 -m json.tool'
```

### Redis Queue Monitoring
Access http://localhost:8081 to see:
- Pending tasks
- Task data
- Worker activity

### Health Checks
```bash
# Check orchestrator
curl http://localhost:8000/

# Check Redis
docker-compose exec redis redis-cli ping
```

## Troubleshooting

### Workers Not Starting

1. **Check Claude CLI**:
   ```bash
   claude --version
   ```
   If not found, install: `npm install -g claude-code`

2. **Check Python Dependencies**:
   ```bash
   pip3 install httpx psutil
   ```

3. **Check Orchestrator**:
   ```bash
   docker-compose logs orchestrator
   ```

### Workers Not Processing Tasks

1. **Check worker logs**:
   ```bash
   tail -100 logs/worker_worker-1.log
   ```

2. **Verify Redis connection**:
   ```bash
   docker-compose exec redis redis-cli
   > KEYS *
   ```

3. **Check task queue**:
   ```bash
   curl http://localhost:8000/tasks
   ```

### Claude CLI Errors

1. **Re-authenticate**:
   ```bash
   claude logout
   claude login
   ```

2. **Check rate limits** - Add delays between task submissions

3. **Verify workspace permissions**:
   ```bash
   chmod -R 755 shared/workspace
   ```

## Performance Tuning

### Optimize Worker Count
```bash
# Based on your machine's resources
# Recommended: 1 worker per 2 CPU cores
WORKER_COUNT=$(( $(nproc) / 2 )) ./scripts/launch_workers.sh
```

### Task Batching
Group related files to reduce context switching:
```json
{
  "type": "refactor_task",
  "description": "Refactor entire module",
  "files": ["module/*.py"]
}
```

### Worker Isolation
Each worker operates in its own subdirectory to prevent conflicts during parallel execution.

## Limitations

1. **Rate Limits** - Claude CLI may have rate limits
2. **Context Switching** - Multiple Claude instances share your login session
3. **Resource Usage** - Each worker consumes CPU/memory
4. **File Conflicts** - Workers should work on different files when possible

## Advanced Usage

### Custom Task Types

Add new task types by modifying `local_worker.py`:

```python
def _build_prompt(self, task_type: str, ...):
    if task_type == "custom_analysis":
        prompt_parts.append("Perform security analysis...")
```

### Workspace Strategies

1. **Branch per Worker** - Each worker on a git branch
2. **File Locking** - Implement file-level locking
3. **Merge Resolution** - Custom merge strategies for conflicts

## Cleanup

### Stop Everything
```bash
# Stop workers
./scripts/stop_workers.sh

# Stop orchestration services
docker-compose down

# Clean up volumes
docker-compose down -v
```

## Next Steps

- Add git integration for conflict resolution
- Implement file-level locking mechanism
- Create web UI for task submission
- Add progress tracking per file
- Implement smart task routing based on worker specialization

## Support

For issues or questions, check:
- Worker logs in `./logs/`
- Orchestrator logs: `docker-compose logs orchestrator`
- Redis state: http://localhost:8081