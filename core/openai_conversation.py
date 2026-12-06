"""OpenAI-compatible continuous conversation controller."""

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
        from core.services.intent_router import IntentRouter

        if not self.active:
            return False
        response = "抱歉，无法确定提醒内容，请重新说一遍。"
        try:
            result = IntentRouter.from_tool(tool.get("name"), tool.get("arguments"), original_text)
            app = get_app()
            if not app or not getattr(app, "countdown", None):
                raise ValueError("countdown unavailable")
            if not self.active:
                return False
            response = await IntentRouter.execute(result, app.countdown)
        except (ValueError, TypeError, OSError) as exc:
            logger.warning(f"[Reminder] Tool rejected or failed: {type(exc).__name__}: {exc}")
        await self._stop_recording()
        try:
            await self._play_tts(response)
        finally:
            await self._start_recording()
        return True
