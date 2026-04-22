# Pocket Claude

口袋里的 Claude Code — 通过 IM 远程控制 Claude Code，随时随地开发项目。

[English](README_EN.md)

## 功能特性

- **多平台支持**：钉钉（Stream 模式）+ Telegram（Polling 模式）
- **实时进度反馈**：钉钉 AI 卡片流式更新，直观展示执行状态
- **多用户隔离**：每个用户独立的会话和项目空间
- **任务控制**：支持查看状态、终止任务、查看日志
- **执行模式**：auto（自动）/ safe（安全）/ plan（只读）三种模式
- **会话持久化**：对话上下文自动保存，支持多轮讨论

## 快速开始

### 方式一：直接运行

#### 1. 安装依赖

```bash
cd telegram-bridge
pip install -r requirements.txt
```

#### 2. 配置环境变量

```bash
cp .env.example .env
# 编辑 .env 填入配置
```

#### 3. 启动服务

**钉钉机器人：**
```bash
python3.8 dingtalk/main.py
```

**Telegram 机器人：**
```bash
python3.8 bot/main.py
```

### 方式二：Docker 部署

#### 1. 配置环境变量

```bash
cp .env.example .env
# 编辑 .env 填入配置
```

#### 2. 启动钉钉机器人

```bash
docker-compose up -d dingtalk
```

#### 3. 启动 Telegram 机器人（可选）

```bash
docker-compose --profile telegram up -d telegram
```

#### 4. 查看日志

```bash
docker-compose logs -f dingtalk
```

## 配置说明

| 环境变量 | 说明 | 必填 |
|---------|------|-----|
| `DINGTALK_CLIENT_ID` | 钉钉机器人 Client ID | 钉钉必填 |
| `DINGTALK_CLIENT_SECRET` | 钉钉机器人 Client Secret | 钉钉必填 |
| `DINGTALK_ALLOWED_USERS` | 用户白名单（逗号分隔，留空允许所有） | 否 |
| `TELEGRAM_BOT_TOKEN` | Telegram Bot Token | Telegram 必填 |
| `TELEGRAM_USER_ID` | 授权的 Telegram 用户 ID | Telegram 必填 |
| `HTTPS_PROXY` | 代理地址 | 否 |
| `DEFAULT_PROJECT_DIR` | 默认项目目录 | 否 |
| `MAX_MESSAGE_LENGTH` | 消息最大长度 | 否 |

## 创建钉钉机器人

1. 登录 [钉钉开发者平台](https://open-dev.dingtalk.com)
2. 创建企业内部机器人
3. 获取 **Client ID** 和 **Client Secret**
4. 配置机器人回调地址（Stream 模式无需公网 IP）

## 使用指南

### 基础命令

| 命令 | 说明 |
|-----|------|
| `/start` | 启动助手，显示状态 |
| `/help` | 显示帮助信息 |
| `/project <路径>` | 切换工作目录 |
| `/projects` | 列出所有项目 |
| `/sync` | 同步 Claude Code 项目 |
| `/mode [auto\|safe\|plan]` | 切换执行模式 |
| `/status` | 查看会话状态 |
| `/stop` | 终止当前任务 |
| `/logs` | 查看任务输出日志 |
| `/clear` | 清空对话上下文 |

### 执行模式说明

| 模式 | 说明 | 适用场景 |
|-----|------|---------|
| `auto` | 自动处理所有权限请求 | 熟悉项目、快速执行 |
| `safe` | 自动接受编辑，其他需确认 | 日常开发 |
| `plan` | 只读模式，不执行修改 | 分析代码、讨论方案 |

### 使用示例

```
用户: 帮我查看 main.py 的前 50 行
Claude: [读取文件并展示内容]

用户: 添加一个日志打印语句
Claude: [编辑文件并返回结果]

用户: 运行测试
Claude: [执行测试并返回结果]
```

## 架构图

```
┌─────────────────────────────────────────────────────────────────┐
│                         用户端                                   │
│              ┌─────────────┐    ┌─────────────┐                │
│              │   钉钉 App   │    │ Telegram App│                │
│              └──────┬──────┘    └──────┬──────┘                │
└─────────────────────┼──────────────────┼────────────────────────┘
                      │                  │
                      ▼                  ▼
┌─────────────────────────────────────────────────────────────────┐
│                    Pocket Claude Server                        │
│  ┌──────────────────┐              ┌──────────────────┐         │
│  │  DingTalk Handler │              │ Telegram Handler │         │
│  │  (Stream 模式)    │              │  (Polling 模式)  │         │
│  └────────┬─────────┘              └────────┬─────────┘         │
│           │                                  │                   │
│           └──────────────┬───────────────────┘                   │
│                          ▼                                       │
│           ┌──────────────────────────┐                          │
│           │      SessionManager      │                          │
│           │   (多用户会话隔离)        │                          │
│           └────────────┬─────────────┘                          │
│                        │                                         │
│                        ▼                                         │
│           ┌──────────────────────────┐                          │
│           │      ClaudeClient        │                          │
│           │   (CLI 调用封装)         │                          │
│           └────────────┬─────────────┘                          │
│                        │                                         │
│           ┌────────────┴─────────────┐                          │
│           │       TaskManager        │                          │
│           │   (任务追踪/控制)         │                          │
│           └──────────────────────────┘                          │
└────────────────────────┼────────────────────────────────────────┘
                         │
                         ▼
┌─────────────────────────────────────────────────────────────────┐
│                      Claude Code CLI                             │
│                 (代码读写/命令执行)                               │
└─────────────────────────────────────────────────────────────────┘
                         │
                         ▼
┌─────────────────────────────────────────────────────────────────┐
│                       项目代码库                                 │
│                  (用户指定的 working_dir)                        │
└─────────────────────────────────────────────────────────────────┘
```

### 数据流

1. **消息接收**：钉钉/Telegram 接收用户消息
2. **会话查找**：SessionManager 根据用户 ID 获取/创建会话
3. **任务执行**：ClaudeClient 调用 Claude Code CLI，TaskManager 追踪状态
4. **进度反馈**：流式事件实时推送到 IM（钉钉 AI 卡片 / Telegram 状态消息）
5. **结果返回**：执行完成后返回完整结果

## 项目结构

```
telegram-bridge/
├── bot/
│   ├── handlers.py      # Telegram 命令处理
│   └── messages.py      # 消息分片处理
├── core/
│   ├── claude_client.py # Claude Code CLI 封装
│   ├── session.py       # 会话管理
│   ├── task.py          # 任务追踪
│   ├── stream.py        # 流式事件处理
│   └── single_instance.py # 单实例保护
├── config/
│   └── settings.py      # 配置管理
├── dingtalk/
│   └── main.py          # 钉钉机器人入口
├── data/
│   └── sessions/        # 会话数据存储
├── .env.example         # 环境变量示例
└── requirements.txt     # 依赖列表
```

## 常见问题

### Q: 钉钉消息发送失败？
检查 Client ID/Secret 是否正确，网络是否需要代理。

### Q: Claude Code 命令找不到？
确保已安装 Claude Code CLI 并在 PATH 中：
```bash
npm install -g @anthropic-ai/claude-code
```

### Q: 多用户会话冲突？
当前版本已支持多用户隔离，每个用户有独立的会话空间。

### Q: 如何查看我的钉钉 sender_id？
发送任意消息后，查看服务日志：
```
收到消息: sender=xxx, id=$:LWCP_v1:$xxxxx
```

## 技术栈

- Python 3.8+
- python-telegram-bot 21.0+
- dingtalk-stream 0.24+
- asyncio

## License

MIT