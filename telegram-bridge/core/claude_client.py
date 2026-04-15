import asyncio
import os


class ClaudeClient:
    """封装 Claude Code CLI 调用"""

    def __init__(self, claude_path="claude", working_dir=None):
        self.claude_path = claude_path
        self.default_working_dir = working_dir or os.getcwd()

    def _build_command(self, prompt, continue_session=False):
        cmd = [self.claude_path, "--print", "--permission-mode", "acceptEdits"]
        if continue_session:
            cmd.append("--continue")
        cmd.append(prompt)
        return cmd

    async def execute(self, prompt, continue_session=False, working_dir=None, timeout=300):
        """执行 Claude Code 命令，返回输出文本"""
        cwd = working_dir or self.default_working_dir
        cmd = self._build_command(prompt, continue_session)
        env = os.environ.copy()
        # 确保 PATH 包含常用路径
        env["PATH"] = "/usr/bin:/usr/local/bin:" + env.get("PATH", "")

        try:
            process = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=cwd,
                env=env,
            )
            try:
                stdout, stderr = await asyncio.wait_for(
                    process.communicate(), timeout=timeout
                )
            except asyncio.TimeoutError:
                process.kill()
                await process.communicate()
                return "[超时] 任务执行超过 {} 秒，已终止".format(timeout)

            output = stdout.decode("utf-8", errors="replace").strip()
            error = stderr.decode("utf-8", errors="replace").strip()

            if process.returncode != 0 and not output:
                return "[错误] {}".format(error or "未知错误")

            return output or "(无输出)"

        except FileNotFoundError:
            return "[错误] 找不到 claude 命令，请确认已安装 Claude Code CLI"
        except Exception as e:
            return "[错误] {}".format(str(e))

    async def execute_stream(self, prompt, continue_session=False, working_dir=None, timeout=300):
        """执行并实时产出输出（后续用于进度追踪）"""
        cwd = working_dir or self.default_working_dir
        cmd = self._build_command(prompt, continue_session)
        env = os.environ.copy()

        try:
            process = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                cwd=cwd,
                env=env,
            )

            buffer = []
            while True:
                try:
                    line = await asyncio.wait_for(
                        process.stdout.readline(), timeout=timeout
                    )
                except asyncio.TimeoutError:
                    process.kill()
                    buffer.append("[超时] 已终止")
                    break

                if not line:
                    break

                text = line.decode("utf-8", errors="replace").strip()
                if text:
                    buffer.append(text)
                    yield text

            await process.wait()
            yield "[DONE]"

        except Exception as e:
            yield "[错误] {}".format(str(e))
