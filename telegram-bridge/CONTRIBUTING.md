# 贡献指南

感谢您对 Claude Code IM Bridge 的关注！

## 开发环境设置

```bash
# 克隆仓库
git clone https://github.com/your-repo/claude-code-im-bridge.git
cd claude-code-im-bridge

# 安装依赖
pip install -r telegram-bridge/requirements.txt

# 配置环境
cp telegram-bridge/.env.example telegram-bridge/.env
```

## 代码规范

- 使用 Python 3.8+ 特性
- 遵循 PEP 8 代码风格
- 函数和类添加类型注解
- 关键逻辑添加注释

## 提交规范

使用 Conventional Commits：

| 类型 | 说明 |
|-----|------|
| `feat` | 新功能 |
| `fix` | 修复 bug |
| `docs` | 文档更新 |
| `refactor` | 重构代码 |
| `test` | 测试相关 |
| `chore` | 其他杂项 |

示例：
```
feat: 支持多用户会话隔离
fix: 修复钉钉 AI 卡片空白问题
docs: 更新 README 安装说明
```

## 项目结构

```
telegram-bridge/
├── bot/           # Telegram 相关代码
├── dingtalk/      # 钉钉相关代码
├── core/          # 核心模块（会话、任务、Claude 调用）
├── config/        # 配置管理
└── data/          # 数据存储目录
```

## 测试

目前项目暂无自动化测试，建议手动测试：

1. 启动钉钉/Telegram 服务
2. 测试所有命令功能
3. 测试长消息分片
4. 测试任务控制（终止、日志）

## 发布流程

1. 更新版本号（如有）
2. 更新 CHANGELOG（如有）
3. 提交代码到 main 分支
4. 创建 Release Tag

## 问题反馈

- 使用 GitHub Issues
- 提供复现步骤和环境信息
- 附上相关日志

## 代码审查

所有 PR 需要经过审查后合并。请确保：

- 代码风格一致
- 功能测试通过
- 无安全漏洞