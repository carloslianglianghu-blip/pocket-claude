import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import asyncio
from telegram import Update
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes

from config.settings import settings
from core.claude_client import ClaudeClient, NodeEvent, NodeType
from core.session import SessionManager
from core.task import task_manager, TaskStatus
from core.single_instance import SingleInstance
from core.stream import StreamEvent, StreamBuffer, StreamEventType, RateLimitedCallback
from bot.messages import split_message

# 全局会话管理器
session_manager = SessionManager(settings.default_project_dir, platform="telegram")

# Claude 客户端（带任务管理）
claude_client = ClaudeClient(
    claude_path=settings.claude_path,
    task_manager=task_manager
)


def check_user(user_id):
    """验证用户身份"""
    if settings.telegram_user_id and user_id != settings.telegram_user_id:
        return False
    return True


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """处理 /start 命令"""
    uid = str(update.effective_user.id)
    if not check_user(update.effective_user.id):
        await update.message.reply_text("未授权的用户")
        return

    session = session_manager.get_active(user_id=uid)
    if not session:
        await update.message.reply_text(
            "⚠️ 暂未选择工作项目，请使用 /project <目录> 选择或创建项目"
        )
        return

    welcome = """🤖 Claude Code Telegram Bridge 已启动

📂 当前目录: {}
📝 会话ID: {}

直接发送消息即可与 Claude Code 交互。

命令列表:
/start - 启动/重置
/help - 帮助信息
/projects - 列出所有项目
/sync - 同步 Claude Code 项目
/project [编号或路径] - 切换工作目录
/mode [auto|safe] - 查看或切换执行模式
/clear - 清空当前会话
/status - 查看会话状态
/stop - 终止当前任务
/logs - 查看任务输出日志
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
  /projects - 列出所有已访问项目
  /sync - 从 Claude Code 同步项目
  /project - 显示当前工作目录
  /project <编号> - 按编号切换项目
  /project <路径> - 切换到新目录

执行模式:
  /mode - 显示当前执行模式
  /mode auto - 自动模式（跳过所有确认）
  /mode safe - 安全模式（自动接受编辑）
  /mode plan - 计划模式（只读不执行）

会话管理:
  /clear - 清空当前对话上下文
  /status - 显示会话状态
  /stop - 终止当前任务
  /logs - 查看任务输出日志

使用方式:
  直接发送文本消息，Claude Code 会执行并返回结果。
  支持多轮对话，上下文会被保留。
"""
    await update.message.reply_text(help_text)


async def cmd_project(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """处理 /project 命令"""
    uid = str(update.effective_user.id)
    if not check_user(update.effective_user.id):
        return

    args = context.args
    if not args:
        session = session_manager.get_active(user_id=uid)
        current_dir = session.working_dir if session else session_manager.default_project_dir
        await update.message.reply_text("📂 当前目录: {}".format(current_dir))
        return

    new_path = args[0]
    # 支持编号切换
    if new_path.isdigit():
        project_path = session_manager.get_project_by_index(int(new_path), user_id=uid)
        if not project_path:
            await update.message.reply_text("❌ 项目编号 {} 不存在，使用 /projects 查看列表".format(new_path))
            return
        new_path = project_path
    else:
        if new_path.startswith("~"):
            new_path = os.path.expanduser(new_path)

    session, error = session_manager.switch_project(new_path, user_id=uid)
    if error:
        await update.message.reply_text("❌ {}".format(error))
        return

    await update.message.reply_text("✅ 已切换目录: {}\n📝 会话ID: {}\n💬 对话轮数: {}".format(
        session.working_dir, session.id, len(session.history)
    ))


async def cmd_projects(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """处理 /projects 命令 - 列出所有项目"""
    uid = str(update.effective_user.id)
    if not check_user(update.effective_user.id):
        return

    projects = session_manager.list_projects(user_id=uid)
    if not projects:
        await update.message.reply_text("📂 暂无项目记录\n使用 /project <目录> 创建新项目")
        return

    lines = ["📂 项目列表"]
    for i, p in enumerate(projects, 1):
        active_mark = " (活跃)" if p["is_active"] else ""
        lines.append("{}{}{} 💬 {}轮".format(i, ". ", p["path"], p["history_count"]))
        if p["is_active"]:
            lines[-1] = "{}. {} (活跃) 💬 {}轮".format(i, p["path"], p["history_count"])
    lines.append("")
    lines.append("使用 /project <编号或路径> 切换项目")
    await update.message.reply_text("\n".join(lines))


async def cmd_clear(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """处理 /clear 命令"""
    uid = str(update.effective_user.id)
    if not check_user(update.effective_user.id):
        return

    if session_manager.clear(user_id=uid):
        await update.message.reply_text("✅ 会话已清空")
    else:
        await update.message.reply_text("❌ 没有活跃会话")


MODE_DESCRIPTIONS = {
    "auto": "自动模式 - 自动处理所有权限请求 (dontAsk)",
    "safe": "安全模式 - 自动接受编辑，其他需确认 (acceptEdits)",
    "plan": "计划模式 - 只读不执行，适合分析代码 (plan)",
}


async def cmd_mode(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """处理 /mode 命令 - 查看或切换执行模式"""
    uid = str(update.effective_user.id)
    if not check_user(update.effective_user.id):
        return

    session = session_manager.get_active(user_id=uid)
    if not session:
        await update.message.reply_text("❌ 没有活跃会话")
        return

    args = context.args
    if not args:
        desc = MODE_DESCRIPTIONS.get(session.execution_mode, session.execution_mode)
        await update.message.reply_text("🔧 当前执行模式: {}\n{}".format(session.execution_mode, desc))
        return

    mode = args[0].lower()
    if mode not in MODE_DESCRIPTIONS:
        await update.message.reply_text("❌ 未知模式: {}\n可选: auto, safe, plan".format(mode))
        return

    session.execution_mode = mode
    session_manager._save(session)
    await update.message.reply_text("✅ 执行模式已切换为: {}\n{}".format(mode, MODE_DESCRIPTIONS[mode]))


async def cmd_status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """处理 /status 命令"""
    uid = str(update.effective_user.id)
    if not check_user(update.effective_user.id):
        return

    session = session_manager.get_active(user_id=uid)
    if not session:
        await update.message.reply_text("❌ 没有活跃会话，使用 /start 创建")
        return

    # 获取任务信息
    task = task_manager.get_session_task(session.id)

    status_emoji = {"idle": "💤", "running": "⏳", "completed": "✅", "error": "❌"}

    lines = [
        "📊 会话状态",
        "会话ID: {}".format(session.id),
        "工作目录: {}".format(session.working_dir),
        "状态: {} {}".format(status_emoji.get(session.status, ""), session.status),
        "执行模式: {}".format(session.execution_mode),
        "对话轮数: {}".format(len(session.history)),
    ]

    if task:
        lines.append("")
        lines.append("📋 当前任务")
        lines.append("任务ID: {}".format(task.id))
        lines.append("任务状态: {}".format(task.status.value))
        lines.append("指令: {}".format(task.prompt[:50]))
        if task.duration is not None:
            lines.append("执行时间: {:.1f}s".format(task.duration))
        if task.output_lines:
            lines.append("输出行数: {}".format(len(task.output_lines)))

    await update.message.reply_text("\n".join(lines))


async def cmd_stop(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """处理 /stop 命令 - 终止当前任务"""
    uid = str(update.effective_user.id)
    if not check_user(update.effective_user.id):
        return

    session = session_manager.get_active(user_id=uid)
    if not session:
        await update.message.reply_text("❌ 没有活跃会话")
        return

    task = task_manager.get_session_task(session.id)
    if not task or not task.is_running:
        await update.message.reply_text("❌ 没有正在运行的任务")
        return

    success = await task_manager.stop(task.id)
    if success:
        session.status = "idle"
        session_manager._save(session)
        await update.message.reply_text("✅ 任务已终止\n⏱ 执行时间: {:.1f}s\n📝 输出行数: {}".format(
            task.duration or 0, len(task.output_lines)
        ))
    else:
        await update.message.reply_text("❌ 终止任务失败")


async def cmd_logs(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """处理 /logs 命令 - 查看任务输出"""
    uid = str(update.effective_user.id)
    if not check_user(update.effective_user.id):
        return

    session = session_manager.get_active(user_id=uid)
    if not session:
        await update.message.reply_text("❌ 没有活跃会话")
        return

    task = task_manager.get_session_task(session.id)
    if not task:
        await update.message.reply_text("❌ 没有任务记录")
        return

    # 获取参数：显示行数
    n = 20
    if context.args:
        try:
            n = int(context.args[0])
        except ValueError:
            pass

    logs = task.get_recent_output(n)
    header = "📋 任务日志 (最近 {} 行)\n任务ID: {}\n状态: {}\n".format(
        n, task.id, task.status.value
    )
    if task.duration is not None:
        header += "执行时间: {:.1f}s\n".format(task.duration)
    header += "---"

    text = header + "\n" + logs
    chunks = split_message(text)
    for chunk in chunks:
        await update.message.reply_text(chunk)


async def cmd_sync(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """处理 /sync 命令 - 同步 Claude Code 项目"""
    uid = str(update.effective_user.id)
    if not check_user(update.effective_user.id):
        return

    new_count, existing_count = session_manager.sync_claude_projects(user_id=uid)
    total = new_count + existing_count
    await update.message.reply_text(
        "🔄 项目同步完成\n新增: {} 个\n已存在: {} 个\n总计: {} 个项目\n使用 /projects 查看列表".format(
            new_count, existing_count, total
        )
    )


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """处理普通文本消息"""
    uid = str(update.effective_user.id)
    if not check_user(update.effective_user.id):
        return

    user_text = update.message.text
    session = session_manager.get_active(user_id=uid)
    if not session:
        await update.message.reply_text(
            "⚠️ 暂未选择工作项目，请使用 /project <目录> 选择或创建项目"
        )
        return

    # 检查是否有正在运行的任务
    current_task = task_manager.get_session_task(session.id)
    if current_task and current_task.is_running:
        await update.message.reply_text(
            "⏳ 有任务正在执行中...\n"
            "任务ID: {}\n"
            "执行时间: {:.1f}s\n"
            "使用 /stop 终止，或 /logs 查看输出".format(
                current_task.id, current_task.duration or 0
            )
        )
        return

    session.status = "running"
    session.add_message("user", user_text)

    # 发送"执行中"提示
    status_msg = await update.message.reply_text("⏳ 正在思考...")

    # 创建 StreamBuffer 和节流回调
    stream_buffer = StreamBuffer()

    async def update_status_text():
        """更新状态消息（内部函数）"""
        progress = stream_buffer.get_progress_text()
        try:
            await status_msg.edit_text(progress)
        except Exception:
            pass  # 静默忽略编辑错误（限流、消息已删除等）

    rate_limiter = RateLimitedCallback(update_status_text, min_interval=0.8)

    async def event_callback(event: StreamEvent, buffer: StreamBuffer):
        """统一事件回调 - 更新进度显示"""
        buffer.update(event)
        await rate_limiter(buffer)

    # 调用 Claude Code，传入统一事件回调
    task, result = await claude_client.execute_with_task(
        user_text,
        session_id=session.id,
        continue_session=session.has_history,
        working_dir=session.working_dir,
        execution_mode=session.execution_mode,
        event_callback=event_callback
    )

    # 确保最后状态已刷新
    await rate_limiter.flush()

    session.add_message("assistant", result)
    session.status = "idle"
    session_manager._save(session)  # 持久化

    # 发送结果（自动分片）
    chunks = split_message(result)
    for chunk in chunks:
        await update.message.reply_text(chunk)


def main():
    """启动 Bot"""
    # 单实例保护
    instance = SingleInstance("telegram")
    if not instance.acquire():
        print("错误: Telegram Bot 已在运行中，请勿重复启动")
        return

    if not settings.telegram_bot_token:
        print("错误: 请设置 TELEGRAM_BOT_TOKEN 环境变量")
        instance.release()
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
    app.add_handler(CommandHandler("projects", cmd_projects))
    app.add_handler(CommandHandler("mode", cmd_mode))
    app.add_handler(CommandHandler("clear", cmd_clear))
    app.add_handler(CommandHandler("status", cmd_status))
    app.add_handler(CommandHandler("stop", cmd_stop))
    app.add_handler(CommandHandler("logs", cmd_logs))
    app.add_handler(CommandHandler("sync", cmd_sync))

    # 注册消息处理器
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))

    print("Bot 启动中...")
    try:
        app.run_polling()
    finally:
        instance.release()


if __name__ == "__main__":
    main()
