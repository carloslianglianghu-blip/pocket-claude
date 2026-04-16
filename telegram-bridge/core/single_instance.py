"""单实例保护 - 防止同一平台多进程运行"""
import os
import fcntl
import logging

logger = logging.getLogger(__name__)


class SingleInstance:
    """确保同一 platform 只有一个实例运行"""

    def __init__(self, platform: str):
        self.platform = platform
        self.lock_file = f"/tmp/claude_bridge_{platform}.lock"
        self.lock_fd = None

    def acquire(self) -> bool:
        """尝试获取锁，成功返回 True"""
        try:
            self.lock_fd = open(self.lock_file, 'w')
            fcntl.flock(self.lock_fd.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.lock_fd.write(f"{os.getpid()}\n")
            self.lock_fd.flush()
            logger.info(f"{self.platform} 单实例锁已获取")
            return True
        except (IOError, OSError):
            if self.lock_fd:
                self.lock_fd.close()
                self.lock_fd = None
            logger.warning(f"{self.platform} 已有其他实例运行")
            return False

    def release(self):
        """释放锁"""
        if self.lock_fd:
            fcntl.flock(self.lock_fd.fileno(), fcntl.LOCK_UN)
            self.lock_fd.close()
            try:
                os.unlink(self.lock_file)
            except OSError:
                pass
            self.lock_fd = None
            logger.info(f"{self.platform} 单实例锁已释放")