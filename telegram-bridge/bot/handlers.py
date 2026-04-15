import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import asyncio
from telegram import Update
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes

from config.settings import settings
from core.claude_client import ClaudeClient
from core.session import SessionManager
from bot.messages import split_message

# 全局会话管理器
session_manager = SessionManager(settings.default_project_dir)


def check_user(user_id):
    """验证用户身份"""
    if settings.telegram_user_id and user_id != settings.telegram_user_id:
        return False
    return True


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """处理 /start 命令"""
    if not check_user(update.effective_user.id):
        await update.message.reply_text("未授权的用户")
        return

    # 创建默认会话
    session = session_manager.get_active()
    if not session:
        session = session_manager.create(settings.default_project_dir)

    welcome = """🤖 Claude Code Telegram Bridge 已启动

📂 当前目录: {}
📝 会话ID: {}

直接发送消息即可与 Claude Code 交互。

命令列表:
/start - 启动/重置
/help - 帮助信息
/project [path] - 查看或切换工作目录
/clear - 清空当前会话
/status - 查看状态
""".format(session.working_dir, session.id)

    await update.message.reply_text(welcome)


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """处理 /help 命令"""
    if not check_user(update.effective_user.id):
        return

    help_text = """📖 使用帮助

基础命令:
  /start - 启动 Bot，显示状态
  /help - 显示此帮助

项目管理:
  /project - 显示当前工作目录
  /project <path> - 切换到新目录

会话管理:
  /clear - 清空当前对话上下文
  /status - 显示会话状态

使用方式:
  直接发送文本消息，Claude Code 会执行并返回结果。
  支持多轮对话，上下文会被保留。
"""
    await update.message.reply_text(help_text)


async def cmd_project(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """处理 /project 命令"""
    if not check_user(update.effective_user.id):
        return

    args = context.args
    if not args:
        session = session_manager.get_active()
        current_dir = session.working_dir if session else session_manager.default_project_dir
        await update.message.reply_text("📂 当前目录: {}".format(current_dir))
        return

    new_path = args[0]
    if new_path.startswith("~"):
        new_path = os.path.expanduser(new_path)

    session, error = session_manager.switch_project(new_path)
    if error:
        await update.message.reply_text("❌ {}".format(error))
        return

    await update.message.reply_text("✅ 已切换目录: {}\n📝 会话ID: {}\n💬 对话轮数: {}".format(
        session.working_dir, session.id, len(session.history)
    ))


async def cmd_clear(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """处理 /clear 命令"""
    if not check_user(update.effective_user.id):
        return

    if session_manager.clear():
        await update.message.reply_text("✅ 会话已清空")
    else:
        await update.message.reply_text("❌ 没有活跃会话")


async def cmd_status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """处理 /status 命令"""
    if not check_user(update.effective_user.id):
        return

    session = session_manager.get_active()
    if not session:
        await update.message.reply_text("❌ 没有活跃会话，使用 /start 创建")
        return

    status_text = """📊 会话状态
会话ID: {}
工作目录: {}
状态: {}
对话轮数: {}
""".format(session.id, session.working_dir, session.status, len(session.history))
    await update.message.reply_text(status_text)


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """处理普通文本消息"""
    if not check_user(update.effective_user.id):
        return

    user_text = update.message.text
    session = session_manager.get_active()
    if not session:
        session = session_manager.create(session_manager.default_project_dir)

    session.status = "running"
    session.add_message("user", user_text)

    # 发送"执行中"提示
    await update.message.reply_text("⏳ 正在执行...")

    # 调用 Claude Code，传入当前会话的工作目录
    client = ClaudeClient(claude_path=settings.claude_path)

    result = await client.execute(
        user_text,
        continue_session=session.has_history,
        working_dir=session.working_dir
    )

    session.add_message("assistant", result)
    session.status = "completed"
    session_manager._save(session)  # 持久化

    # 发送结果（自动分片）
    chunks = split_message(result)
    for chunk in chunks:
        await update.message.reply_text(chunk)


def main():
    """启动 Bot"""
    if not settings.telegram_bot_token:
        print("错误: 请设置 TELEGRAM_BOT_TOKEN 环境变量")
        return

    # 设置代理
    proxy_url = settings.https_proxy
    if proxy_url:
        os.environ["HTTPS_PROXY"] = proxy_url

    # 创建应用
    app = Application.builder().token(settings.telegram_bot_token).build()

    # 注册命令处理器
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("help", cmd_help))
    app.add_handler(CommandHandler("project", cmd_project))
    app.add_handler(CommandHandler("clear", cmd_clear))
    app.add_handler(CommandHandler("status", cmd_status))

    # 注册消息处理器
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))

    print("Bot 启动中...")
    app.run_polling()


if __name__ == "__main__":
    main()
