import asyncio
import uuid


class Session:
    """单个 Claude Code 会话"""

    def __init__(self, working_dir=None):
        self.id = str(uuid.uuid4())[:8]
        self.working_dir = working_dir
        self.session_id = None  # Claude CLI session-id
        self.status = "idle"  # idle / running / completed / error
        self.history = []  # [(role, content), ...]

    def add_message(self, role, content):
        self.history.append((role, content))


class SessionManager:
    """会话管理器"""

    def __init__(self, default_project_dir):
        self.sessions = {}
        self.active_id = None
        self.default_project_dir = default_project_dir

    def create(self, working_dir=None):
        session = Session(working_dir=working_dir or self.default_project_dir)
        self.sessions[session.id] = session
        self.active_id = session.id
        return session

    def get_active(self):
        if self.active_id and self.active_id in self.sessions:
            return self.sessions[self.active_id]
        return None

    def clear(self):
        session = self.get_active()
        if session:
            session.history = []
            session.session_id = None
            session.status = "idle"
            return True
        return False

    def list_all(self):
        return list(self.sessions.values())
