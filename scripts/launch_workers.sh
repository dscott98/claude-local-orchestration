#!/bin/bash

# Launch multiple local Claude workers
# Each worker runs on the host machine and connects to the containerized orchestrator

set -e

# Configuration
WORKER_COUNT=${WORKER_COUNT:-3}
WORKSPACE_PATH=${WORKSPACE_PATH:-"./shared/workspace"}
LOG_DIR="./logs"
ORCHESTRATOR_URL=${ORCHESTRATOR_URL:-"http://localhost:8000"}

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

echo -e "${GREEN}🚀 Claude Local Worker Launcher${NC}"
echo "================================"

# Check if Claude CLI is installed
if ! command -v claude &> /dev/null; then
    echo -e "${RED}❌ Claude CLI not found!${NC}"
    echo "Please install Claude Code CLI first:"
    echo "  npm install -g claude-code"
    exit 1
fi

# Check Python
if ! command -v python3 &> /dev/null; then
    echo -e "${RED}❌ Python 3 not found!${NC}"
    exit 1
fi

# Check and install Python dependencies if needed
echo -e "${YELLOW}📦 Checking Python dependencies...${NC}"

# Function to check if a Python package is installed
check_python_package() {
    python3 -c "import $1" 2>/dev/null
}

# Check for required packages
MISSING_PACKAGES=""
if ! check_python_package "httpx"; then
    MISSING_PACKAGES="$MISSING_PACKAGES httpx"
fi
if ! check_python_package "psutil"; then
    MISSING_PACKAGES="$MISSING_PACKAGES psutil"
fi

if [ -n "$MISSING_PACKAGES" ]; then
    echo -e "${YELLOW}  Missing packages:$MISSING_PACKAGES${NC}"
    
    # Try pip first
    if pip3 install --user $MISSING_PACKAGES 2>/dev/null; then
        echo -e "${GREEN}  ✓ Packages installed via pip${NC}"
    else
        # Check if this is an externally managed environment
        if python3 -c "import sys; sys.exit(0 if hasattr(sys, 'base_prefix') else 1)" 2>/dev/null; then
            echo -e "${YELLOW}  Externally managed environment detected${NC}"
            echo -e "${RED}  Please install the following packages:${NC}"
            echo ""
            echo "  Using apt (Ubuntu/Debian):"
            echo "    sudo apt install python3-httpx python3-psutil"
            echo ""
            echo "  Using pip with --break-system-packages (not recommended):"
            echo "    pip3 install --break-system-packages $MISSING_PACKAGES"
            echo ""
            echo "  Using pipx (recommended):"
            echo "    pipx install $MISSING_PACKAGES"
            echo ""
            echo "  Or create a virtual environment:"
            echo "    python3 -m venv venv"
            echo "    source venv/bin/activate"
            echo "    pip install $MISSING_PACKAGES"
            exit 1
        else
            echo -e "${RED}  Failed to install packages${NC}"
            echo "  Please install manually: pip3 install $MISSING_PACKAGES"
            exit 1
        fi
    fi
else
    echo -e "${GREEN}  ✓ All Python dependencies installed${NC}"
fi

# Create directories
mkdir -p "$LOG_DIR"
mkdir -p "$WORKSPACE_PATH"

# Function to start a worker
start_worker() {
    local worker_id=$1
    local log_file="$LOG_DIR/worker_${worker_id}.log"
    
    echo -e "${GREEN}Starting worker: ${worker_id}${NC}"
    
    # Start worker in background
    python3 local-workers/local_worker.py \
        --worker-id "$worker_id" \
        --workspace "$WORKSPACE_PATH" \
        > "$log_file" 2>&1 &
    
    local pid=$!
    echo "$pid" > "$LOG_DIR/worker_${worker_id}.pid"
    
    echo "  PID: $pid"
    echo "  Log: $log_file"
}

# Function to stop a worker
stop_worker() {
    local worker_id=$1
    local pid_file="$LOG_DIR/worker_${worker_id}.pid"
    
    if [ -f "$pid_file" ]; then
        local pid=$(cat "$pid_file")
        if kill -0 "$pid" 2>/dev/null; then
            echo -e "${YELLOW}Stopping worker ${worker_id} (PID: $pid)${NC}"
            kill "$pid"
            rm "$pid_file"
        fi
    fi
}

# Function to stop all workers
stop_all_workers() {
    echo -e "${YELLOW}Stopping all workers...${NC}"
    for i in $(seq 1 $WORKER_COUNT); do
        stop_worker "worker-$i"
    done
}

# Handle script termination
trap stop_all_workers EXIT INT TERM

# Check if orchestrator is running
echo -e "${YELLOW}🔍 Checking orchestrator status...${NC}"
if curl -s "$ORCHESTRATOR_URL" > /dev/null 2>&1; then
    echo -e "${GREEN}✅ Orchestrator is running${NC}"
else
    echo -e "${RED}❌ Orchestrator is not accessible at $ORCHESTRATOR_URL${NC}"
    echo "Please start the orchestrator first:"
    echo "  docker-compose up -d"
    exit 1
fi

# Stop any existing workers
echo -e "${YELLOW}🧹 Cleaning up existing workers...${NC}"
for i in $(seq 1 10); do
    stop_worker "worker-$i" 2>/dev/null || true
done

# Start workers
echo -e "${GREEN}🚀 Starting $WORKER_COUNT workers...${NC}"
for i in $(seq 1 $WORKER_COUNT); do
    start_worker "worker-$i"
    sleep 2  # Small delay between worker starts
done

echo ""
echo -e "${GREEN}✅ All workers started!${NC}"
echo ""
echo "📊 Monitor workers:"
echo "  - API Status: $ORCHESTRATOR_URL/workers/status"
echo "  - Redis Queue: http://localhost:8081"
echo "  - Worker Logs: tail -f $LOG_DIR/worker_*.log"
echo ""
echo "🛑 Press Ctrl+C to stop all workers"
echo ""

# Keep script running and show worker status
while true; do
    sleep 30
    
    # Check worker health
    echo -e "${YELLOW}💓 Worker health check...${NC}"
    for i in $(seq 1 $WORKER_COUNT); do
        pid_file="$LOG_DIR/worker_worker-${i}.pid"
        if [ -f "$pid_file" ]; then
            pid=$(cat "$pid_file")
            if kill -0 "$pid" 2>/dev/null; then
                echo -e "  worker-$i: ${GREEN}Running${NC} (PID: $pid)"
            else
                echo -e "  worker-$i: ${RED}Stopped${NC}"
                # Restart if needed
                echo -e "  ${YELLOW}Restarting worker-$i...${NC}"
                start_worker "worker-$i"
            fi
        fi
    done
done