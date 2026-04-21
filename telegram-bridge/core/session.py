import asyncio
import json
import os
import uuid
import logging
from typing import List, Tuple

logger = logging.getLogger(__name__)

DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "sessions")
MAPPING_FILE = os.path.join(DATA_DIR, "project_mapping.json")
CLAUDE_PROJECTS_DIR = os.path.expanduser("~/.claude/projects")


def _get_active_file(platform: str) -> str:
    """获取 platform 专属的活跃状态文件路径"""
    return os.path.join(DATA_DIR, f"{platform}_active.json")


class Session:
    """单个 Claude Code 会话"""

    def __init__(self, working_dir=None, id=None):
        self.id = id or str(uuid.uuid4())[:8]
        self.working_dir = working_dir
        self.status = "idle"  # idle / running / completed / error
        self.history = []  # [(role, content), ...]
        self.execution_mode = "safe"  # auto (bypassPermissions) / safe (acceptEdits)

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
            "execution_mode": self.execution_mode,
        }

    @classmethod
    def from_dict(cls, data):
        session = cls(
            working_dir=data.get("working_dir"),
            id=data.get("id"),
        )
        session.status = data.get("status", "idle")
        session.history = [tuple(m) for m in data.get("history", [])]
        session.execution_mode = data.get("execution_mode", "safe")
        return session


class SessionManager:
    """会话管理器 - 按项目路径隔离会话"""

    def __init__(self, default_project_dir, platform: str = "default"):
        self.sessions = {}  # session_id -> Session
        self.project_sessions = {}  # working_dir -> session_id
        self.active_working_dir = None
        self.default_project_dir = default_project_dir
        self.platform = platform  # 区分不同平台（telegram/dingtalk）
        os.makedirs(DATA_DIR, exist_ok=True)
        self._load()

    def create(self, working_dir=None):
        """创建新会话并关联到项目"""
        working_dir = os.path.abspath(working_dir or self.default_project_dir)
        session = Session(working_dir=working_dir)
        self.sessions[session.id] = session
        self.project_sessions[working_dir] = session.id
        self.active_working_dir = working_dir
        logger.info(f"创建新会话: id={session.id}, working_dir={working_dir}")
        self._save(session)
        self._save_mapping()
        self._save_active()
        return session

    def get_active(self):
        """获取当前活跃项目的会话，无有效会话时返回 None"""
        if self.active_working_dir and self.active_working_dir in self.project_sessions:
            session_id = self.project_sessions[self.active_working_dir]
            session = self.sessions.get(session_id)
            if session:
                return session
            # session 对象丢失，清理映射
            logger.warning(f"active_working_dir={self.active_working_dir} 对应的 session {session_id} 不存在，清除映射")
            del self.project_sessions[self.active_working_dir]
            self.active_working_dir = None
            self._save_mapping()
            self._save_active()
        # 不自动 fallback，返回 None 让调用方处理
        return None

    def get_or_create(self, working_dir):
        """获取项目的会话，不存在则创建"""
        working_dir = os.path.abspath(working_dir)
        logger.info(f"[SESSION] get_or_create: input_dir={working_dir}")
        if working_dir in self.project_sessions:
            session_id = self.project_sessions[working_dir]
            logger.info(f"[SESSION] 找到已存在会话: session_id={session_id}")
            if session_id in self.sessions:
                self.active_working_dir = working_dir
                self._save_active()  # 仅更新 platform 专属状态
                session = self.sessions[session_id]
                logger.info(f"[SESSION] 返回已存在会话: session_id={session.id}, working_dir={session.working_dir}")
                return session
        # 项目没有会话，创建新的
        logger.info(f"[SESSION] 项目无会话，创建新会话")
        return self.create(working_dir)

    def switch_project(self, working_dir):
        """切换项目，返回该项目的会话"""
        if not os.path.isdir(working_dir):
            return None, f"目录不存在: {working_dir}"
        working_dir = os.path.abspath(working_dir)
        session = self.get_or_create(working_dir)
        self.active_working_dir = working_dir
        self._save_active()  # 仅更新 platform 专属状态
        logger.info(f"切换项目: working_dir={working_dir}, session_id={session.id}")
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

    def list_projects(self):
        """列出所有已访问项目，返回 [(path, session_id, history_count), ...]"""
        result = []
        for path, session_id in self.project_sessions.items():
            session = self.sessions.get(session_id)
            history_count = len(session.history) if session else 0
            result.append({
                "path": path,
                "session_id": session_id,
                "history_count": history_count,
                "is_active": path == self.active_working_dir
            })
        return result

    def get_project_by_index(self, index: int):
        """根据编号获取项目路径（从 1 开始）"""
        projects = list(self.project_sessions.keys())
        if 1 <= index <= len(projects):
            return projects[index - 1]
        return None

    @staticmethod
    def decode_claude_project_path(dir_name: str) -> str:
        """将 Claude Code 项目目录名解码为真实路径

        目录名格式: -root-xxx-yyy -> 尝试多种路径组合
        例如: -root-dev-by-im -> /root/dev-by-im (优先) 或 /root/dev/by/im
        """
        if not dir_name.startswith("-root"):
            return ""
        rest = dir_name[5:]  # 去掉 -root
        if rest.startswith("-"):
            rest = rest[1:]  # 去掉 -root- 后的 -

        # 策略：优先尝试保留原始连字符（更常见的情况），
        # 然后尝试逐级将 - 替换为 /
        candidates = ["/root/" + rest]
        parts = rest.split("-")
        # 生成所有可能的路径组合（从少替换到多替换）
        # 例如 dev-by-im -> /root/dev-by-im, /root/dev/by-im, /root/dev-by/im, /root/dev/by/im
        for i in range(1, len(parts)):
            path = "/root/" + "/".join(parts[:i]) + "/" + "-".join(parts[i:])
            candidates.append(path)
        # 全替换
        candidates.append("/root/" + "/".join(parts))

        # 去重并检查哪个路径存在
        seen = set()
        for cand in candidates:
            if cand in seen:
                continue
            seen.add(cand)
            if os.path.isdir(cand):
                return cand

        # 都不存在，返回原始路径（保留连字符）
        return "/root/" + rest

    def sync_claude_projects(self) -> Tuple[int, int]:
        """扫描 ~/.claude/projects/ 并导入到项目列表

        Returns:
            (新增数量, 已存在数量)
        """
        if not os.path.isdir(CLAUDE_PROJECTS_DIR):
            logger.warning(f"Claude 项目目录不存在: {CLAUDE_PROJECTS_DIR}")
            return 0, 0

        new_count = 0
        existing_count = 0

        for dir_name in os.listdir(CLAUDE_PROJECTS_DIR):
            dir_path = os.path.join(CLAUDE_PROJECTS_DIR, dir_name)
            if not os.path.isdir(dir_path):
                continue
            if not dir_name.startswith("-root"):
                continue

            real_path = self.decode_claude_project_path(dir_name)
            if not real_path or not os.path.isdir(real_path):
                continue

            if real_path in self.project_sessions:
                existing_count += 1
                continue

            # 创建空 session 记录，仅建立映射
            session = Session(working_dir=real_path)
            self.sessions[session.id] = session
            self.project_sessions[real_path] = session.id
            self._save(session)
            new_count += 1
            logger.info(f"[SYNC] 导入项目: {real_path} (session={session.id})")

        if new_count > 0:
            self._save_mapping()

        logger.info(f"[SYNC] 同步完成: 新增 {new_count}, 已存在 {existing_count}")
        return new_count, existing_count

    def _session_file(self, session_id):
        return os.path.join(DATA_DIR, "{}.json".format(session_id))

    def _save(self, session):
        with open(self._session_file(session.id), "w", encoding="utf-8") as f:
            json.dump(session.to_dict(), f, ensure_ascii=False, indent=2)

    def _save_mapping(self):
        """保存项目-会话映射（所有进程共享）"""
        with open(MAPPING_FILE, "w", encoding="utf-8") as f:
            json.dump({
                "project_sessions": self.project_sessions
            }, f, ensure_ascii=False, indent=2)

    def _save_active(self):
        """保存 platform 专属的活跃项目状态"""
        active_file = _get_active_file(self.platform)
        with open(active_file, "w", encoding="utf-8") as f:
            json.dump({
                "active_working_dir": self.active_working_dir
            }, f, ensure_ascii=False, indent=2)

    def _load(self):
        """启动时从磁盘恢复会话"""
        # 先加载所有会话文件到 sessions dict
        if os.path.isdir(DATA_DIR):
            for filename in os.listdir(DATA_DIR):
                # 跳过非 session 文件
                if not filename.endswith(".json"):
                    continue
                if filename in ("project_mapping.json", f"{self.platform}_active.json"):
                    continue
                if filename.endswith("_active.json"):  # 其他平台的 active 文件
                    continue
                try:
                    with open(os.path.join(DATA_DIR, filename), "r", encoding="utf-8") as f:
                        data = json.load(f)
                    session = Session.from_dict(data)
                    self.sessions[session.id] = session
                    logger.debug(f"加载 session: id={session.id}, working_dir={session.working_dir}")
                except Exception as e:
                    logger.warning(f"加载 session 文件失败: {filename}, {e}")

        # 加载共享的项目-会话映射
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
                    else:
                        logger.warning(f"映射中的 session {session_id} 不存在，跳过")
                self.project_sessions = valid_mapping
                logger.info(f"加载映射: project_sessions={self.project_sessions}")
            except Exception as e:
                logger.warning(f"加载映射文件失败: {e}")

        # 加载 platform 专属的活跃项目
        active_file = _get_active_file(self.platform)
        if os.path.exists(active_file):
            try:
                with open(active_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                self.active_working_dir = data.get("active_working_dir")
                logger.info(f"加载 {self.platform} 活跃项目: {self.active_working_dir}")
            except Exception as e:
                logger.warning(f"加载活跃项目文件失败: {e}")

        # 为没有映射的 session 补充映射
        for session_id, session in sorted(self.sessions.items(), key=lambda x: x[0]):
            if session.working_dir and session.working_dir not in self.project_sessions:
                self.project_sessions[session.working_dir] = session_id
                logger.info(f"补充映射: {session.working_dir} -> {session_id}")

        # 保存映射（不含 active_working_dir）
        self._save_mapping()
        logger.info(f"SessionManager 初始化完成: platform={self.platform}, active_working_dir={self.active_working_dir}")
