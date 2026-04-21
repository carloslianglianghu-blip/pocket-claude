import asyncio
import os
import json
import logging
from typing import Optional, Callable, Dict, Any, Union, List
from enum import Enum

from core.task import TaskManager, Task, TaskStatus
from core.stream import StreamEvent, StreamEventType

logger = logging.getLogger(__name__)


class NodeType(Enum):
    """关键节点类型"""
    INIT = "init"               # 任务初始化
    TOOL_USE = "tool_use"       # 工具调用开始（阶段性任务）
    TOOL_RESULT = "tool_result" # 工具调用结果
    RESULT = "result"           # 任务完成
    ERROR = "error"             # 任务错误
    RETRY = "retry"             # 需要重试


class NodeEvent:
    """关键节点事件"""

    def __init__(self, node_type: NodeType, data: Dict[str, Any]):
        self.type = node_type
        self.data = data

    @property
    def tool_name(self) -> Optional[str]:
        """工具名称（仅 tool_use/tool_result 有）"""
        if self.type == NodeType.TOOL_USE:
            return self.data.get("name")
        elif self.type == NodeType.TOOL_RESULT:
            return self.data.get("tool_name")
        return None

    @property
    def is_error(self) -> bool:
        """是否错误状态"""
        return self.type == NodeType.ERROR or self.type == NodeType.RETRY

    @property
    def duration_ms(self) -> Optional[int]:
        """执行时长（仅 result 有）"""
        if self.type == NodeType.RESULT:
            return self.data.get("duration_ms")
        return None

    def to_notification(self) -> str:
        """转换为通知文本"""
        if self.type == NodeType.INIT:
            return "🚀 任务开始"
        elif self.type == NodeType.TOOL_USE:
            tool = self.tool_name or "未知工具"
            return f"🔧 执行工具: {tool}"
        elif self.type == NodeType.TOOL_RESULT:
            tool = self.tool_name or "未知工具"
            return f"✓ 工具完成: {tool}"
        elif self.type == NodeType.RESULT:
            duration = self.duration_ms or 0
            seconds = duration / 1000
            return f"✅ 任务完成，耗时 {seconds:.1f}s"
        elif self.type == NodeType.ERROR:
            return f"❌ 任务错误"
        elif self.type == NodeType.RETRY:
            attempt = self.data.get("attempt", 0)
            return f"⚠️ 需要重试 (第{attempt}次)"
        return ""


class ClaudeClient:
    """封装 Claude Code CLI 调用"""

    def __init__(self, claude_path="claude", working_dir=None, task_manager: Optional[TaskManager] = None):
        self.claude_path = claude_path
        self.default_working_dir = working_dir or os.getcwd()
        self.task_manager = task_manager

    # execution_mode -> permission-mode 映射
    PERMISSION_MODES = {
        "auto": "dontAsk",  # bypassPermissions 在 root 下被禁止
        "safe": "acceptEdits",
        "plan": "plan",  # 只读模式，不执行修改操作
    }

    # 各模式允许的工具
    ALLOWED_TOOLS = {
        "auto": ["Bash", "Read", "Edit", "Write", "Grep", "Glob", "WebFetch", "WebSearch"],
        "safe": ["Read", "Edit", "Write", "Grep", "Glob"],  # safe 模式不自动允许 Bash
        "plan": ["Read", "Grep", "Glob", "WebFetch", "WebSearch"],  # plan 模式只允许只读工具
    }

    def _build_command(self, prompt, continue_session=False, stream_json=False, execution_mode="safe"):
        permission_mode = self.PERMISSION_MODES.get(execution_mode, "acceptEdits")
        cmd = [self.claude_path, "--print", "--permission-mode", permission_mode]

        # 添加允许的工具列表
        allowed_tools = self.ALLOWED_TOOLS.get(execution_mode, self.ALLOWED_TOOLS["safe"])
        if allowed_tools:
            cmd.extend(["--allowed-tools", ",".join(allowed_tools)])

        if stream_json:
            cmd.extend(["--output-format", "stream-json", "--verbose"])
        if continue_session:
            cmd.append("--continue")
        cmd.append(prompt)
        return cmd

    async def execute(self, prompt, continue_session=False, working_dir=None, timeout=300):
        """执行 Claude Code 命令，返回输出文本"""
        cwd = working_dir or self.default_working_dir
        cmd = self._build_command(prompt, continue_session)
        env = os.environ.copy()
        # 确保 PATH 包含常用路径
        env["PATH"] = "/usr/bin:/usr/local/bin:" + env.get("PATH", "")

        try:
            process = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=cwd,
                env=env,
            )
            try:
                stdout, stderr = await asyncio.wait_for(
                    process.communicate(), timeout=timeout
                )
            except asyncio.TimeoutError:
                process.kill()
                await process.communicate()
                return "[超时] 任务执行超过 {} 秒，已终止".format(timeout)

            output = stdout.decode("utf-8", errors="replace").strip()
            error = stderr.decode("utf-8", errors="replace").strip()

            if process.returncode != 0 and not output:
                return "[错误] {}".format(error or "未知错误")

            return output or "(无输出)"

        except FileNotFoundError:
            return "[错误] 找不到 claude 命令，请确认已安装 Claude Code CLI"
        except Exception as e:
            return "[错误] {}".format(str(e))

    async def execute_stream(self, prompt, continue_session=False, working_dir=None, timeout=300):
        """执行并实时产出输出（后续用于进度追踪）"""
        cwd = working_dir or self.default_working_dir
        cmd = self._build_command(prompt, continue_session)
        env = os.environ.copy()

        try:
            process = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                cwd=cwd,
                env=env,
            )

            buffer = []
            while True:
                try:
                    line = await asyncio.wait_for(
                        process.stdout.readline(), timeout=timeout
                    )
                except asyncio.TimeoutError:
                    process.kill()
                    buffer.append("[超时] 已终止")
                    break

                if not line:
                    break

                text = line.decode("utf-8", errors="replace").strip()
                if text:
                    buffer.append(text)
                    yield text

            await process.wait()
            yield "[DONE]"

        except Exception as e:
            yield "[错误] {}".format(str(e))

    def _parse_stream_json(self, line: str) -> Union[NodeEvent, StreamEvent, None]:
        """解析 stream-json 输出行，返回节点事件或流事件

        返回类型：
        - NodeEvent: 关键节点（INIT, TOOL_USE, TOOL_RESULT, RESULT, ERROR）
        - StreamEvent: 文本内容（TEXT）
        - None: 无法解析或无关事件
        """
        try:
            data = json.loads(line)
        except json.JSONDecodeError:
            return None

        try:
            msg_type = data.get("type")

            if msg_type == "system":
                subtype = data.get("subtype")
                if subtype == "init":
                    return NodeEvent(NodeType.INIT, data)
                elif subtype == "api_retry":
                    return NodeEvent(NodeType.RETRY, data)

            elif msg_type == "assistant":
                message = data.get("message", {})
                if not isinstance(message, dict):
                    return None
                content = message.get("content", [])

                # 新增：优先提取文本内容用于流式显示
                text_parts = []
                for item in content:
                    if item.get("type") == "text":
                        text_parts.append(item.get("text", ""))
                if text_parts:
                    return StreamEvent(
                        type=StreamEventType.TEXT,
                        content="\n".join(text_parts)
                    )

                # 工具调用
                for item in content:
                    if item.get("type") == "tool_use":
                        return NodeEvent(NodeType.TOOL_USE, {
                            "name": item.get("name"),
                            "id": item.get("id"),
                            "input": item.get("input", {})
                        })

            elif msg_type == "user":
                message = data.get("message", {})
                if not isinstance(message, dict):
                    return None
                content = message.get("content", [])
                if not isinstance(content, list):
                    return None
                for item in content:
                    if not isinstance(item, dict):
                        continue
                    if item.get("type") == "tool_result":
                        tool_use_id = item.get("tool_use_id", "")
                        is_error = item.get("is_error", False)
                        # tool_use_id 格式: "toolu_01xxx"，用于关联之前的工具调用
                        return NodeEvent(NodeType.TOOL_RESULT, {
                            "tool_use_id": tool_use_id,
                            "is_error": is_error
                        })

            elif msg_type == "result":
                subtype = data.get("subtype")
                if subtype == "success":
                    return NodeEvent(NodeType.RESULT, data)
                elif subtype == "error":
                    return NodeEvent(NodeType.ERROR, data)

            return None
        except Exception as e:
            logger.warning(f"[PARSE] 解析节点失败: {e}, line[:200]={line[:200]}")
            return None

    async def execute_with_task(
        self,
        prompt: str,
        session_id: str,
        continue_session: bool = False,
        working_dir: str = None,
        timeout: int = 300,
        execution_mode: str = "safe",
        progress_callback=None,
        node_callback: Optional[Callable[[NodeEvent], None]] = None,
        event_callback: Optional[Callable[[StreamEvent], None]] = None,
    ) -> tuple:
        """
        执行任务并返回 (task, output)

        Args:
            prompt: 用户输入
            session_id: 会话 ID
            continue_session: 是否继续会话
            working_dir: 工作目录
            timeout: 超时时间
            execution_mode: 执行模式 (auto/safe)
            progress_callback: [已废弃] 进度回调函数 (task, line) -> None
            node_callback: [已废弃] 关键节点回调函数 (NodeEvent) -> None
            event_callback: [推荐] 统一事件回调函数 (StreamEvent) -> None，用于实时通知

        Returns:
            (Task, output_text) 元组
        """
        from core.stream import StreamBuffer

        # 创建任务
        task = self.task_manager.create(prompt, session_id)
        cwd = working_dir or self.default_working_dir
        cmd = self._build_command(prompt, continue_session, stream_json=True, execution_mode=execution_mode)
        env = os.environ.copy()
        env["PATH"] = "/usr/bin:/usr/local/bin:" + env.get("PATH", "")

        logger.info(f"[CMD] 执行参数: cwd={cwd}, session_id={session_id}, continue={continue_session}")
        logger.info(f"[CMD] 命令: {cmd}")
        logger.debug(f"[CMD] 环境PATH: {env.get('PATH')}")

        # 创建事件队列（生产者-消费者解耦）
        event_queue: asyncio.Queue = asyncio.Queue()
        stream_buffer = StreamBuffer()

        try:
            process = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=cwd,
                env=env,
            )

            # 标记任务开始
            self.task_manager.start(task, process)

            # 工具调用 ID -> 工具名映射（用于关联 tool_result）
            tool_id_to_name: Dict[str, str] = {}
            tool_id_to_input: Dict[str, Dict] = {}

            # 消费者协程：处理队列中的事件
            async def event_consumer():
                """独立消费协程，不阻塞读取循环"""
                while True:
                    event = await event_queue.get()
                    if event is None:  # 结束信号
                        break

                    # 处理 StreamEvent
                    if isinstance(event, StreamEvent):
                        stream_buffer.update(event)
                        if event_callback:
                            try:
                                if asyncio.iscoroutinefunction(event_callback):
                                    await event_callback(event, stream_buffer)
                                else:
                                    event_callback(event, stream_buffer)
                            except Exception as e:
                                logger.warning(f"事件回调失败: {e}")

                    # 处理 NodeEvent（向后兼容）
                    elif isinstance(event, NodeEvent):
                        # 追踪工具名和 input
                        if event.type == NodeType.TOOL_USE:
                            tool_name = event.tool_name
                            tool_id = event.data.get("id", "")
                            tool_input = event.data.get("input", {})
                            if tool_id:
                                tool_id_to_name[tool_id] = tool_name
                                tool_id_to_input[tool_id] = tool_input
                            stream_buffer.current_tool = tool_name
                            stream_buffer.current_tool_input = tool_input

                        elif event.type == NodeType.TOOL_RESULT:
                            tool_use_id = event.data.get("tool_use_id", "")
                            # 从映射获取工具名和 input
                            tool_name = tool_id_to_name.get(tool_use_id)
                            tool_input = tool_id_to_input.get(tool_use_id)
                            if tool_name:
                                stream_buffer.current_tool = tool_name
                                stream_buffer.current_tool_input = tool_input
                                # 让 StreamBuffer.update 处理完成记录
                                se = StreamEvent(
                                    type=StreamEventType.TOOL_RESULT,
                                    tool_name=tool_name,
                                    is_error=event.is_error
                                )
                                stream_buffer.update(se)
                                if event_callback:
                                    try:
                                        if asyncio.iscoroutinefunction(event_callback):
                                            await event_callback(se, stream_buffer)
                                        else:
                                            event_callback(se, stream_buffer)
                                    except Exception as e:
                                        logger.warning(f"事件回调失败: {e}")

                        # 通过 event_callback 通知（新方式）- 仅 TOOL_USE
                        if event.type == NodeType.TOOL_USE and event_callback:
                            # 将 NodeEvent 转换为 StreamEvent 通知，包含 tool_input
                            se = StreamEvent(
                                type=StreamEventType.TOOL_USE,
                                tool_name=event.tool_name,
                                metadata={"tool_input": event.data.get("input", {})}
                            )
                            try:
                                if asyncio.iscoroutinefunction(event_callback):
                                    await event_callback(se, stream_buffer)
                                else:
                                    event_callback(se, stream_buffer)
                            except Exception as e:
                                logger.warning(f"事件回调失败: {e}")

                        # 向后兼容：通过 node_callback 通知
                        if node_callback:
                            try:
                                if asyncio.iscoroutinefunction(node_callback):
                                    await node_callback(event)
                                else:
                                    node_callback(event)
                            except Exception as e:
                                logger.warning(f"节点回调失败: {e}")

                    event_queue.task_done()

            # 启动消费者协程
            consumer_task = asyncio.create_task(event_consumer())

            # 生产者：读取 stdout 并入队
            output_lines = []
            last_tool_name = None

            while True:
                try:
                    line = await asyncio.wait_for(
                        process.stdout.readline(), timeout=timeout
                    )
                except asyncio.TimeoutError:
                    process.kill()
                    await process.wait()
                    # 发送结束信号并等待消费者
                    await event_queue.put(None)
                    try:
                        await asyncio.wait_for(consumer_task, timeout=2)
                    except asyncio.TimeoutError:
                        consumer_task.cancel()
                    self.task_manager.timeout(task)
                    return task, "[超时] 任务执行超过 {} 秒，已终止".format(timeout)

                if not line:
                    break

                text = line.decode("utf-8", errors="replace").strip()
                if not text:
                    continue

                output_lines.append(text)

                # 解析事件并入队（不阻塞）
                event = self._parse_stream_json(text)
                if event:
                    # 追踪 tool_use 以关联 tool_result
                    if isinstance(event, NodeEvent) and event.type == NodeType.TOOL_USE:
                        last_tool_name = event.tool_name
                    elif isinstance(event, NodeEvent) and event.type == NodeType.TOOL_RESULT:
                        if not event.data.get("tool_name"):
                            event.data["tool_name"] = last_tool_name

                    # 记录节点
                    if isinstance(event, NodeEvent):
                        self.task_manager.notify_node(task, event)

                    # 入队（非阻塞）
                    try:
                        event_queue.put_nowait(event)
                    except asyncio.QueueFull:
                        logger.warning("事件队列已满，跳过事件")

                # 通知原始进度（向后兼容）
                self.task_manager.notify_progress(task, text)
                if progress_callback:
                    try:
                        progress_callback(task, text)
                    except Exception as e:
                        logger.warning(f"进度回调失败: {e}")

            # 发送结束信号
            await event_queue.put(None)

            # 等待消费者完成
            try:
                await asyncio.wait_for(consumer_task, timeout=5)
            except asyncio.TimeoutError:
                consumer_task.cancel()
                logger.warning("消费者协程超时，已取消")

            # 读取 stderr
            stderr_output = ""
            try:
                stderr_data = await asyncio.wait_for(process.stderr.read(), timeout=1)
                stderr_output = stderr_data.decode("utf-8", errors="replace").strip()
            except Exception:
                pass

            await process.wait()

            # 构建最终输出（从 result 事件获取）
            final_result = ""
            for line in output_lines:
                try:
                    data = json.loads(line)
                    if data.get("type") == "result" and data.get("subtype") == "success":
                        final_result = data.get("result", "")
                        break
                except json.JSONDecodeError:
                    pass

            # 备用：使用 buffer 中的文本
            if not final_result:
                final_result = stream_buffer.get_final_text()

            # 再备用：使用原始输出
            if not final_result:
                final_result = "\n".join(output_lines)

            if process.returncode != 0 and not final_result:
                self.task_manager.error(task, stderr_output or "执行失败")
                return task, "[错误] {}".format(stderr_output or "执行失败")

            self.task_manager.complete(task, final_result)
            return task, final_result

        except FileNotFoundError:
            self.task_manager.error(task, "找不到 claude 命令")
            return task, "[错误] 找不到 claude 命令，请确认已安装 Claude Code CLI"
        except Exception as e:
            self.task_manager.error(task, str(e))
            return task, "[错误] {}".format(str(e))
