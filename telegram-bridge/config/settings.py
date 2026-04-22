import os
from pathlib import Path
from dotenv import load_dotenv

# 加载 .env 文件
_env_file = Path(__file__).parent.parent / ".env"
load_dotenv(_env_file)


class Settings:
    def __init__(self):
        # Telegram
        self.telegram_bot_token = os.getenv("TELEGRAM_BOT_TOKEN", "")
        user_id_str = os.getenv("TELEGRAM_USER_ID", "0")
        self.telegram_user_id = int(user_id_str) if user_id_str else 0

        # DingTalk
        self.dingtalk_client_id = os.getenv("DINGTALK_CLIENT_ID", "")
        self.dingtalk_client_secret = os.getenv("DINGTALK_CLIENT_SECRET", "")
        # 用户白名单（逗号分隔的 sender_id）
        dingtalk_allowed_str = os.getenv("DINGTALK_ALLOWED_USERS", "")
        self.dingtalk_allowed_users = set(
            uid.strip() for uid in dingtalk_allowed_str.split(",") if uid.strip()
        )

        # Proxy
        self.https_proxy = os.getenv("HTTPS_PROXY", "")

        # Claude Code
        self.claude_path = os.getenv("CLAUDE_PATH", "claude")
        self.default_project_dir = os.getenv("DEFAULT_PROJECT_DIR", "/root/projects")

        # Message
        self.max_message_length = int(os.getenv("MAX_MESSAGE_LENGTH", "4000"))

        # Execution
        self.default_mode = os.getenv("DEFAULT_MODE", "auto")


settings = Settings()
