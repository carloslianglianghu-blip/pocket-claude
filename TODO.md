# Claude Code IM Bridge

通过 IM 工具远程控制 Claude Code，随时随地开发项目。

## 支持平台

- 钉钉 (DingTalk) - Stream 模式，无需公网 IP
- Telegram - Polling 模式

## 项目目标

- 手机发消息 → Claude Code 执行 → 结果返回手机
- 支持多轮对话讨论方案
- 支持进度反馈和任务控制

## 开发阶段

### Phase 1: MVP - 基础通信 (P0) ✅

**目标**: 跑通最小可用流程

- [x] 项目初始化 (Python + python-telegram-bot)
- [x] 基础命令处理 (`/start`, `/help`)
- [x] Claude Code CLI 调用封装
- [x] 消息收发闭环 (用户消息 → Claude → 返回用户)
- [x] 长消息分片处理
- [ ] ECS 配置代理 (运维)
- [ ] 创建 Telegram Bot (运维)

**验收标准**: ✅ 发送 "hello" 能收到 Claude 的回复

### Phase 2: 会话管理 (P0) ✅

**目标**: 支持多轮对话

- [x] 会话上下文维护 (session_id 正确传递给 Claude CLI)
- [x] `/clear` 清空会话
- [x] `/project <path>` 切换工作目录
- [x] 会话持久化 (JSON 文件存储)

**验收标准**: ✅ 可以连续对话，Claude 记得上下文

### Phase 3: 任务控制 (P1)

**目标**: 控制长时间任务

- [ ] `/status` 查询任务状态
- [ ] `/stop` 终止任务
- [ ] `/logs` 查看输出日志
- [ ] 定时进度推送
- [ ] 关键节点通知

**验收标准**: 长任务可以查看进度、中途终止

### Phase 4: 执行模式 (P1)

**目标**: 灵活的确认机制

- [ ] `/mode auto` 自动模式 (跳过确认)
- [ ] `/mode manual` 手动模式
- [ ] `/confirm` 主动确认

**验收标准**: 可以切换自动/手动模式

### Phase 5: 多项目多会话 (P2)

**目标**: 并发管理

- [ ] 项目管理 (`/projects`, `/project create`)
- [ ] 多会话支持 (`/sessions`, `/new`, `/switch`)
- [ ] 项目配置 (路径、背景、角色)
- [ ] 并发控制 (资源限制)
- [ ] 消息路由标记

**验收标准**: 可同时运行多个独立任务

---

## 技术栈

- Python 3.10+
- python-telegram-bot
- asyncio + subprocess
- SQLite (会话持久化)
- systemd (守护进程)

## 项目结构

```
telegram-bridge/
├── bot/
│   ├── __init__.py
│   ├── main.py              # 入口
│   ├── handlers.py          # 命令处理
│   └── messages.py          # 消息格式化
├── core/
│   ├── __init__.py
│   ├── claude_client.py     # Claude CLI 封装
│   ├── session.py           # 会话管理
│   ├── project.py           # 项目管理
│   └── progress.py          # 进度追踪
├── config/
│   ├── __init__.py
│   └── settings.py          # 配置管理
├── data/
│   └── sessions/
├── main.py
├── requirements.txt
├── .env.example
└── README.md
```

## 配置项

```env
# Telegram
TELEGRAM_BOT_TOKEN=
TELEGRAM_USER_ID=

# 代理
HTTPS_PROXY=http://127.0.0.1:7890

# Claude Code
CLAUDE_PATH=claude
DEFAULT_PROJECT_DIR=~/projects

# 进度
PROGRESS_INTERVAL=30
MAX_MESSAGE_LENGTH=4000

# 执行模式
DEFAULT_MODE=auto

# 并发限制
MAX_CONCURRENT_SESSIONS=3
```
