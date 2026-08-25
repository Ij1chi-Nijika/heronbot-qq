# HeronBot 综合智能体群管机器人

基于 [NoneBot2](https://github.com/nonebot/nonebot2)、[NapCatQQ](https://github.com/NapNeko/NapCatQQ) 和 [OneBot11](https://github.com/botuniverse/onebot-11) 的群消息 AI 审核插件。插件只审核白名单群，违规时撤回原消息并公开警告；同一用户在配置时间窗口内多次违规时，按阈值阶梯禁言。文字和可访问的网络图片均可交给支持视觉的模型审核。

## 安装

要求 Python 3.10 或更高版本、[uv](https://docs.astral.sh/uv/) 以及已经登录 QQ 的 NapCatQQ。

```bash
uv sync --frozen
cp .env.example .env
```

`uv sync --frozen` 会根据 `uv.lock` 创建 `.venv` 并安装运行及开发依赖。生产环境不需要测试工具时使用：

```bash
uv sync --frozen --no-dev
```

项目同时提供 `requirements.txt` 作为生产依赖清单；在不使用项目锁文件的传统环境中，也可以执行 `uv pip install -r requirements.txt`。LGPL-V3.0

编辑 `.env`，至少设置：

```dotenv
ONEBOT_ACCESS_TOKEN=与NapCat中一致的令牌
AI_MODERATION_GROUP_WHITELIST=[123456789]
AI_MODERATION_ADMIN_USERS=[你的QQ号]
AI_MODERATION_API_BASE=https://api.openai.com/v1
AI_MODERATION_API_KEY=你的密钥
AI_MODERATION_MODEL=gpt-4.1-mini
```

处罚阶梯格式是 `违规次数:禁言秒数`。默认配置表示近 7 天第 3 次违规禁言 1 分钟、第 5 次 10 分钟、第 8 次 1 小时、第 12 次 1 天：

```dotenv
AI_MODERATION_MUTE_LADDER=3:60,5:600,8:3600,12:86400
AI_MODERATION_VIOLATION_WINDOW_DAYS=7
```

## 连接 NapCatQQ

在 NapCat WebUI 新建“网络配置 -> WebSocket 客户端”，启用反向 WebSocket：

- URL：`ws://127.0.0.1:8080/onebot/v11/ws`
- Access Token：与 `.env` 的 `ONEBOT_ACCESS_TOKEN` 相同
- 消息格式：Array

启动机器人：

```bash
uv run bot.py
```
> **TIPS**  
> 机器人 QQ 必须是白名单群的管理员，否则无法撤回普通成员消息或执行禁言。群主、其他管理员的消息仍会审核和警告，但 QQ 权限规则可能阻止机器人撤回或禁言他们；免审账号可放入 `AI_MODERATION_EXEMPT_USERS`。

## 管理命令

将允许控制审核的 QQ 号配置到 `AI_MODERATION_ADMIN_USERS`，例如：

```dotenv
AI_MODERATION_ADMIN_USERS=[12345678,87654321]
```

授权用户可在群内使用：

- `!help`：查看所有审核指令；所有群成员均可使用。
- `!start`：开启当前群的消息检测。
- `!stop`：关闭当前群的消息检测。
- `!status`：查询当前群的检测状态。
- `!deldata <QQ号>`：删除指定 QQ 在当前群的全部标记记录。
- `!mute @某人 <时长>`：按指定时长手动禁言成员。纯数字按分钟，也支持 `s/m/h/d` 或“秒/分钟/小时/天”，例如 `!mute @某人 30`、`!mute @某人 90s`、`!mute @某人 2h`；最长 30 天。
- `!ban @某人`：将成员踢出当前群，但不加入黑名单。
- `!block @某人`：将成员加入当前群黑名单并踢出，之后自动拒绝或移除其再次入群。
- `!unblock @某人`：将成员移出当前群黑名单。

开关状态和黑名单按群保存到 SQLite，机器人重启后不会丢失。管理命令无法在不属于 `AI_MODERATION_GROUP_WHITELIST` 的群中执行。

## 行为与安全

- AI 接口不可用、超时或返回无法解析的内容时采取“放行”策略，不会误删消息。
- 违规记录持久化在 `data/moderation.db`，重启不会清空。
- 每次违规都会警告；达到某一阈值后，该次及之后的违规应用当前最高档禁言。
- 警告消息会显示本次禁言分钟数和当前标记次数，并附带 `res/maodie.jpg`。
- 可通过 `AI_MODERATION_SYSTEM_PROMPT` 定制群规。
- 图片 URL 会发送给所配置的 AI 服务；若有隐私要求，应使用可信的自建兼容服务。
- 若第三方兼容接口不支持 `response_format`，设置 `AI_MODERATION_JSON_MODE=false`。

## 测试

```bash
uv sync --frozen
uv run pytest
```

## 证书

本项目基于Nonebot2，采用LGPLv3证书开源
