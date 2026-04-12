import os


class Settings:
    def __init__(self):
        self.telegram_bot_token = os.getenv("TELEGRAM_BOT_TOKEN", "")
        self.telegram_user_id = int(os.getenv("TELEGRAM_USER_ID", "0"))
        self.https_proxy = os.getenv("HTTPS_PROXY", "")
        self.claude_path = os.getenv("CLAUDE_PATH", "claude")
        self.default_project_dir = os.getenv("DEFAULT_PROJECT_DIR", "/root/projects")
        self.max_message_length = int(os.getenv("MAX_MESSAGE_LENGTH", "4000"))
        self.default_mode = os.getenv("DEFAULT_MODE", "auto")


settings = Settings()
