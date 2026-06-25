# astrbot_plugin_newapi_signin

NewAPI 签到插件 for [AstrBot](https://github.com/AstrBotDevs/AstrBot)。

支持用户自行维护多条 NewAPI 站点签到配置，并提供一键签到与增删改查。

## 功能

- 多配置管理：每条配置包含 `名称 / url / userID / token`
- 增删改查：添加、删除、修改、查询
- 一键签到：并发遍历全部配置逐个执行
- 数据持久化：保存为 `data/accounts.json`
- 配置按用户（sender_id）隔离，互不干扰

## 指令

| 指令 | 说明 |
| --- | --- |
| `/newapi help` | 查看帮助 |
| `/newapi add <名称> <url> <userID> <token>` | 添加一条配置 |
| `/newapi list` | 查看当前配置（token 脱敏显示） |
| `/newapi edit <名称或序号> <url|userID|token|name> <新值>` | 修改配置 |
| `/newapi del <名称或序号>` | 删除配置 |
| `/newapi go` | 一键签到 |

> 指令前缀（如 `/`）取决于你的 AstrBot 唤醒前缀配置。

## 使用示例

```
/newapi add 主站 https://api.example.com/api/user/check_in 12 sk-xxxxxxxxxxxx
/newapi list
/newapi go
/newapi edit 主站 token sk-newtoken
/newapi del 主站
```

## 签到接口说明

NewAPI 通用签到为 **POST** 请求到配置的 `url`，鉴权方式：

- Header `Authorization: Bearer <token>`
- Header `New-Api-User: <userID>`

返回解析遵循 NewAPI 标准格式：

```json
{ "success": true, "message": "签到成功", "data": { "quota_awarded": 1000 } }
```

`success=true` 视为成功，`data.quota_awarded` 作为获得额度展示。

> 不同 NewAPI 分支签到路径可能不同（如 `/api/user/check_in`、`/api/user/sign_in` 等），
> 插件会尝试自动匹配多个端点。

## 安装

将 `astrbot_plugin_newapi_signin` 目录放入 AstrBot 的 `data/plugins/` 下，
重启或在 WebUI 插件管理中重载即可。依赖 `aiohttp`（AstrBot 环境通常已自带）。
