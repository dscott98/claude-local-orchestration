#!/bin/bash

# Stop all running local Claude workers

LOG_DIR="./logs"

echo "🛑 Stopping all Claude workers..."

# Function to stop a worker
stop_worker() {
    local worker_id=$1
    local pid_file="$LOG_DIR/worker_${worker_id}.pid"
    
    if [ -f "$pid_file" ]; then
        local pid=$(cat "$pid_file")
        if kill -0 "$pid" 2>/dev/null; then
            echo "  Stopping $worker_id (PID: $pid)"
            kill "$pid"
            rm "$pid_file"
        else
            echo "  $worker_id already stopped"
            rm "$pid_file"
        fi
    fi
}

# Stop all possible workers
for i in $(seq 1 10); do
    stop_worker "worker-$i" 2>/dev/null || true
done

echo "✅ All workers stopped"