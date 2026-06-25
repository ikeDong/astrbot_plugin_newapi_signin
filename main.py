import os
import json
import asyncio
from typing import Any

import aiohttp

from astrbot.api.event import filter, AstrMessageEvent
from astrbot.api.star import Context, Star, register
from astrbot.api import logger


@register(
    "astrbot_plugin_newapi_signin",
    "Scriptor",
    "NewAPI 签到插件，支持多账号配置的增删改查与一键签到",
    "1.0.0",
)
class NewApiSigninPlugin(Star):
    def __init__(self, context: Context):
        super().__init__(context)
        self.data_dir = os.path.join(os.path.dirname(__file__), "data")
        os.makedirs(self.data_dir, exist_ok=True)
        self.data_file = os.path.join(self.data_dir, "accounts.json")
        self.data = self._load()

    # ---------- 持久化 ----------
    def _load(self) -> dict:
        if os.path.exists(self.data_file):
            try:
                with open(self.data_file, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception as e:
                logger.error(f"[newapi_signin] 读取配置失败: {e}")
        return {}

    def _save(self):
        try:
            with open(self.data_file, "w", encoding="utf-8") as f:
                json.dump(self.data, f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.error(f"[newapi_signin] 保存配置失败: {e}")

    def _accounts(self, uid: str) -> list:
        return self.data.setdefault(uid, [])

    # 常见签到端点候选（按优先级），用于自动纠正用户填错的后缀
    CHECKIN_PATHS = [
        "/api/user/checkin",
        "/api/user/check_in",
        "/api/user/sign_in",
        "/api/user/clock_in",
    ]
    BALANCE_PATHS = [
        "/api/user/self",
        "/api/user/status",
    ]

    @staticmethod
    def _base_url(url: str) -> str:
        url = url.rstrip("/")
        marker = "/api/user/"
        if marker in url:
            return url[: url.index(marker)]
        if url.endswith("/api/user"):
            return url[: -len("/api/user")]
        return url

    @staticmethod
    def _candidate_urls(url: str) -> list:
        """根据用户填写的 url 生成候选签到地址列表。"""
        url = url.rstrip("/")
        marker = "/api/user/"
        base = NewApiSigninPlugin._base_url(url)
        candidates = [url] if marker in url else []
        for p in NewApiSigninPlugin.CHECKIN_PATHS:
            full = base + p
            if full not in candidates:
                candidates.append(full)
        return candidates

    @staticmethod
    def _format_balance(value: Any) -> str:
        if value is None or value == "":
            return "未知"
        try:
            number = float(value)
        except (TypeError, ValueError):
            return str(value)
        
        # NewAPI 额度换算：1 单位 = $1 / 500,000
        # 如果数字很大（比如 > 10000），通常是额度单位，尝试换算成美元
        if number > 10000:
            usd = number / 500000
            return f"${usd:.6f}".rstrip("0").rstrip(".")
            
        if number.is_integer():
            return str(int(number))
        return f"{number:.6f}".rstrip("0").rstrip(".")

    @staticmethod
    def _find_balance(data: Any) -> Any:
        if not isinstance(data, dict):
            return None
        for key in ("quota", "balance", "remain_quota", "remaining_quota", "credit", "amount"):
            if key in data:
                return data[key]
        nested = data.get("data")
        if isinstance(nested, dict):
            return NewApiSigninPlugin._find_balance(nested)
        return None

    async def _fetch_current_balance(self, session: aiohttp.ClientSession, acc: dict, headers: dict) -> str:
        base = self._base_url(acc["url"])
        last_msg = "未获取到余额"
        for path in self.BALANCE_PATHS:
            url = base + path
            try:
                async with session.get(url, headers=headers, timeout=20) as resp:
                    text = await resp.text()
                    try:
                        body = json.loads(text)
                    except Exception:
                        body = None
                    if resp.status == 404:
                        last_msg = f"余额端点 404：{path}"
                        continue
                    balance = self._find_balance(body)
                    if balance is not None:
                        return self._format_balance(balance)
                    last_msg = f"余额字段不存在：HTTP {resp.status}"
            except asyncio.TimeoutError:
                last_msg = "余额查询超时"
            except Exception as e:
                last_msg = f"余额查询失败：{e}"
        return last_msg

    # ---------- 单个签到 ----------
    async def _do_check_in(self, session: aiohttp.ClientSession, acc: dict) -> str:
        headers = {
            "Authorization": f"Bearer {acc['token']}",
            "New-Api-User": str(acc["userID"]),
            "Content-Type": "application/json",
        }
        last_msg = "无可用端点"
        gained = "未知"
        status = "❌"
        message = last_msg
        for url in self._candidate_urls(acc["url"]):
            try:
                async with session.post(url, headers=headers, timeout=20) as resp:
                    text = await resp.text()
                    try:
                        body = json.loads(text)
                    except Exception:
                        body = None
                    if resp.status == 404:
                        last_msg = f"端点 404：{url}"
                        continue
                    if body is not None and "success" in body:
                        if body.get("success") is True:
                            data = body.get("data") or {}
                            gained = self._format_balance(data.get("quota_awarded"))
                            status = "✅"
                            message = body.get("message") or "签到成功"
                        else:
                            status = "⚠️"
                            message = body.get("message") or "签到失败"
                            gained = "0"
                        break
                    last_msg = f"HTTP {resp.status} {text[:80]}"
                    message = last_msg
            except asyncio.TimeoutError:
                last_msg = "请求超时"
                message = last_msg
            except Exception as e:
                last_msg = str(e)
                message = last_msg
        balance = await self._fetch_current_balance(session, acc, headers)
        return f"{status} {acc['name']}：{message}｜本次获取：{gained}｜当前余额：{balance}"

    # ---------- 指令组 ----------
    @filter.command_group("newapi")
    def newapi(self):
        pass

    @newapi.command("add")
    async def add(self, event: AstrMessageEvent, name: str, url: str, user_id: str, token: str):
        """添加签到配置：/newapi add <名称> <url> <userID> <token>"""
        uid = event.get_sender_id()
        accounts = self._accounts(uid)
        if any(a["name"] == name for a in accounts):
            yield event.plain_result(f"名称「{name}」已存在，请换一个或先删除。")
            return
        accounts.append({"name": name, "url": url, "userID": user_id, "token": token})
        self._save()
        yield event.plain_result(f"已添加配置「{name}」，当前共 {len(accounts)} 条。")

    @newapi.command("list")
    async def list_acc(self, event: AstrMessageEvent):
        """查看签到配置：/newapi list"""
        uid = event.get_sender_id()
        accounts = self._accounts(uid)
        if not accounts:
            yield event.plain_result("还没有任何签到配置，用 /newapi add 添加。")
            return
        lines = ["你的签到配置："]
        for i, a in enumerate(accounts, 1):
            masked = a["token"][:6] + "***" if len(a["token"]) > 6 else "***"
            lines.append(f"{i}. {a['name']} | {a['url']} | uid={a['userID']} | token={masked}")
        yield event.plain_result("\n".join(lines))

    @newapi.command("del")
    async def del_acc(self, event: AstrMessageEvent, target: str):
        """删除配置：/newapi del <名称或序号>"""
        uid = event.get_sender_id()
        accounts = self._accounts(uid)
        idx = None
        if target.isdigit():
            i = int(target) - 1
            if 0 <= i < len(accounts):
                idx = i
        else:
            for i, a in enumerate(accounts):
                if a["name"] == target:
                    idx = i
                    break
        if idx is None:
            yield event.plain_result(f"未找到配置「{target}」。")
            return
        removed = accounts.pop(idx)
        self._save()
        yield event.plain_result(f"已删除配置「{removed['name']}」。")

    @newapi.command("edit")
    async def edit_acc(self, event: AstrMessageEvent, target: str, field: str, value: str):
        """修改配置：/newapi edit <名称或序号> <url|userID|token|name> <新值>"""
        uid = event.get_sender_id()
        accounts = self._accounts(uid)
        acc = None
        if target.isdigit():
            i = int(target) - 1
            if 0 <= i < len(accounts):
                acc = accounts[i]
        else:
            acc = next((a for a in accounts if a["name"] == target), None)
        if acc is None:
            yield event.plain_result(f"未找到配置「{target}」。")
            return
        field_map = {"url": "url", "userid": "userID", "token": "token", "name": "name"}
        key = field_map.get(field.lower())
        if key is None:
            yield event.plain_result("字段只能是 url / userID / token / name。")
            return
        if key == "name" and any(a is not acc and a["name"] == value for a in accounts):
            yield event.plain_result(f"名称「{value}」已存在。")
            return
        acc[key] = value
        self._save()
        yield event.plain_result(f"已更新「{acc['name']}」的 {field}。")

    @newapi.command("go")
    async def go(self, event: AstrMessageEvent):
        """一键签到：/newapi go"""
        uid = event.get_sender_id()
        accounts = self._accounts(uid)
        if not accounts:
            yield event.plain_result("还没有任何签到配置，用 /newapi add 添加。")
            return
        yield event.plain_result(f"开始为 {len(accounts)} 个账号签到…")
        async with aiohttp.ClientSession() as session:
            results = await asyncio.gather(
                *[self._do_check_in(session, a) for a in accounts]
            )
        yield event.plain_result("\n".join(results))

    @newapi.command("help")
    async def help_cmd(self, event: AstrMessageEvent):
        """帮助：/newapi help"""
        yield event.plain_result(
            "NewAPI 签到指令：\n"
            "/newapi add <名称> <url> <userID> <token> 添加配置\n"
            "/newapi list 查看配置\n"
            "/newapi edit <名称或序号> <字段> <新值> 修改（字段：url/userID/token/name）\n"
            "/newapi del <名称或序号> 删除配置\n"
            "/newapi go 一键签到"
        )
