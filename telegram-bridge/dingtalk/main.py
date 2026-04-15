#!/usr/bin/env python3
"""钉钉机器人客户端"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import asyncio
import logging
import uuid
import dingtalk_stream

from config.settings import settings
from core.claude_client import ClaudeClient
from core.session import SessionManager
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
                reply = await self._handle_command(user_text, sender_id)
            else:
                reply = await self._handle_message(user_text, sender_id)

            # 发送回复（分片）
            chunks = split_message(reply)
            for chunk in chunks:
                self.reply_text(chunk, chatbot_msg)

            return dingtalk_stream.AckMessage.STATUS_OK, "ok"

        except Exception as e:
            logger.error(f"处理消息失败: {e}", exc_info=True)
            return dingtalk_stream.AckMessage.STATUS_OK, "error"

    async def _handle_command(self, command: str, sender_id: str) -> str:
        """处理命令"""
        session = self.session_manager.get_active()
        if not session:
            session = self.session_manager.create(settings.default_project_dir)

        cmd = command.strip().lower()

        if cmd in ["/start", "/开始"]:
            return f"""🤖 Claude Code 钉钉助手已启动

📂 当前目录: {session.working_dir}
📝 会话ID: {session.id}

直接发送消息即可与 Claude Code 交互。

命令列表:
/start - 启动/重置
/help - 帮助信息
/project [path] - 查看或切换工作目录
/clear - 清空当前会话
/status - 查看状态
"""

        elif cmd in ["/help", "/帮助"]:
            return """📖 使用帮助

基础命令:
  /start - 启动助手
  /help - 显示帮助

项目管理:
  /project - 显示当前工作目录
  /project <path> - 切换到新目录

会话管理:
  /clear - 清空对话上下文
  /status - 显示会话状态

使用方式:
  直接发送文本消息，Claude Code 会执行并返回结果。
"""

        elif cmd in ["/status", "/状态"]:
            return f"""📊 会话状态
会话ID: {session.id}
工作目录: {session.working_dir}
状态: {session.status}
对话轮数: {len(session.history)}
"""

        elif cmd in ["/clear", "/清空"]:
            self.session_manager.clear()
            return "✅ 会话已清空"

        elif command.strip().lower().startswith("/project"):
            args = command.strip().split(maxsplit=1)
            if len(args) == 1:
                # 显示当前目录
                session = self.session_manager.get_active()
                current_dir = session.working_dir if session else self.session_manager.default_project_dir
                return f"📂 当前目录: {current_dir}"
            else:
                # 切换目录
                new_path = args[1].strip()
                if new_path.startswith("~"):
                    new_path = os.path.expanduser(new_path)
                session, error = self.session_manager.switch_project(new_path)
                if error:
                    return f"❌ {error}"
                return f"✅ 已切换目录: {session.working_dir}\n📝 会话ID: {session.id}\n💬 对话轮数: {len(session.history)}"

        else:
            return f"未知命令: {command}\n发送 /help 查看帮助"

    async def _handle_message(self, text: str, sender_id: str) -> str:
        """处理普通消息"""
        session = self.session_manager.get_active()
        if not session:
            session = self.session_manager.create(self.session_manager.default_project_dir)

        session.status = "running"
        session.add_message("user", text)

        # 执行 Claude Code，传入当前会话的工作目录
        result = await self.claude_client.execute(
            text,
            continue_session=session.has_history,
            working_dir=session.working_dir
        )

        session.add_message("assistant", result)
        session.status = "completed"
        self.session_manager._save(session)

        return result


async def main():
    """启动钉钉机器人"""
    if not settings.dingtalk_client_id or not settings.dingtalk_client_secret:
        print("错误: 请设置 DINGTALK_CLIENT_ID 和 DINGTALK_CLIENT_SECRET 环境变量")
        print("\n获取方式:")
        print("1. 登录钉钉开发者平台: https://open-dev.dingtalk.com")
        print("2. 创建企业内部机器人")
        print("3. 获取 Client ID 和 Client Secret")
        return

    # 设置代理
    if settings.https_proxy:
        os.environ["HTTPS_PROXY"] = settings.https_proxy

    # 初始化
    session_manager = SessionManager(settings.default_project_dir)
    claude_client = ClaudeClient(
        claude_path=settings.claude_path,
        working_dir=settings.default_project_dir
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
    await client.start()


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    asyncio.run(main())