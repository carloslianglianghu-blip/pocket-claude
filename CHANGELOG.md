# Pocket Claude 更新日志

## [Unreleased]

### 待开发
- 输入验证和安全加固
- 操作审计日志
- 监控指标和健康检查端点
- 命令补全和提示
- Docker 部署支持

---

## v1.0.0 - 2024-04-22

### 新增功能

#### 多用户会话隔离
- 每个用户独立的会话空间和活跃项目
- Session 新增 `user_id` 字段
- 项目映射 key 改为 `user_id||working_dir`
- 新用户首次访问自动继承 default 用户的项目

#### 钉钉用户白名单
- 新增 `DINGTALK_ALLOWED_USERS` 配置
- 支持按 sender_id 限制访问权限
- 未配置时允许所有人访问（向后兼容）

#### 执行模式
- `auto` 模式：自动处理所有权限请求
- `safe` 模式：自动接受编辑，其他需确认
- `plan` 模式：只读模式，不执行修改操作

#### 任务控制
- `/status` 查看会话状态和任务进度
- `/stop` 终止正在运行的 Claude Code 任务
- `/logs` 查看任务输出日志（支持指定行数）
- 超时控制（默认 300 秒）

#### 进度反馈
- 钉钉 AI 卡片流式更新实时进度
- Telegram 状态消息节流更新
- 工具执行详情显示（文件名、命令等）

#### 项目管理
- `/projects` 列出用户已访问的所有项目
- `/project <编号>` 按编号快速切换
- `/sync` 从 ~/.claude/projects 同步项目

### 技术改进

#### 流式事件处理
- 新增 `StreamBuffer` 累积进度状态
- 新增 `StreamEvent` 统一事件格式
- 支持 TEXT、TOOL_USE、TOOL_RESULT、ERROR 等事件类型
- 钉钉 AI 卡片异步更新机制

#### 任务追踪
- 新增 `TaskManager` 管理运行中的任务
- 任务状态：pending、running、completed、stopped、timeout、error
- 支持任务历史节点记录

#### 单实例保护
- 防止重复启动导致消息冲突
- 使用文件锁实现跨进程互斥

### 修复

- 修复钉钉任务状态卡片显示空白问题
- 修复钉钉 AI 卡片进度条空白问题
- 修复长消息分片逻辑在换行处优先拆分
- 修复 Telegram 会话无法正确保存的问题

---

## v0.5.0 - 2024-04-12

### 新增
- 基础命令系统：/start、/help、/project、/clear
- Claude Code CLI 调用封装
- 会话持久化（JSON 文件存储）
- 钉钉 Stream 模式支持（无需公网 IP）
- Telegram Polling 模式支持
- 长消息自动分片
- Markdown 消息渲染

---

## v0.1.0 - 2024-03-20

### 新增
- 项目初始化
- 基础消息收发闭环
- Claude Code CLI 基础调用