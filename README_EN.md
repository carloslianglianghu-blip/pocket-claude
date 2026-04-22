# Pocket Claude

Claude Code in your pocket — control [Claude Code](https://docs.anthropic.com/en/docs/claude-code) remotely via IM (DingTalk/Telegram), develop anywhere, anytime.

[中文文档](README.md)

## Features

- **Multi-platform**: DingTalk (Stream mode, no public IP needed) + Telegram (Polling mode)
- **Real-time progress**: DingTalk AI Card streaming updates with tool execution details
- **Multi-user isolation**: Each user has independent sessions and project spaces
- **Task control**: View status, stop tasks, read logs
- **Execution modes**: auto / safe / plan — choose the right safety level
- **Session persistence**: Conversation context auto-saved, supports multi-turn discussions

## Quick Start

### Option 1: Run Directly

```bash
cd telegram-bridge
pip install -r requirements.txt
cp .env.example .env
# Edit .env with your credentials
```

**Start DingTalk bot:**
```bash
python3 dingtalk/main.py
```

**Start Telegram bot:**
```bash
python3 bot/main.py
```

### Option 2: Docker

```bash
cp .env.example .env
# Edit .env with your credentials

# Start DingTalk bot
docker-compose up -d dingtalk

# Start Telegram bot (optional)
docker-compose --profile telegram up -d telegram
```

## Configuration

| Variable | Description | Required |
|----------|-------------|----------|
| `DINGTALK_CLIENT_ID` | DingTalk bot Client ID | DingTalk |
| `DINGTALK_CLIENT_SECRET` | DingTalk bot Client Secret | DingTalk |
| `DINGTALK_ALLOWED_USERS` | Whitelist (comma-separated sender IDs, empty = allow all) | No |
| `TELEGRAM_BOT_TOKEN` | Telegram Bot Token (from @BotFather) | Telegram |
| `TELEGRAM_USER_ID` | Authorized Telegram user ID | Telegram |
| `HTTPS_PROXY` | Proxy URL | No |
| `DEFAULT_PROJECT_DIR` | Default project directory | No |
| `MAX_MESSAGE_LENGTH` | Max message length (auto-split) | No |

## Setup DingTalk Bot

1. Go to [DingTalk Developer Platform](https://open-dev.dingtalk.com)
2. Create an enterprise internal bot
3. Get **Client ID** and **Client Secret**
4. Stream mode requires no public IP or callback URL

## Commands

| Command | Description |
|---------|-------------|
| `/start` | Start assistant, show status |
| `/help` | Show help |
| `/project <path>` | Switch working directory |
| `/projects` | List all projects |
| `/sync` | Sync Claude Code projects |
| `/mode [auto\|safe\|plan]` | Switch execution mode |
| `/status` | View session status |
| `/stop` | Stop current task |
| `/logs` | View task output |
| `/clear` | Clear conversation |

### Execution Modes

| Mode | Description | Use Case |
|------|-------------|----------|
| `auto` | Auto-approve all actions | Quick execution on trusted projects |
| `safe` | Auto-accept edits, confirm others | Daily development |
| `plan` | Read-only, no modifications | Code review and analysis |

## Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                          Clients                                 │
│               ┌─────────────┐    ┌─────────────┐               │
│               │  DingTalk    │    │  Telegram    │               │
│               │    App       │    │    App       │               │
│               └──────┬──────┘    └──────┬──────┘               │
└──────────────────────┼──────────────────┼───────────────────────┘
                       │                  │
                       ▼                  ▼
┌─────────────────────────────────────────────────────────────────┐
│                    Pocket Claude Server                        │
│  ┌──────────────────┐              ┌──────────────────┐         │
│  │  DingTalk Handler │              │ Telegram Handler │         │
│  │  (Stream mode)    │              │  (Polling mode)  │         │
│  └────────┬─────────┘              └────────┬─────────┘         │
│           │                                  │                   │
│           └──────────────┬───────────────────┘                   │
│                          ▼                                       │
│           ┌──────────────────────────┐                          │
│           │      SessionManager      │                          │
│           │  (multi-user isolation)  │                          │
│           └────────────┬─────────────┘                          │
│                        │                                         │
│                        ▼                                         │
│           ┌──────────────────────────┐                          │
│           │      ClaudeClient        │                          │
│           │    (CLI invocation)      │                          │
│           └────────────┬─────────────┘                          │
│                        │                                         │
│           ┌────────────┴─────────────┐                          │
│           │       TaskManager        │                          │
│           │  (task tracking/control) │                          │
│           └──────────────────────────┘                          │
└────────────────────────┼────────────────────────────────────────┘
                         │
                         ▼
┌─────────────────────────────────────────────────────────────────┐
│                     Claude Code CLI                              │
│              (code read/write, command execution)                │
└─────────────────────────────────────────────────────────────────┘
                         │
                         ▼
┌─────────────────────────────────────────────────────────────────┐
│                      Project Repository                          │
│                 (user-specified working_dir)                     │
└─────────────────────────────────────────────────────────────────┘
```

### Data Flow

1. **Receive**: DingTalk/Telegram receives user message
2. **Session**: SessionManager gets/creates session by user ID
3. **Execute**: ClaudeClient invokes Claude Code CLI, TaskManager tracks status
4. **Progress**: Stream events pushed to IM in real-time (AI Card / status message)
5. **Result**: Full response sent after execution completes

## Project Structure

```
telegram-bridge/
├── bot/
│   ├── handlers.py      # Telegram command handlers
│   └── messages.py      # Message splitting
├── core/
│   ├── claude_client.py # Claude Code CLI wrapper
│   ├── session.py       # Session management
│   ├── task.py          # Task tracking
│   ├── stream.py        # Stream event processing
│   └── single_instance.py # Single instance lock
├── config/
│   └── settings.py      # Configuration
├── dingtalk/
│   └── main.py          # DingTalk bot entry
├── data/
│   └── sessions/        # Session data storage
├── .env.example         # Environment variables
└── requirements.txt     # Dependencies
```

## FAQ

### DingTalk messages not sending?
Check Client ID/Secret are correct and if a proxy is needed.

### Claude Code command not found?
Install Claude Code CLI:
```bash
npm install -g @anthropic-ai/claude-code
```

### How to find my DingTalk sender_id?
Send any message and check server logs:
```
收到消息: sender=xxx, id=$:LWCP_v1:$xxxxx
```

## Tech Stack

- Python 3.8+
- python-telegram-bot 21.0+
- dingtalk-stream 0.24+
- asyncio

## License

MIT