import asyncio
import os
import json
import logging
from typing import Optional, Callable, Dict, Any
from enum import Enum

from core.task import TaskManager, Task, TaskStatus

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
        "auto": "bypassPermissions",
        "safe": "acceptEdits",
    }

    def _build_command(self, prompt, continue_session=False, stream_json=False, execution_mode="safe"):
        permission_mode = self.PERMISSION_MODES.get(execution_mode, "acceptEdits")
        cmd = [self.claude_path, "--print", "--permission-mode", permission_mode]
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

    def _parse_stream_json(self, line: str) -> Optional[NodeEvent]:
        """解析 stream-json 输出行，返回关键节点事件"""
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
                for item in content:
                    if item.get("type") == "tool_result":
                        tool_use_id = item.get("tool_use_id", "")
                        # 从 tool_use_result 提取工具名
                        tool_result = data.get("tool_use_result", {})
                        return NodeEvent(NodeType.TOOL_RESULT, {
                            "tool_name": tool_result.get("file", {}).get("filePath") if tool_result else None,
                            "tool_use_id": tool_use_id,
                            "is_error": item.get("is_error", False)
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
        node_callback: Optional[Callable[[NodeEvent], None]] = None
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
            progress_callback: 进度回调函数 (task, line) -> None
            node_callback: 关键节点回调函数 (NodeEvent) -> None，用于实时通知

        Returns:
            (Task, output_text) 元组
        """
        # 创建任务
        task = self.task_manager.create(prompt, session_id)
        cwd = working_dir or self.default_working_dir
        cmd = self._build_command(prompt, continue_session, stream_json=True, execution_mode=execution_mode)
        env = os.environ.copy()
        env["PATH"] = "/usr/bin:/usr/local/bin:" + env.get("PATH", "")

        logger.info(f"[CMD] 执行参数: cwd={cwd}, session_id={session_id}, continue={continue_session}")
        logger.info(f"[CMD] 命令: {cmd}")
        logger.debug(f"[CMD] 环境PATH: {env.get('PATH')}")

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

            # 实时读取 JSON 输出
            output_lines = []
            text_chunks = []  # 收集文本内容用于最终输出
            last_tool_name = None  # 用于追踪 tool_result 对应的工具

            while True:
                try:
                    line = await asyncio.wait_for(
                        process.stdout.readline(), timeout=timeout
                    )
                except asyncio.TimeoutError:
                    process.kill()
                    await process.wait()
                    self.task_manager.timeout(task)
                    return task, "[超时] 任务执行超过 {} 秒，已终止".format(timeout)

                if not line:
                    break

                text = line.decode("utf-8", errors="replace").strip()
                if not text:
                    continue

                output_lines.append(text)

                # 解析关键节点
                node_event = self._parse_stream_json(text)
                if node_event:
                    # 追踪 tool_use 以关联 tool_result
                    if node_event.type == NodeType.TOOL_USE:
                        last_tool_name = node_event.tool_name

                    # 补充 tool_name 到 tool_result
                    if node_event.type == NodeType.TOOL_RESULT and not node_event.data.get("tool_name"):
                        node_event.data["tool_name"] = last_tool_name

                    # 通知关键节点
                    self.task_manager.notify_node(task, node_event)
                    if node_callback:
                        try:
                            if asyncio.iscoroutinefunction(node_callback):
                                await node_callback(node_event)
                            else:
                                node_callback(node_event)
                        except Exception as e:
                            logger.warning(f"节点回调失败: {e}")

                # 提取文本内容用于最终输出
                try:
                    data = json.loads(text)
                    if data.get("type") == "assistant":
                        message = data.get("message", {})
                        if isinstance(message, dict):
                            content = message.get("content", [])
                            for item in content:
                                if item.get("type") == "text":
                                    text_chunks.append(item.get("text", ""))
                except Exception:
                    pass

                # 通知原始进度
                self.task_manager.notify_progress(task, text)
                if progress_callback:
                    try:
                        progress_callback(task, text)
                    except Exception as e:
                        logger.warning(f"进度回调失败: {e}")

            # 读取 stderr（如果有）
            stderr_output = ""
            try:
                stderr_data = await asyncio.wait_for(process.stderr.read(), timeout=1)
                stderr_output = stderr_data.decode("utf-8", errors="replace").strip()
            except Exception:
                pass

            await process.wait()

            # 构建最终输出
            # 从 result 中获取最终文本
            final_result = ""
            for line in output_lines:
                try:
                    data = json.loads(line)
                    if data.get("type") == "result" and data.get("subtype") == "success":
                        final_result = data.get("result", "")
                        break
                except json.JSONDecodeError:
                    pass

            # 如果没有 result，使用收集的文本
            if not final_result and text_chunks:
                final_result = "\n".join(text_chunks)

            # 如果都没有，用原始输出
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
