import asyncio
import json
import os
import uuid


DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "sessions")


class Session:
    """单个 Claude Code 会话"""

    def __init__(self, working_dir=None, id=None):
        self.id = id or str(uuid.uuid4())[:8]
        self.working_dir = working_dir
        self.status = "idle"  # idle / running / completed / error
        self.history = []  # [(role, content), ...]

    @property
    def has_history(self):
        """是否有历史对话，用于 --continue"""
        return len(self.history) > 0

    def add_message(self, role, content):
        self.history.append((role, content))

    def to_dict(self):
        return {
            "id": self.id,
            "working_dir": self.working_dir,
            "status": self.status,
            "history": self.history,
        }

    @classmethod
    def from_dict(cls, data):
        session = cls(
            working_dir=data.get("working_dir"),
            id=data.get("id"),
        )
        session.status = data.get("status", "idle")
        session.history = [tuple(m) for m in data.get("history", [])]
        return session


class SessionManager:
    """会话管理器"""

    def __init__(self, default_project_dir):
        self.sessions = {}
        self.active_id = None
        self.default_project_dir = default_project_dir
        os.makedirs(DATA_DIR, exist_ok=True)
        self._load()

    def create(self, working_dir=None):
        session = Session(working_dir=working_dir or self.default_project_dir)
        self.sessions[session.id] = session
        self.active_id = session.id
        self._save(session)
        return session

    def get_active(self):
        if self.active_id and self.active_id in self.sessions:
            return self.sessions[self.active_id]
        return None

    def clear(self):
        session = self.get_active()
        if session:
            session.history = []
            session.status = "idle"
            self._save(session)
            return True
        return False

    def list_all(self):
        return list(self.sessions.values())

    def _session_file(self, session_id):
        return os.path.join(DATA_DIR, "{}.json".format(session_id))

    def _save(self, session):
        with open(self._session_file(session.id), "w", encoding="utf-8") as f:
            json.dump(session.to_dict(), f, ensure_ascii=False, indent=2)

    def _load(self):
        """启动时从磁盘恢复会话"""
        if not os.path.isdir(DATA_DIR):
            return
        for filename in os.listdir(DATA_DIR):
            if not filename.endswith(".json"):
                continue
            try:
                with open(os.path.join(DATA_DIR, filename), "r", encoding="utf-8") as f:
                    data = json.load(f)
                session = Session.from_dict(data)
                self.sessions[session.id] = session
                # 恢复最后一个会话为活跃会话
                if self.active_id is None:
                    self.active_id = session.id
            except Exception:
                pass
