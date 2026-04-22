import asyncio
import json
import os
import uuid
import logging
from typing import List, Tuple, Optional, Set

logger = logging.getLogger(__name__)

DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "sessions")
MAPPING_FILE = os.path.join(DATA_DIR, "project_mapping.json")
CLAUDE_PROJECTS_DIR = os.path.expanduser("~/.claude/projects")

    # 默认用户 ID（用于向后兼容，当未提供 user_id 时使用）
DEFAULT_USER_ID = "default"
# 用户-项目组合键的分隔符（不使用 : 因为钉钉 user_id 包含冒号）
_KEY_SEPARATOR = "||"


def _get_active_file(platform: str) -> str:
    """获取 platform 专属的活跃状态文件路径"""
    return os.path.join(DATA_DIR, f"{platform}_active.json")


class Session:
    """单个 Claude Code 会话"""

    def __init__(self, working_dir=None, id=None, user_id=None):
        self.id = id or str(uuid.uuid4())[:8]
        self.working_dir = working_dir
        self.user_id = user_id or DEFAULT_USER_ID  # 所属用户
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
            "user_id": self.user_id,
            "status": self.status,
            "history": self.history,
            "execution_mode": self.execution_mode,
        }

    @classmethod
    def from_dict(cls, data):
        session = cls(
            working_dir=data.get("working_dir"),
            id=data.get("id"),
            user_id=data.get("user_id", DEFAULT_USER_ID),
        )
        session.status = data.get("status", "idle")
        session.history = [tuple(m) for m in data.get("history", [])]
        session.execution_mode = data.get("execution_mode", "safe")
        return session


class SessionManager:
    """会话管理器 - 按用户和项目路径隔离会话"""

    def __init__(self, default_project_dir, platform: str = "default"):
        self.sessions = {}  # session_id -> Session
        # (user_id, working_dir) -> session_id（用户级项目会话映射）
        self.project_sessions = {}
        # user_id -> active_working_dir（用户级活跃项目）
        self.user_active_dirs = {}
        self.default_project_dir = default_project_dir
        self.platform = platform  # 区分不同平台（telegram/dingtalk）
        os.makedirs(DATA_DIR, exist_ok=True)
        self._load()

    def _make_key(self, user_id: str, working_dir: str) -> str:
        """生成用户-项目组合键"""
        return f"{user_id}{_KEY_SEPARATOR}{working_dir}"

    def _parse_key(self, key: str) -> Tuple[str, str]:
        """解析用户-项目组合键"""
        if _KEY_SEPARATOR in key:
            parts = key.split(_KEY_SEPARATOR, 1)
            return parts[0], parts[1]
        # 旧格式：只有 working_dir（无分隔符）
        return DEFAULT_USER_ID, key

    def create(self, working_dir=None, user_id=None):
        """创建新会话并关联到用户和项目"""
        user_id = user_id or DEFAULT_USER_ID
        working_dir = os.path.abspath(working_dir or self.default_project_dir)
        session = Session(working_dir=working_dir, user_id=user_id)
        self.sessions[session.id] = session
        key = self._make_key(user_id, working_dir)
        self.project_sessions[key] = session.id
        self.user_active_dirs[user_id] = working_dir
        logger.info(f"创建新会话: id={session.id}, user={user_id}, working_dir={working_dir}")
        self._save(session)
        self._save_mapping()
        self._save_active()
        return session

    def get_active(self, user_id=None):
        """获取指定用户的活跃项目会话，无有效会话时返回 None"""
        user_id = user_id or DEFAULT_USER_ID
        active_dir = self.user_active_dirs.get(user_id)
        if active_dir:
            key = self._make_key(user_id, active_dir)
            if key in self.project_sessions:
                session_id = self.project_sessions[key]
                session = self.sessions.get(session_id)
                if session:
                    return session
                # session 对象丢失，清理映射
                logger.warning(f"key={key} 对应的 session {session_id} 不存在，清除映射")
                del self.project_sessions[key]
                self._save_mapping()
        return None

    def get_or_create(self, working_dir, user_id=None):
        """获取用户在指定项目的会话，不存在则创建"""
        user_id = user_id or DEFAULT_USER_ID
        working_dir = os.path.abspath(working_dir)
        logger.info(f"[SESSION] get_or_create: user={user_id}, dir={working_dir}")
        key = self._make_key(user_id, working_dir)
        if key in self.project_sessions:
            session_id = self.project_sessions[key]
            logger.info(f"[SESSION] 找到已存在会话: session_id={session_id}")
            if session_id in self.sessions:
                self.user_active_dirs[user_id] = working_dir
                self._save_active()
                session = self.sessions[session_id]
                logger.info(f"[SESSION] 返回已存在会话: session_id={session.id}")
                return session
        # 项目没有会话，创建新的
        logger.info(f"[SESSION] 项目无会话，创建新会话")
        return self.create(working_dir, user_id)

    def switch_project(self, working_dir, user_id=None):
        """切换用户的活跃项目，返回该项目的会话"""
        user_id = user_id or DEFAULT_USER_ID
        if not os.path.isdir(working_dir):
            return None, f"目录不存在: {working_dir}"
        working_dir = os.path.abspath(working_dir)
        session = self.get_or_create(working_dir, user_id)
        self.user_active_dirs[user_id] = working_dir
        self._save_active()
        logger.info(f"切换项目: user={user_id}, working_dir={working_dir}, session_id={session.id}")
        return session, None

    def clear(self, user_id=None):
        """清空用户的活跃会话历史"""
        session = self.get_active(user_id)
        if session:
            session.history = []
            session.status = "idle"
            self._save(session)
            return True
        return False

    def list_all(self):
        return list(self.sessions.values())

    def _migrate_default_projects(self, user_id: str):
        """将 default 用户的项目映射迁移到新用户（向后兼容）"""
        migrated = False
        for key, session_id in list(self.project_sessions.items()):
            key_user, working_dir = self._parse_key(key)
            if key_user != DEFAULT_USER_ID:
                continue
            new_key = self._make_key(user_id, working_dir)
            if new_key not in self.project_sessions:
                self.project_sessions[new_key] = session_id
                migrated = True
                logger.info(f"[MIGRATE] 迁移项目: {working_dir} -> user={user_id}")
        if migrated:
            # 迁移活跃项目
            if DEFAULT_USER_ID in self.user_active_dirs and user_id not in self.user_active_dirs:
                self.user_active_dirs[user_id] = self.user_active_dirs[DEFAULT_USER_ID]
            self._save_mapping()
            self._save_active()
            logger.info(f"[MIGRATE] 迁移完成: user={user_id}")

    def list_projects(self, user_id=None):
        """列出用户已访问的所有项目"""
        user_id = user_id or DEFAULT_USER_ID
        # 新用户首次访问时，迁移 default 用户的项目
        has_projects = any(
            self._parse_key(k)[0] == user_id
            for k in self.project_sessions
        )
        if not has_projects and user_id != DEFAULT_USER_ID:
            self._migrate_default_projects(user_id)
        result = []
        active_dir = self.user_active_dirs.get(user_id)
        for key, session_id in self.project_sessions.items():
            key_user, working_dir = self._parse_key(key)
            if key_user != user_id:
                continue
            session = self.sessions.get(session_id)
            history_count = len(session.history) if session else 0
            result.append({
                "path": working_dir,
                "session_id": session_id,
                "history_count": history_count,
                "is_active": working_dir == active_dir
            })
        return result

    def get_project_by_index(self, index: int, user_id=None):
        """根据编号获取用户的项目路径（从 1 开始）"""
        user_id = user_id or DEFAULT_USER_ID
        projects = []
        for key in self.project_sessions.keys():
            key_user, working_dir = self._parse_key(key)
            if key_user == user_id:
                projects.append(working_dir)
        if 1 <= index <= len(projects):
            return projects[index - 1]
        return None

    @staticmethod
    def decode_claude_project_path(dir_name: str) -> str:
        """将 Claude Code 项目目录名解码为真实路径

        目录名格式: -root-xxx-yyy -> 尝试多种路径组合
        例如: -root-pocket-claude -> /root/pocket-claude (优先) 或 /root/pocket/claude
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

    def sync_claude_projects(self, user_id=None) -> Tuple[int, int]:
        """扫描 ~/.claude/projects/ 并导入到用户的项目列表

        Returns:
            (新增数量, 已存在数量)
        """
        user_id = user_id or DEFAULT_USER_ID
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

            key = self._make_key(user_id, real_path)
            if key in self.project_sessions:
                existing_count += 1
                continue

            # 创建空 session 记录，仅建立映射
            session = Session(working_dir=real_path, user_id=user_id)
            self.sessions[session.id] = session
            self.project_sessions[key] = session.id
            self._save(session)
            new_count += 1
            logger.info(f"[SYNC] 导入项目: user={user_id}, path={real_path} (session={session.id})")

        if new_count > 0:
            self._save_mapping()

        logger.info(f"[SYNC] 同步完成: 新增 {new_count}, 已存在 {existing_count}")
        return new_count, existing_count

    def _session_file(self, session_id):
        return os.path.join(DATA_DIR, f"{session_id}.json")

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
        """保存 platform 专属的活跃项目状态（用户级）"""
        active_file = _get_active_file(self.platform)
        with open(active_file, "w", encoding="utf-8") as f:
            json.dump({
                "user_active_dirs": self.user_active_dirs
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
                    logger.debug(f"加载 session: id={session.id}, user={session.user_id}, dir={session.working_dir}")
                except Exception as e:
                    logger.warning(f"加载 session 文件失败: {filename}, {e}")

        # 加载项目-会话映射
        if os.path.exists(MAPPING_FILE):
            try:
                with open(MAPPING_FILE, "r", encoding="utf-8") as f:
                    mapping = json.load(f)
                saved_mapping = mapping.get("project_sessions", {})
                # 验证映射中的 session 是否存在
                valid_mapping = {}
                for key, session_id in saved_mapping.items():
                    if session_id in self.sessions:
                        valid_mapping[key] = session_id
                    else:
                        logger.warning(f"映射中的 session {session_id} 不存在，跳过")
                self.project_sessions = valid_mapping
                logger.info(f"加载映射: {len(self.project_sessions)} 条记录")
            except Exception as e:
                logger.warning(f"加载映射文件失败: {e}")

        # 加载 platform 专属的活跃项目（用户级）
        active_file = _get_active_file(self.platform)
        if os.path.exists(active_file):
            try:
                with open(active_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                # 新格式：user_active_dirs
                if "user_active_dirs" in data:
                    self.user_active_dirs = data.get("user_active_dirs", {})
                # 旧格式：active_working_dir（向后兼容）
                elif "active_working_dir" in data:
                    old_active = data.get("active_working_dir")
                    if old_active:
                        self.user_active_dirs[DEFAULT_USER_ID] = old_active
                logger.info(f"加载 {self.platform} 活跃项目: {len(self.user_active_dirs)} 用户")
            except Exception as e:
                logger.warning(f"加载活跃项目文件失败: {e}")

        # 为没有映射的 session 补充映射
        for session_id, session in sorted(self.sessions.items(), key=lambda x: x[0]):
            if session.working_dir:
                key = self._make_key(session.user_id, session.working_dir)
                if key not in self.project_sessions:
                    self.project_sessions[key] = session_id
                    logger.info(f"补充映射: {key} -> {session_id}")

        # 保存映射
        self._save_mapping()
        logger.info(f"SessionManager 初始化完成: platform={self.platform}, users={len(self.user_active_dirs)}")
