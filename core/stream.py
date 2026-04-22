"""流式事件处理模块 - 管理实时输出和进度通知"""
import os
import time
import asyncio
from dataclasses import dataclass, field
from typing import Optional, List, Callable, Awaitable, Any, Dict


class StreamEventType:
    """流事件类型常量"""
    TEXT = "text"               # 文本内容
    TOOL_USE = "tool_use"       # 工具开始
    TOOL_RESULT = "tool_result" # 工具完成
    ERROR = "error"             # 错误
    COMPLETE = "complete"       # 流结束


@dataclass
class StreamEvent:
    """统一的流事件"""
    type: str
    content: str = ""
    tool_name: Optional[str] = None
    is_error: bool = False
    metadata: dict = field(default_factory=dict)


class StreamBuffer:
    """累积进度状态，生成用户可见的进度文本"""

    def __init__(self, max_tools: int = 15):
        self.text_content: str = ""          # 累积的文本内容
        self.completed_tools: List[str] = [] # 已完成的工具列表（简单名称，向后兼容）
        self.completed_tool_details: List[str] = []  # 已完成工具的显示文本（带详情）
        self.current_tool: Optional[str] = None  # 当前执行的工具
        self.current_tool_input: Optional[Dict] = None  # 当前工具的 input 参数
        self.max_tools = max_tools           # 最大显示工具数
        self.error_count = 0

    def _format_tool_display(self, tool_name: str, tool_input: Dict = None) -> str:
        """将工具调用转为用户可读的描述"""
        if not tool_input:
            return tool_name
        if tool_name == "Read":
            path = tool_input.get("file_path", "")
            return f"读取 {os.path.basename(path)}" if path else "读取文件"
        elif tool_name == "Edit":
            path = tool_input.get("file_path", "")
            return f"编辑 {os.path.basename(path)}" if path else "编辑文件"
        elif tool_name == "Write":
            path = tool_input.get("file_path", "")
            return f"写入 {os.path.basename(path)}" if path else "写入文件"
        elif tool_name == "Bash":
            cmd = tool_input.get("command", "")
            cmd_preview = cmd[:50] + "..." if len(cmd) > 50 else cmd
            return f"执行 {cmd_preview}" if cmd else "执行命令"
        elif tool_name == "Grep":
            pattern = tool_input.get("pattern", "")
            return f"搜索 \"{pattern}\"" if pattern else "搜索代码"
        elif tool_name == "Glob":
            pattern = tool_input.get("pattern", "")
            return f"查找 {pattern}" if pattern else "查找文件"
        return tool_name

    def update(self, event: StreamEvent):
        """根据事件更新缓冲区状态"""
        if event.type == StreamEventType.TEXT:
            self.text_content = event.content  # 更新文本（替换而非追加，CLI 输出的是完整文本）
        elif event.type == StreamEventType.TOOL_USE:
            self.current_tool = event.tool_name
            self.current_tool_input = event.metadata.get("tool_input", {})
        elif event.type == StreamEventType.TOOL_RESULT:
            # 记录完成的工具描述
            if self.current_tool:
                display = self._format_tool_display(self.current_tool, self.current_tool_input)
                self.completed_tool_details.append(f"✓ {display}")
                if len(self.completed_tool_details) > self.max_tools:
                    self.completed_tool_details = self.completed_tool_details[-self.max_tools:]
                # 向后兼容
                self.completed_tools.append(self.current_tool)
                if len(self.completed_tools) > self.max_tools:
                    self.completed_tools = self.completed_tools[-self.max_tools:]
            self.current_tool = None
            self.current_tool_input = None
            if event.is_error:
                self.error_count += 1
        elif event.type == StreamEventType.ERROR:
            self.error_count += 1

    def get_progress_text(self) -> str:
        """生成累积进度文本"""
        lines = []

        # 已完成工具（最近 5 个，每个单独一行）
        if self.completed_tool_details:
            recent = self.completed_tool_details[-5:]
            for detail in recent:
                lines.append(detail)

        # 当前工具（带具体参数）
        if self.current_tool:
            display = self._format_tool_display(self.current_tool, self.current_tool_input)
            lines.append(f"⏳ {display}...")

        # 如果没有工具活动且有文本，显示文本预览
        if not lines and self.text_content:
            preview = self.text_content[:150]
            if len(self.text_content) > 150:
                preview += "..."
            lines.append(f"📝 {preview}")
        elif not lines:
            lines.append("⏳ 正在思考...")

        # 有工具活动时，如果文本够短也显示
        if self.current_tool and self.text_content and len(self.text_content) < 100:
            preview = self.text_content[:100]
            lines.append(f"📝 {preview}")

        return "\n".join(lines)

    def get_final_text(self) -> str:
        """获取最终的文本内容"""
        return self.text_content


class RateLimitedCallback:
    """节流回调包装器，防止 API 调用过频"""

    def __init__(
        self,
        callback: Callable[[Any], Awaitable[None]],
        min_interval: float = 0.5
    ):
        """
        Args:
            callback: 实际的回调函数
            min_interval: 最小调用间隔（秒）
        """
        self.callback = callback
        self.min_interval = min_interval
        self.last_call_time: float = 0
        self.pending_data: Optional[Any] = None
        self._flush_task: Optional[asyncio.Task] = None

    async def __call__(self, data: Any):
        """节流调用，快速调用时只保留最新的 data"""
        now = time.time()
        self.pending_data = data

        # 如果距离上次调用足够久，立即执行
        if now - self.last_call_time >= self.min_interval:
            await self._invoke()

    async def _invoke(self):
        """执行回调并清理状态"""
        if self.pending_data is not None:
            data = self.pending_data
            self.pending_data = None
            self.last_call_time = time.time()
            try:
                await self.callback(data)
            except Exception:
                pass  # 静默忽略回调错误（如限流、消息已删除）

    async def flush(self):
        """强制刷新 pending 数据"""
        if self.pending_data is not None:
            await self._invoke()

    async def start_background_flusher(self):
        """启动后台定时刷新协程（可选）"""
        while True:
            await asyncio.sleep(self.min_interval)
            if self.pending_data is not None:
                await self._invoke()
