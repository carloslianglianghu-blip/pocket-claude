#!/usr/bin/env python3
"""钉钉机器人客户端"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import asyncio
import logging
import dingtalk_stream

from config.settings import settings
from core.claude_client import ClaudeClient, NodeEvent, NodeType
from core.session import SessionManager
from core.task import task_manager, TaskStatus
from core.single_instance import SingleInstance
from core.stream import StreamEvent, StreamBuffer, StreamEventType
from bot.messages import split_message

logger = logging.getLogger(__name__)


class DingTalkEventHandler(dingtalk_stream.EventHandler):
    """处理钉钉事件回调"""

    def __init__(self, session_manager: SessionManager):
        self.session_manager = session_manager

    async def process(self, event):
        """处理事件"""
        event_type = event.event_type
        logger.info(f"收到事件: {event_type}")
        return dingtalk_stream.AckMessage.STATUS_OK


class DingTalkChatbotHandler(dingtalk_stream.ChatbotHandler):
    """处理钉钉消息"""

    def __init__(self, session_manager: SessionManager, claude_client: ClaudeClient):
        super().__init__()
        self.session_manager = session_manager
        self.claude_client = claude_client

    async def process(self, callback: dingtalk_stream.CallbackMessage):
        """处理消息"""
        try:
            message = callback.data
            chatbot_msg = dingtalk_stream.ChatbotMessage.from_dict(message)

            # 获取发送者信息
            sender_nick = chatbot_msg.sender_nick or "用户"
            sender_id = chatbot_msg.sender_id

            logger.info(f"收到消息: sender={sender_nick}")

            # 获取文本内容
            user_text = ""
            if chatbot_msg.text and chatbot_msg.text.content:
                user_text = chatbot_msg.text.content.strip()

            if not user_text:
                return dingtalk_stream.AckMessage.STATUS_OK, "no text"

            logger.info(f"消息内容: {user_text}")

            # 处理命令
            if user_text.startswith("/"):
                reply = await self._handle_command(user_text, sender_id, chatbot_msg)
                if reply:
                    # 命令回复（分片）
                    chunks = split_message(reply)
                    for chunk in chunks:
                        self.reply_text(chunk, chatbot_msg)
            else:
                # 消息处理（使用 AI 卡片实时通知）
                await self._handle_message(user_text, sender_id, chatbot_msg)

            return dingtalk_stream.AckMessage.STATUS_OK, "ok"

        except Exception as e:
            logger.error(f"处理消息失败: {e}", exc_info=True)
            return dingtalk_stream.AckMessage.STATUS_OK, "error"

    async def _handle_command(self, command: str, sender_id: str, chatbot_msg) -> str:
        """处理命令"""
        cmd = command.strip().lower()

        # /projects 命令 - 列出所有项目（优先匹配，避免被 /project 拦截）
        if cmd in ["/projects", "/项目列表"]:
            projects = self.session_manager.list_projects()
            if not projects:
                return "📂 暂无项目记录\n使用 /project <目录> 创建新项目"
            lines = ["📂 项目列表"]
            for i, p in enumerate(projects, 1):
                active_mark = " (活跃)" if p["is_active"] else ""
                lines.append(f"{i}. {p['path']}{active_mark} 💬 {p['history_count']}轮")
            lines.append("")
            lines.append("使用 /project <编号或路径> 切换项目")
            return "\n".join(lines)

        # /project 命令不需要活跃会话
        if cmd.startswith("/project"):
            args = command.strip().split(maxsplit=1)
            if len(args) == 1:
                # 显示当前目录
                session = self.session_manager.get_active()
                current_dir = session.working_dir if session else "暂未选择"
                logger.info(f"[PROJECT] 查询当前目录: active_working_dir={self.session_manager.active_working_dir}, result={current_dir}")
                return f"📂 当前目录: {current_dir}"
            else:
                # 切换目录
                new_path = args[1].strip()
                # 支持编号切换
                if new_path.isdigit():
                    project_path = self.session_manager.get_project_by_index(int(new_path))
                    if not project_path:
                        return f"❌ 项目编号 {new_path} 不存在，使用 /projects 查看列表"
                    new_path = project_path
                    logger.info(f"[PROJECT] 编号切换: index={args[1]}, path={new_path}")
                else:
                    raw_path = new_path
                    if new_path.startswith("~"):
                        new_path = os.path.expanduser(new_path)
                    logger.info(f"[PROJECT] 路径切换: raw_path={raw_path}, expanded={new_path}, abs={os.path.abspath(new_path)}")
                session, error = self.session_manager.switch_project(new_path)
                if error:
                    return f"❌ {error}"
                logger.info(f"[PROJECT] 切换结果: session_id={session.id}, session.working_dir={session.working_dir}")
                logger.info(f"[PROJECT] active_working_dir={self.session_manager.active_working_dir}")
                logger.debug(f"[PROJECT] project_sessions={self.session_manager.project_sessions}")
                return f"✅ 已切换目录: {session.working_dir}\n📝 会话ID: {session.id}\n💬 对话轮数: {len(session.history)}"

        # 其他命令需要活跃会话
        session = self.session_manager.get_active()
        if not session:
            return "⚠️ 暂未选择工作项目，请使用 /project <目录> 选择或创建项目"

        if cmd in ["/start", "/开始"]:
            return f"""🤖 Claude Code 钉钉助手已启动

📂 当前目录: {session.working_dir}
📝 会话ID: {session.id}

直接发送消息即可与 Claude Code 交互。

命令列表:
/start - 启动/重置
/help - 帮助信息
/project [编号或路径] - 切换工作目录
/projects - 列出所有项目
/sync - 同步 Claude Code 项目
/mode [auto|safe] - 查看或切换执行模式
/clear - 清空当前会话
/status - 查看状态
/stop - 终止当前任务
/logs - 查看任务输出日志
"""

        elif cmd in ["/help", "/帮助"]:
            return """📖 使用帮助

基础命令:
  /start - 启动助手
  /help - 显示帮助

项目管理:
  /projects - 列出所有已访问项目
  /sync - 从 Claude Code 同步项目
  /project - 显示当前工作目录
  /project <编号> - 按编号切换项目
  /project <路径> - 切换到新目录

执行模式:
  /mode - 显示当前执行模式
  /mode auto - 自动模式（跳过所有确认）
  /mode safe - 安全模式（自动接受编辑）

会话管理:
  /clear - 清空对话上下文
  /status - 显示会话状态
  /stop - 终止当前任务
  /logs - 查看任务输出日志

使用方式:
  直接发送文本消息，Claude Code 会执行并返回结果。
"""

        elif cmd in ["/status", "/状态"]:
            task = task_manager.get_session_task(session.id)
            lines = [
                "📊 会话状态",
                f"会话ID: {session.id}",
                f"工作目录: {session.working_dir}",
                f"状态: {session.status}",
                f"执行模式: {session.execution_mode}",
                f"对话轮数: {len(session.history)}"
            ]
            if task:
                lines.append("")
                lines.append("📋 当前任务")
                lines.append(f"任务ID: {task.id}")
                lines.append(f"任务状态: {task.status.value}")
                lines.append(f"指令: {task.prompt[:50]}")
                if task.duration is not None:
                    lines.append(f"执行时间: {task.duration:.1f}s")
                if task.output_lines:
                    lines.append(f"输出行数: {len(task.output_lines)}")
            return "\n".join(lines)

        elif cmd in ["/clear", "/清空"]:
            self.session_manager.clear()
            return "✅ 会话已清空"

        elif cmd in ["/stop", "/终止"]:
            task = task_manager.get_session_task(session.id)
            if not task or not task.is_running:
                return "❌ 没有正在运行的任务"
            success = await task_manager.stop(task.id)
            if success:
                session.status = "idle"
                self.session_manager._save(session)
                return f"✅ 任务已终止\n⏱ 执行时间: {task.duration:.1f}s\n📝 输出行数: {len(task.output_lines)}"
            return "❌ 终止任务失败"

        elif cmd in ["/logs", "/日志"]:
            task = task_manager.get_session_task(session.id)
            if not task:
                return "❌ 没有任务记录"
            # 解析参数
            args = command.strip().split()
            n = 20
            if len(args) > 1 and args[1].isdigit():
                n = min(int(args[1]), 100)
            logs = task.get_recent_output(n)
            header = f"📋 任务日志 (最近 {n} 行)\n任务ID: {task.id}\n状态: {task.status.value}\n"
            if task.duration is not None:
                header += f"执行时间: {task.duration:.1f}s\n"
            header += "---"
            return header + "\n" + logs

        elif cmd.startswith("/mode"):
            mode_descriptions = {
                "auto": "自动模式 - 自动处理所有权限请求 (dontAsk)",
                "safe": "安全模式 - 自动接受编辑，其他需确认 (acceptEdits)",
            }
            args = command.strip().split(maxsplit=1)
            if len(args) == 1:
                desc = mode_descriptions.get(session.execution_mode, session.execution_mode)
                return f"🔧 当前执行模式: {session.execution_mode}\n{desc}"
            mode = args[1].strip().lower()
            if mode not in mode_descriptions:
                return f"❌ 未知模式: {mode}\n可选: auto, safe"
            session.execution_mode = mode
            self.session_manager._save(session)
            return f"✅ 执行模式已切换为: {mode}\n{mode_descriptions[mode]}"

        elif cmd in ["/sync", "/同步"]:
            new_count, existing_count = self.session_manager.sync_claude_projects()
            total = new_count + existing_count
            return f"🔄 项目同步完成\n新增: {new_count} 个\n已存在: {existing_count} 个\n总计: {total} 个项目\n使用 /projects 查看列表"

        else:
            return f"未知命令: {command}\n发送 /help 查看帮助"

    async def _handle_message(self, text: str, sender_id: str, chatbot_msg):
        """处理普通消息（使用 AI 卡片实时通知）"""
        session = self.session_manager.get_active()
        if not session:
            self.reply_text("⚠️ 暂未选择工作项目，请使用 /project <目录> 选择或创建项目", chatbot_msg)
            return

        logger.info(f"执行消息: working_dir={session.working_dir}, session_id={session.id}")

        # 检查是否有正在运行的任务
        current_task = task_manager.get_session_task(session.id)
        if current_task and current_task.is_running:
            # 创建 AI 卡片显示当前任务状态（而非文本通知）
            from dingtalk_stream import AIMarkdownCardInstance
            ai_card_status = AIMarkdownCardInstance(self.dingtalk_client, chatbot_msg)
            ai_card_status.set_title_and_logo("Claude Code", "")
            try:
                ai_card_status.ai_start()
                # 显示当前任务进度信息
                status_text = (
                    f"⏳ **任务正在执行中**\n\n"
                    f"- 任务ID: `{current_task.id}`\n"
                    f"- 执行时间: `{current_task.duration:.1f}s`\n"
                    f"- 提示: 使用 `/stop` 终止，或 `/logs` 查看输出"
                )
                ai_card_status.markdown = status_text
                await ai_card_status.async_finish(ai_card_status.card_instance_id, ai_card_status.get_card_data())
                logger.info(f"[AI_CARD] 任务状态卡片已发送")
            except Exception as e:
                # 降级为普通文本通知
                logger.warning(f"[AI_CARD] 显示任务状态失败: {e}")
                self.reply_text(
                    f"⏳ 有任务正在执行中...\n"
                    f"任务ID: {current_task.id}\n"
                    f"执行时间: {current_task.duration:.1f}s\n"
                    f"使用 /stop 终止，或 /logs 查看输出",
                    chatbot_msg
                )
            return

        # 创建 AI 卡片显示实时进度
        from dingtalk_stream import AIMarkdownCardInstance
        ai_card = AIMarkdownCardInstance(self.dingtalk_client, chatbot_msg)
        ai_card.set_title_and_logo("Claude Code", "")
        card_created = False
        try:
            ai_card.ai_start()
            card_created = True
            logger.info(f"[AI_CARD] 卡片创建成功, card_instance_id={ai_card.card_instance_id}")
        except Exception as e:
            logger.warning(f"[AI_CARD] 卡片创建失败，降级为普通消息: {e}", exc_info=True)
            ai_card = None

        session.status = "running"
        session.add_message("user", text)

        # 创建 StreamBuffer 累积进度状态
        stream_buffer = StreamBuffer()

        async def event_callback(event: StreamEvent, buffer: StreamBuffer):
            """统一事件回调 - 实时更新 AI 卡片"""
            buffer.update(event)
            progress = buffer.get_progress_text()
            logger.info(f"[STREAM] 进度更新: {progress[:100]}")
            if ai_card and ai_card.card_instance_id:
                try:
                    # 先设置 INPUTING 状态（仅首次）
                    if not ai_card.inputing_status:
                        from dingtalk_stream.card_replier import AICardStatus
                        await ai_card.async_put_card_data(
                            ai_card.card_instance_id,
                            ai_card.get_card_data(AICardStatus.INPUTING)
                        )
                        ai_card.inputing_status = True

                    # 异步流式更新
                    await ai_card.async_streaming(
                        ai_card.card_instance_id,
                        "msgContent",
                        progress,
                        append=False,
                        finished=False,
                        failed=False
                    )
                    logger.info(f"[AI_CARD] async_streaming 成功")
                except Exception as e:
                    logger.warning(f"[AI_CARD] 更新卡片失败: {e}", exc_info=True)

        # 使用任务追踪执行（使用新的 event_callback）
        task, result = await self.claude_client.execute_with_task(
            text,
            session_id=session.id,
            continue_session=session.has_history,
            working_dir=session.working_dir,
            execution_mode=session.execution_mode,
            event_callback=event_callback
        )

        session.add_message("assistant", result)
        session.status = "idle"
        self.session_manager._save(session)

        # 标记 AI 卡片完成
        if ai_card and ai_card.card_instance_id:
            try:
                final_progress = stream_buffer.get_progress_text()
                # 统计工具执行情况
                tool_count = len(stream_buffer.completed_tool_details)
                error_count = stream_buffer.error_count
                duration = task.duration if task.duration else 0

                # 构建完成状态
                if error_count > 0:
                    status = f"⚠️ 执行完成（{error_count} 个错误）"
                else:
                    status = "✅ 执行完成"

                ai_card.markdown = (
                    f"{final_progress}\n\n"
                    f"---\n\n"
                    f"{status}\n"
                    f"⏱ 耗时 {duration:.1f}s · 🔧 {tool_count} 个操作\n"
                    f"👇 查看下方消息获取完整结果"
                )
                await ai_card.async_finish(ai_card.card_instance_id, ai_card.get_card_data())
                logger.info(f"[AI_CARD] async_finish 成功")
            except Exception as e:
                logger.warning(f"[AI_CARD] 完成卡片失败: {e}")

        # 发送完整回答（新消息，普通文本分片）
        chunks = split_message(result)
        for chunk in chunks:
            self.reply_text(chunk, chatbot_msg)


async def main():
    """启动钉钉机器人"""
    # 单实例保护
    instance = SingleInstance("dingtalk")
    if not instance.acquire():
        print("错误: 钉钉机器人已在运行中，请勿重复启动")
        return

    if not settings.dingtalk_client_id or not settings.dingtalk_client_secret:
        print("错误: 请设置 DINGTALK_CLIENT_ID 和 DINGTALK_CLIENT_SECRET 环境变量")
        print("\n获取方式:")
        print("1. 登录钉钉开发者平台: https://open-dev.dingtalk.com")
        print("2. 创建企业内部机器人")
        print("3. 获取 Client ID 和 Client Secret")
        instance.release()
        return

    # 设置代理
    if settings.https_proxy:
        os.environ["HTTPS_PROXY"] = settings.https_proxy

    # 初始化
    session_manager = SessionManager(settings.default_project_dir, platform="dingtalk")
    claude_client = ClaudeClient(
        claude_path=settings.claude_path,
        working_dir=settings.default_project_dir,
        task_manager=task_manager
    )

    # 创建客户端
    client = dingtalk_stream.DingTalkStreamClient(
        dingtalk_stream.Credential(
            client_id=settings.dingtalk_client_id,
            client_secret=settings.dingtalk_client_secret
        )
    )

    # 注册处理器
    client.register_all_event_handler(
        DingTalkEventHandler(session_manager)
    )
    client.register_callback_handler(
        dingtalk_stream.ChatbotMessage.TOPIC,
        DingTalkChatbotHandler(session_manager, claude_client)
    )

    print("钉钉机器人启动中...")
    try:
        await client.start()
    finally:
        instance.release()


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    asyncio.run(main())