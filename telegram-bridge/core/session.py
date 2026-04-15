import asyncio
import json
import os
import uuid


DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "sessions")
MAPPING_FILE = os.path.join(DATA_DIR, "project_mapping.json")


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
    """会话管理器 - 按项目路径隔离会话"""

    def __init__(self, default_project_dir):
        self.sessions = {}  # session_id -> Session
        self.project_sessions = {}  # working_dir -> session_id
        self.active_working_dir = None
        self.default_project_dir = default_project_dir
        os.makedirs(DATA_DIR, exist_ok=True)
        self._load()

    def create(self, working_dir=None):
        """创建新会话并关联到项目"""
        working_dir = working_dir or self.default_project_dir
        session = Session(working_dir=working_dir)
        self.sessions[session.id] = session
        self.project_sessions[working_dir] = session.id
        self.active_working_dir = working_dir
        self._save(session)
        self._save_mapping()
        return session

    def get_active(self):
        """获取当前活跃项目的会话"""
        if self.active_working_dir and self.active_working_dir in self.project_sessions:
            session_id = self.project_sessions[self.active_working_dir]
            return self.sessions.get(session_id)
        # 活跃项目无效时，尝试第一个有效项目
        for working_dir, session_id in self.project_sessions.items():
            session = self.sessions.get(session_id)
            if session:
                self.active_working_dir = working_dir
                return session
        return None

    def get_or_create(self, working_dir):
        """获取项目的会话，不存在则创建"""
        working_dir = os.path.abspath(working_dir)
        if working_dir in self.project_sessions:
            session_id = self.project_sessions[working_dir]
            if session_id in self.sessions:
                self.active_working_dir = working_dir
                return self.sessions[session_id]
        # 项目没有会话，创建新的
        return self.create(working_dir)

    def switch_project(self, working_dir):
        """切换项目，返回该项目的会话"""
        if not os.path.isdir(working_dir):
            return None, f"目录不存在: {working_dir}"
        working_dir = os.path.abspath(working_dir)
        session = self.get_or_create(working_dir)
        self.active_working_dir = working_dir
        return session, None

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

    def _save_mapping(self):
        """保存项目-会话映射"""
        with open(MAPPING_FILE, "w", encoding="utf-8") as f:
            json.dump({
                "project_sessions": self.project_sessions,
                "active_working_dir": self.active_working_dir
            }, f, ensure_ascii=False, indent=2)

    def _load(self):
        """启动时从磁盘恢复会话"""
        # 先加载所有会话文件到 sessions dict
        if os.path.isdir(DATA_DIR):
            for filename in os.listdir(DATA_DIR):
                if not filename.endswith(".json") or filename == "project_mapping.json":
                    continue
                try:
                    with open(os.path.join(DATA_DIR, filename), "r", encoding="utf-8") as f:
                        data = json.load(f)
                    session = Session.from_dict(data)
                    self.sessions[session.id] = session
                except Exception:
                    pass

        # 加载映射文件，优先使用保存的映射关系
        if os.path.exists(MAPPING_FILE):
            try:
                with open(MAPPING_FILE, "r", encoding="utf-8") as f:
                    mapping = json.load(f)
                saved_mapping = mapping.get("project_sessions", {})
                # 验证映射中的 session 是否存在
                valid_mapping = {}
                for working_dir, session_id in saved_mapping.items():
                    if session_id in self.sessions:
                        valid_mapping[working_dir] = session_id
                self.project_sessions = valid_mapping
                self.active_working_dir = mapping.get("active_working_dir")
            except Exception:
                pass

        # 为没有映射的 session 补充映射（按文件名排序，选最新的）
        for session_id, session in sorted(self.sessions.items(), key=lambda x: x[0]):
            if session.working_dir and session.working_dir not in self.project_sessions:
                self.project_sessions[session.working_dir] = session_id

        # 如果没有活跃项目，设置默认
        if not self.active_working_dir or self.active_working_dir not in self.project_sessions:
            if self.project_sessions:
                self.active_working_dir = list(self.project_sessions.keys())[0]
            else:
                self.active_working_dir = self.default_project_dir

        # 保存修正后的映射
        self._save_mapping()
