"""OpenAI-compatible continuous conversation controller."""

import re

from core.openai import OpenAIManager
from core.external_conversation import ExternalConversationController
from core.utils.logger import logger


class OpenAIConversationController(ExternalConversationController):
    """Manages multi-turn conversation for OpenAI-compatible services."""

    CONFIG_PREFIX = "openai"
    BACKEND_NAME = "OpenAI"
    LOG_MODULE = "OpenAI Conv"
    WAKEUP_SOURCE = "openai"
    MANAGER = OpenAIManager

    async def _handle_voice_tool(self, tool, original_text):
        from core.ref import get_app

        if not self.active:
            return False
        response = "抱歉，无法确定提醒内容，请重新说一遍。"
        name, args = tool.get("name"), tool.get("arguments")
        try:
            if not isinstance(args, dict) or re.search(r"如果|假如|除非|每天|每周|每月|明天|后天|每隔|还是|或者|然后|并且|别取消|不要取消|不取消|不是|是什么意思|有多长|如何|怎么|为什么|\d\s*[.．]\s*\d", original_text):
                raise ValueError("ambiguous reminder")
            if name == "set_reminder":
                if set(args) - {"seconds", "subject"} or "seconds" not in args or not re.search(r"倒计时|定时|提醒", original_text) or not re.search(r"[0-9零〇一二两三四五六七八九十百]+(?:小时|分钟|分|秒钟|秒)", original_text):
                    raise ValueError("missing explicit duration")
                action, seconds, subject = "start", args["seconds"], args.get("subject")
                from core.services.countdown import _PART, _number
                parts = list(_PART.finditer(original_text))
                parsed_seconds = sum(_number(part.group(1)) * (3600 if part.group(2) == "小时" else 60 if part.group(2) in ("分钟", "分") else 1) for part in parts)
                if type(seconds) is not int or seconds != parsed_seconds or (subject is not None and (not isinstance(subject, str) or subject not in original_text)):
                    raise ValueError("unverified reminder parameters")
                requested_item = re.search(r"提醒我(.+?)[。！？,.!?]*$", original_text) if original_text.find("提醒我") > parts[-1].end() else None
                if requested_item and subject != requested_item.group(1):
                    raise ValueError("missing reminder subject")
                if 0 <= original_text.find("提醒我") < parts[0].start():
                    trailing_item = original_text[parts[-1].end():].strip("后。！？,.!? ")
                    if trailing_item and subject != trailing_item:
                        raise ValueError("unverified reminder subject")
            elif name in ("query_reminder", "cancel_reminder") and not args:
                action, seconds, subject = ("query" if name == "query_reminder" else "cancel"), None, None
            else:
                raise ValueError("invalid reminder tool")
            app = get_app()
            if not app or not getattr(app, "countdown", None):
                raise ValueError("countdown unavailable")
            response = await app.countdown.execute(action, seconds, subject)
        except (ValueError, TypeError, OSError) as exc:
            logger.warning(f"[Reminder] Tool rejected or failed: {type(exc).__name__}: {exc}")
        await self._stop_recording()
        try:
            await self._play_tts(response)
        finally:
            await self._start_recording()
        return True
