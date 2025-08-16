#!/usr/bin/env python3

"""
Local Claude Worker Agent
Runs on the host machine and executes Claude Code CLI commands
Communicates with the containerized orchestrator
"""

import os
import sys
import json
import asyncio
import logging
import subprocess
import tempfile
from typing import Dict, Any, Optional
from datetime import datetime
from pathlib import Path
import httpx
import psutil
import argparse

# Configure logging
logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


class LocalClaudeWorker:
    def __init__(self, worker_id: str, workspace_path: str, port_offset: int = 0):
        self.worker_id = worker_id
        self.orchestrator_url = os.getenv("ORCHESTRATOR_URL", "http://localhost:8000")
        self.workspace = Path(workspace_path).resolve()
        self.port_offset = port_offset  # For running multiple instances
        
        # Each worker gets its own subdirectory to avoid conflicts
        self.worker_workspace = self.workspace / f"worker_{worker_id}"
        self.worker_workspace.mkdir(parents=True, exist_ok=True)
        
        self.http_client = httpx.AsyncClient(timeout=30.0)
        self.current_task = None
        self.running = True
        
        # Check if Claude Code CLI is available
        if not self._check_claude_cli():
            logger.error("Claude Code CLI not found! Please ensure 'claude' is installed and in PATH")
            sys.exit(1)
    
    def _check_claude_cli(self) -> bool:
        """Check if Claude Code CLI is available"""
        try:
            result = subprocess.run(
                ["claude", "--version"],
                capture_output=True,
                text=True,
                timeout=5
            )
            if result.returncode == 0:
                logger.info(f"Claude Code CLI found: {result.stdout.strip()}")
                return True
        except (subprocess.SubprocessError, FileNotFoundError):
            pass
        return False
    
    async def register(self):
        """Register worker with orchestrator"""
        try:
            response = await self.http_client.post(
                f"{self.orchestrator_url}/workers/register",
                params={"worker_id": self.worker_id}
            )
            response.raise_for_status()
            logger.info(f"Worker {self.worker_id} registered with orchestrator")
        except Exception as e:
            logger.error(f"Failed to register: {e}")
            raise
    
    async def send_heartbeat(self):
        """Send periodic heartbeat to orchestrator"""
        while self.running:
            try:
                cpu_usage = psutil.cpu_percent(interval=1)
                memory_usage = psutil.virtual_memory().percent
                
                status = "busy" if self.current_task else "idle"
                
                await self.http_client.post(
                    f"{self.orchestrator_url}/workers/{self.worker_id}/heartbeat",
                    json={
                        "worker_id": self.worker_id,
                        "status": status,
                        "current_task": self.current_task,
                        "cpu_usage": cpu_usage,
                        "memory_usage": memory_usage,
                        "timestamp": datetime.utcnow().isoformat()
                    }
                )
                
            except Exception as e:
                logger.error(f"Heartbeat failed: {e}")
            
            await asyncio.sleep(10)
    
    async def get_next_task(self) -> Optional[Dict[str, Any]]:
        """Fetch next task from orchestrator"""
        try:
            response = await self.http_client.get(
                f"{self.orchestrator_url}/workers/{self.worker_id}/next-task"
            )
            response.raise_for_status()
            
            data = response.json()
            task = data.get("task")
            
            if task:
                logger.info(f"Received task: {task['id']} - {task['description']}")
                return task
            
            return None
            
        except Exception as e:
            logger.error(f"Failed to get task: {e}")
            return None
    
    async def execute_claude_task(self, task: Dict[str, Any]) -> Dict[str, Any]:
        """Execute a task using Claude Code CLI"""
        task_id = task["id"]
        task_type = task["type"]
        description = task["description"]
        files = task.get("files", [])
        context = task.get("context", {})
        
        logger.info(f"Executing task {task_id}: {description}")
        
        try:
            # Change to worker's workspace
            os.chdir(self.worker_workspace)
            
            # Prepare the prompt for Claude
            prompt = self._build_prompt(task_type, description, files, context)
            
            # Create a temporary file for the prompt (for complex prompts)
            with tempfile.NamedTemporaryFile(mode='w', suffix='.md', delete=False) as f:
                f.write(prompt)
                prompt_file = f.name
            
            try:
                # Copy relevant files to worker workspace first
                if files:
                    for file in files:
                        source = self.workspace / file
                        if source.exists():
                            dest = self.worker_workspace / file
                            dest.parent.mkdir(parents=True, exist_ok=True)
                            # Always copy to ensure fresh version
                            dest.write_text(source.read_text())
                            logger.info(f"Copied {file} to worker workspace")
                
                # Build the full prompt including file context
                full_prompt = prompt
                if files:
                    full_prompt += f"\n\nHere are the files to modify:\n"
                    for file in files:
                        file_path = self.worker_workspace / file
                        if file_path.exists():
                            full_prompt += f"\n--- {file} ---\n```python\n"
                            full_prompt += file_path.read_text()
                            full_prompt += f"\n```\n--- end of {file} ---\n"
                    full_prompt += "\nIMPORTANT: Please provide the COMPLETE modified version of each file in a code block. "
                    full_prompt += "Format your response with the filename followed by the complete updated code in a markdown code block."
                
                # Execute Claude Code CLI with the full prompt
                # Note: Claude CLI needs the prompt as stdin or as argument
                cmd = ["claude"]
                
                logger.info(f"Executing Claude command for task {task_id}")
                logger.debug(f"Prompt preview: {full_prompt[:200]}...")
                
                # Run Claude command with prompt as stdin
                process = await asyncio.create_subprocess_exec(
                    *cmd,
                    stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                    cwd=str(self.worker_workspace)
                )
                
                # Send prompt as stdin
                stdout, stderr = await process.communicate(input=full_prompt.encode())
                
                if process.returncode == 0:
                    claude_output = stdout.decode('utf-8')
                    
                    # Parse Claude's response and extract file contents
                    # Claude typically returns code in markdown code blocks
                    files_updated = await self._parse_and_save_files(claude_output, files)
                    
                    result = {
                        "success": True,
                        "output": {
                            "stdout": claude_output,
                            "task_id": task_id,
                            "worker_id": self.worker_id,
                            "files_updated": files_updated
                        },
                        "files_modified": files,
                        "worker_id": self.worker_id
                    }
                    logger.info(f"Task {task_id} completed successfully, updated {files_updated} files")
                else:
                    result = {
                        "success": False,
                        "error": stderr.decode('utf-8'),
                        "worker_id": self.worker_id
                    }
                    logger.error(f"Task {task_id} failed: {stderr.decode('utf-8')}")
                
            finally:
                # Clean up temp file
                if os.path.exists(prompt_file):
                    os.unlink(prompt_file)
            
            return result
            
        except Exception as e:
            logger.error(f"Task execution failed: {e}")
            return {
                "success": False,
                "error": str(e),
                "worker_id": self.worker_id
            }
    
    async def _parse_and_save_files(self, claude_output: str, expected_files: list) -> int:
        """Parse Claude's output and save any code blocks as files"""
        import re
        
        files_saved = 0
        
        # Look for code blocks in the output
        # Pattern: ```language\ncode\n```
        code_blocks = re.findall(r'```(?:python|py|javascript|js|typescript|ts|java|go|rust|cpp|c)?\n(.*?)\n```', 
                                  claude_output, re.DOTALL)
        
        # Also look for file-specific markers
        # Pattern: filename.py: or --- filename.py --- followed by code
        file_pattern = re.findall(r'(?:^|\n)(?:---\s*)?(\S+\.(?:py|js|ts|java|go|rs|cpp|c|h|md|txt))(?:\s*---)?:?\s*\n(.*?)(?=\n(?:---|\S+\.\w+:|$))', 
                                   claude_output, re.DOTALL | re.MULTILINE)
        
        # If we found file-specific blocks, use those
        if file_pattern:
            for filename, content in file_pattern:
                # Clean up the filename
                filename = filename.strip()
                
                # Check if this is one of our expected files
                for expected_file in expected_files:
                    if filename in expected_file or expected_file.endswith(filename):
                        file_path = self.worker_workspace / expected_file
                        file_path.parent.mkdir(parents=True, exist_ok=True)
                        
                        # Clean up the content
                        content = content.strip()
                        
                        # Remove any markdown code block markers if present
                        content = re.sub(r'^```\w*\n', '', content)
                        content = re.sub(r'\n```$', '', content)
                        
                        file_path.write_text(content)
                        logger.info(f"Saved updated content to {expected_file}")
                        files_saved += 1
                        break
        
        # If no file-specific blocks, but we have code blocks and only one expected file
        elif code_blocks and len(expected_files) == 1:
            # Use the first substantial code block
            for code in code_blocks:
                if len(code.strip()) > 10:  # Ignore tiny snippets
                    file_path = self.worker_workspace / expected_files[0]
                    file_path.parent.mkdir(parents=True, exist_ok=True)
                    file_path.write_text(code.strip())
                    logger.info(f"Saved code block to {expected_files[0]}")
                    files_saved += 1
                    break
        
        # If we couldn't parse specific files, save the entire output as a report
        if files_saved == 0 and expected_files:
            logger.warning(f"Could not extract file contents from Claude's response")
            # Save the response as a report for debugging
            report_path = self.worker_workspace / "claude_response.md"
            report_path.write_text(claude_output)
            logger.info(f"Saved Claude's response to claude_response.md for review")
        
        return files_saved
    
    def _build_prompt(self, task_type: str, description: str, files: list, context: dict) -> str:
        """Build prompt for Claude based on task type"""
        prompt_parts = []
        
        # Add task description
        prompt_parts.append(description)
        
        # Add file context
        if files:
            prompt_parts.append(f"\nFiles to work on: {', '.join(files)}")
        
        # Add task-specific instructions
        if task_type == "file_task":
            prompt_parts.append("\nFocus on modifying only the specified files.")
        elif task_type == "test_task":
            prompt_parts.append("\nWrite comprehensive unit tests with good coverage.")
        elif task_type == "review_task":
            prompt_parts.append("\nReview the code for quality, security, and best practices. Provide actionable feedback.")
        elif task_type == "refactor_task":
            prompt_parts.append("\nRefactor the code to improve maintainability, readability, and performance.")
        elif task_type == "documentation_task":
            prompt_parts.append("\nGenerate clear, comprehensive documentation.")
        
        # Add parent context if available
        if context.get("parent_description"):
            prompt_parts.append(f"\nOverall goal: {context['parent_description']}")
        
        return "\n".join(prompt_parts)
    
    async def report_task_completion(self, task_id: str, result: Dict[str, Any]):
        """Report task completion to orchestrator"""
        try:
            status = "completed" if result.get("success") else "failed"
            
            await self.http_client.post(
                f"{self.orchestrator_url}/workers/{self.worker_id}/complete-task",
                json={
                    "task_id": task_id,
                    "worker_id": self.worker_id,
                    "status": status,
                    "output": result.get("output"),
                    "error": result.get("error"),
                    "files_modified": result.get("files_modified", []),
                    "execution_time": 0,
                    "metadata": {
                        "timestamp": datetime.utcnow().isoformat()
                    }
                }
            )
            
            logger.info(f"Reported task {task_id} as {status}")
            
        except Exception as e:
            logger.error(f"Failed to report task completion: {e}")
    
    async def sync_workspace(self):
        """Sync worker workspace with main workspace"""
        # Copy modified files back to main workspace
        for file_path in self.worker_workspace.rglob("*"):
            if file_path.is_file():
                relative_path = file_path.relative_to(self.worker_workspace)
                dest_path = self.workspace / relative_path
                
                # Only copy if file is different
                if not dest_path.exists() or file_path.read_bytes() != dest_path.read_bytes():
                    dest_path.parent.mkdir(parents=True, exist_ok=True)
                    dest_path.write_bytes(file_path.read_bytes())
                    logger.debug(f"Synced {relative_path} to main workspace")
    
    async def process_tasks(self):
        """Main task processing loop"""
        logger.info(f"Worker {self.worker_id} starting task processing")
        
        while self.running:
            try:
                # Get next task
                task = await self.get_next_task()
                
                if task:
                    self.current_task = task["id"]
                    
                    # Execute task
                    result = await self.execute_claude_task(task)
                    
                    # Sync workspace if successful
                    if result.get("success"):
                        await self.sync_workspace()
                    
                    # Report completion
                    await self.report_task_completion(task["id"], result)
                    
                    self.current_task = None
                else:
                    # No tasks available, wait before polling again
                    await asyncio.sleep(5)
                    
            except Exception as e:
                logger.error(f"Error in task processing: {e}")
                await asyncio.sleep(5)
    
    async def run(self):
        """Run the worker"""
        try:
            # Register with orchestrator
            await self.register()
            
            # Start heartbeat task
            heartbeat_task = asyncio.create_task(self.send_heartbeat())
            
            # Start processing tasks
            await self.process_tasks()
            
            # Cancel heartbeat when done
            heartbeat_task.cancel()
            
        finally:
            await self.http_client.aclose()
    
    def stop(self):
        """Stop the worker"""
        logger.info(f"Stopping worker {self.worker_id}")
        self.running = False


async def main():
    """Main entry point"""
    parser = argparse.ArgumentParser(description="Local Claude Worker")
    parser.add_argument("--worker-id", required=True, help="Unique worker ID")
    parser.add_argument("--workspace", default="./shared/workspace", help="Workspace path")
    parser.add_argument("--port-offset", type=int, default=0, help="Port offset for multiple instances")
    
    args = parser.parse_args()
    
    worker = LocalClaudeWorker(
        worker_id=args.worker_id,
        workspace_path=args.workspace,
        port_offset=args.port_offset
    )
    
    try:
        await worker.run()
    except KeyboardInterrupt:
        logger.info("Received interrupt signal")
        worker.stop()
    except Exception as e:
        logger.error(f"Worker failed: {e}")
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())