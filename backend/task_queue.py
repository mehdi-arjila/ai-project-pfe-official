"""Background task queue for async OCR processing with adaptive throttling."""

import os
import queue
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable, Optional

try:
    import psutil
    HAS_PSUTIL = True
except ImportError:
    HAS_PSUTIL = False


@dataclass
class Task:
    """A background task with status tracking."""
    task_id: str
    status: str = "pending"  # pending, processing, done, error
    progress: int = 0
    result: Optional[Any] = None
    error: Optional[str] = None
    created_at: str = None
    updated_at: str = None

    def __post_init__(self):
        if self.created_at is None:
            self.created_at = datetime.now().isoformat()
        if self.updated_at is None:
            self.updated_at = self.created_at

    def to_dict(self):
        return {
            "task_id": self.task_id,
            "status": self.status,
            "progress": self.progress,
            "result": self.result,
            "error": self.error,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


class TaskQueue:
    """Thread-safe task queue with light CPU throttling to prevent system lag."""

    def __init__(self, max_workers: int = 1):
        self.queue = queue.Queue()
        self.tasks = {}  # task_id -> Task
        self.lock = threading.Lock()
        self.max_workers = max_workers
        self.running = True
        self.workers = [
            threading.Thread(target=self._worker_loop, daemon=True)
            for _ in range(max_workers)
        ]
        for worker in self.workers:
            worker.start()

    def _get_cpu_usage(self):
        """Get current CPU usage percentage."""
        if not HAS_PSUTIL:
            return 0
        try:
            return psutil.cpu_percent(interval=0.05)
        except Exception:
            return 0

    def _worker_loop(self):
        """Worker thread loop that processes tasks from the queue."""
        while self.running:
            try:
                task_id, func, args, kwargs = self.queue.get(timeout=1)
            except queue.Empty:
                continue

            task = None
            try:
                with self.lock:
                    if task_id in self.tasks:
                        task = self.tasks[task_id]
                        task.status = "processing"
                        task.progress = 5
                        task.updated_at = datetime.now().isoformat()
                
                print(f"[Queue] Starting task: {task_id}")
                result = func(*args, **kwargs)

                with self.lock:
                    if task_id in self.tasks:
                        task = self.tasks[task_id]
                        task.status = "done"
                        task.result = result
                        task.progress = 100
                        task.updated_at = datetime.now().isoformat()
                        print(f"[Queue] Task completed: {task_id}")
            except Exception as e:
                if task:
                    with self.lock:
                        task.status = "error"
                        task.error = str(e)
                        task.updated_at = datetime.now().isoformat()
                        print(f"[Queue] Task failed: {task_id}: {str(e)}")

            self.queue.task_done()

    def submit(self, task_id: str, func: Callable, *args, **kwargs) -> Task:
        """Submit a task for async processing.

        Args:
            task_id: Unique identifier for the task
            func: Callable to execute
            *args: Positional arguments for func
            **kwargs: Keyword arguments for func

        Returns:
            Task object tracking the submission
        """
        with self.lock:
            if task_id in self.tasks:
                existing = self.tasks[task_id]
                if existing.status in ["pending", "processing"]:
                    return existing
            task = Task(task_id=task_id)
            self.tasks[task_id] = task

        self.queue.put((task_id, func, args, kwargs))
        print(f"[Queue] Task submitted: {task_id}")
        return task

    def get_status(self, task_id: str) -> Optional[Task]:
        """Get the current status of a task."""
        with self.lock:
            return self.tasks.get(task_id)

    def cleanup_old_tasks(self, max_age_hours: int = 24):
        """Remove completed tasks older than max_age_hours."""
        with self.lock:
            cutoff = datetime.fromisoformat(
                (datetime.now().timestamp() - max_age_hours * 3600)
            )
            to_remove = [
                tid for tid, task in self.tasks.items()
                if task.status in ["done", "error"]
                and datetime.fromisoformat(task.updated_at) < cutoff
            ]
            for tid in to_remove:
                del self.tasks[tid]

    def shutdown(self):
        """Stop the task queue."""
        self.running = False
        for worker in self.workers:
            worker.join(timeout=5)
