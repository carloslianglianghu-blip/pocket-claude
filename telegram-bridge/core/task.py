"""任务追踪模块 - 管理运行中的 Claude Code 任务"""
import asyncio
import time
from typing import Optional, Dict, Callable, List
from enum import Enum


class TaskStatus(Enum):
    """任务状态"""
    PENDING = "pending"      # 等待执行
    RUNNING = "running"      # 正在执行
    COMPLETED = "completed"  # 已完成
    STOPPED = "stopped"      # 用户终止
    TIMEOUT = "timeout"      # 超时
    ERROR = "error"          # 错误


class Task:
    """单个任务"""

    def __init__(self, task_id: str, prompt: str, session_id: str):
        self.id = task_id
        self.prompt = prompt
        self.session_id = session_id
        self.status = TaskStatus.PENDING
        self.process: Optional[asyncio.subprocess.Process] = None
        self.output_lines: List[str] = []  # 输出日志
        self.node_history: List[dict] = []  # 关键节点历史 [(type, tool_name, timestamp), ...]
        self.start_time: Optional[float] = None
        self.end_time: Optional[float] = None
        self.error: Optional[str] = None

    @property
    def duration(self) -> Optional[float]:
        """执行时长（秒）"""
        if self.start_time:
            if self.end_time:
                return self.end_time - self.start_time
            return time.time() - self.start_time
        return None

    @property
    def is_running(self) -> bool:
        """是否正在运行"""
        return self.status == TaskStatus.RUNNING and self.process is not None

    def add_output(self, line: str):
        """添加输出行"""
        self.output_lines.append(line)

    def add_node(self, node_type: str, tool_name: str = None):
        """记录关键节点"""
        self.node_history.append({
            "type": node_type,
            "tool_name": tool_name,
            "time": time.time()
        })

    def get_recent_output(self, n: int = 20) -> str:
        """获取最近 n 行输出"""
        lines = self.output_lines[-n:]
        return "\n".join(lines) if lines else "(无输出)"

    def to_dict(self) -> dict:
        """序列化"""
        return {
            "id": self.id,
            "prompt": self.prompt,
            "session_id": self.session_id,
            "status": self.status.value,
            "output_lines": self.output_lines,
            "start_time": self.start_time,
            "end_time": self.end_time,
            "error": self.error,
        }


class TaskManager:
    """任务管理器"""

    def __init__(self):
        self.tasks: Dict[str, Task] = {}  # task_id -> Task
        self.session_tasks: Dict[str, str] = {}  # session_id -> task_id (当前任务)
        self._progress_callbacks: list = []  # 进度回调函数列表
        self._node_callbacks: list = []  # 关键节点回调函数列表

    def register_progress_callback(self, callback: Callable):
        """注册进度回调"""
        self._progress_callbacks.append(callback)

    def register_node_callback(self, callback: Callable):
        """注册关键节点回调"""
        self._node_callbacks.append(callback)

    def create(self, prompt: str, session_id: str) -> Task:
        """创建新任务"""
        task_id = f"task_{int(time.time() * 1000) % 1000000}"
        task = Task(task_id, prompt, session_id)
        self.tasks[task_id] = task
        self.session_tasks[session_id] = task_id
        return task

    def get(self, task_id: str) -> Optional[Task]:
        """获取任务"""
        return self.tasks.get(task_id)

    def get_session_task(self, session_id: str) -> Optional[Task]:
        """获取会话当前任务"""
        task_id = self.session_tasks.get(session_id)
        if task_id:
            return self.tasks.get(task_id)
        return None

    def start(self, task: Task, process: asyncio.subprocess.Process):
        """标记任务开始执行"""
        task.status = TaskStatus.RUNNING
        task.process = process
        task.start_time = time.time()

    async def stop(self, task_id: str) -> bool:
        """终止任务"""
        task = self.get(task_id)
        if task and task.is_running:
            try:
                task.process.kill()
                await task.process.wait()
                task.status = TaskStatus.STOPPED
                task.end_time = time.time()
                return True
            except Exception:
                pass
        return False

    def complete(self, task: Task, output: str = None):
        """标记任务完成"""
        task.status = TaskStatus.COMPLETED
        task.end_time = time.time()
        if output:
            task.add_output(output)

    def error(self, task: Task, error_msg: str):
        """标记任务错误"""
        task.status = TaskStatus.ERROR
        task.error = error_msg
        task.end_time = time.time()

    def timeout(self, task: Task):
        """标记任务超时"""
        task.status = TaskStatus.TIMEOUT
        task.end_time = time.time()

    def notify_progress(self, task: Task, line: str):
        """通知进度更新"""
        task.add_output(line)
        for callback in self._progress_callbacks:
            try:
                callback(task, line)
            except Exception:
                pass

    def notify_node(self, task: Task, node_event):
        """通知关键节点事件"""
        # 记录到任务历史
        task.add_node(node_event.type.value, node_event.tool_name)
        # 回调通知
        for callback in self._node_callbacks:
            try:
                callback(task, node_event)
            except Exception:
                pass

    def list_active(self) -> list:
        """列出所有活跃任务"""
        return [t for t in self.tasks.values() if t.status == TaskStatus.RUNNING]

    def cleanup_completed(self, max_age: int = 3600):
        """清理已完成任务（超过 max_age 秒）"""
        now = time.time()
        to_remove = []
        for task_id, task in self.tasks.items():
            if task.status != TaskStatus.RUNNING:
                if task.end_time and (now - task.end_time) > max_age:
                    to_remove.append(task_id)
        for task_id in to_remove:
            del self.tasks[task_id]
            # 清理 session_tasks 映射
            for sid, tid in list(self.session_tasks.items()):
                if tid == task_id:
                    del self.session_tasks[sid]


# 全局任务管理器
task_manager = TaskManager()