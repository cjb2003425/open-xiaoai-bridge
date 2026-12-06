import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import aiohttp
import pytest
from aiohttp import web

from core.external_conversation import ExternalConversationController
from core.services import jev
from core.services.intent_router import IntentRouter


@pytest.mark.parametrize(
    ("status", "choice", "probability", "expected"),
    [
        (200, "weather.query", 0.95, "weather.query"),
        (200, "weather.query", 0.84, None),
        (200, "other", 0.99, None),
        (200, "unknown", 0.99, None),
        (200, "weather.query", True, None),
        (200, "weather.query", None, None),
        (403, "weather.query", 0.99, None),
    ],
)
def test_type_safe_choice_contract(monkeypatch, status, choice, probability, expected):
    async def run():
        requests = []

        async def systemone(request):
            requests.append((request.headers.get("Authorization"), await request.json()))
            return web.json_response({
                "answers": {"intent": {
                    "type": "choice", "choice": choice, "confidence": 0.9,
                    "probabilities": {choice: probability},
                }},
            }, status=status)

        app = web.Application()
        app.router.add_post("/v1/systemone", systemone)
        runner = web.AppRunner(app)
        await runner.setup()
        try:
            site = web.TCPSite(runner, "127.0.0.1", 0)
            await site.start()
            port = runner.addresses[0][1]
            monkeypatch.setattr(jev, "_ENDPOINT", f"http://127.0.0.1:{port}/v1/systemone")
            monkeypatch.setenv("TYPESAFE_API_KEY", "test-key")
            monkeypatch.delenv("TYPESAFE_JEV_MODEL", raising=False)
            assert await jev.classify("明天带不带伞", {"weather.query": "查询天气"}) == expected
        finally:
            await runner.cleanup()

        (authorization, payload), = requests
        assert authorization == "Bearer test-key"
        assert payload["model"] == "jev-latest"
        assert payload["state"] == "明天带不带伞"
        assert payload["questions"]["intent"]["type"] == "choice"
        assert set(payload["questions"]["intent"]["criteria"]) == {"weather.query", "other"}

    asyncio.run(run())


def test_jev_timeout_and_disabled_key_fall_back(monkeypatch):
    session = Mock(side_effect=TimeoutError)
    monkeypatch.setattr(aiohttp, "ClientSession", session)
    monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
    assert asyncio.run(jev.classify("明天需要带伞", {"weather.query": "天气"})) is None
    session.assert_not_called()
    monkeypatch.setenv("TYPESAFE_API_KEY", "test-key")
    assert asyncio.run(jev.classify("明天需要带伞", {"weather.query": "天气"})) is None
    assert session.call_args.kwargs["timeout"].total == 2.5


@pytest.mark.parametrize(
    ("text", "choice", "expected"),
    [
        ("帮我开一个三分钟的计时器", "start", (180, None)),
        ("我刚设的定时器还差多久", "query", (None, None)),
        ("把刚才的定时器撤掉", "cancel", (None, None)),
        ("广州明天出门要不要带伞", "weather.query", ("广州", 1, True)),
        ("明天带不带伞？", "weather.query", (None, 1, True)),
        ("上海后天天气咋样", "weather.query", ("上海", 2, False)),
        ("西安外头现在多少度", "weather.query", ("西安", None, False)),
        ("目前的天气怎么样啊", "weather.query", (None, None, False)),
        ("外面的气温多少度", "weather.query", (None, None, False)),
        ("广州的天气有雨吗", "weather.query", ("广州", 0, True)),
        ("帮我开一个三分钟的计时器", "cancel", None),
        ("北京明天有运动会吗", None, None),
        ("别把刚才的定时器撤掉", None, None),
        ("帮我开一个三分钟的计时器，然后取消提醒", None, None),
        ("给妈妈发邮件问她明天有雨没", None, None),
        ("二十一号广州一天有雨吗", None, None),
        ("二零一七年三月二十日天气怎么样啊", None, None),
        ("用烤箱烤土豆最好的温度是多少", None, None),
        ("烤箱的温度是多少度", None, None),
    ],
)
def test_candidates_are_validated_from_original_text(text, choice, expected):
    with patch.object(jev, "classify", AsyncMock(return_value=choice)) as classify:
        result = asyncio.run(IntentRouter.match_with_jev(text))
    if choice is None:
        classify.assert_not_awaited()
    else:
        classify.assert_awaited_once()
    if expected is None:
        assert result.status == "unmatched"
    else:
        assert (result.status, result.intent, result.arguments, result.source) == (
            "command", choice, expected, "jev",
        )


@pytest.mark.parametrize("native", [False, True])
def test_jev_runs_after_rules_and_ends_both_voice_paths(native):
    async def run():
        class Controller(ExternalConversationController):
            MANAGER = Mock()

        controller = Controller(initial_notify=False)
        controller.active = True
        controller._wait_for_speech = AsyncMock(return_value=b"audio")
        controller._wait_for_xiaoai_asr_text = AsyncMock(return_value="帮我开一个三分钟的计时器")
        controller._stop_recording = AsyncMock()
        controller._start_recording = AsyncMock()
        controller._play_tts = AsyncMock()
        controller._play_notify = AsyncMock()
        timer = SimpleNamespace(execute=AsyncMock(return_value="已开始三分钟倒计时。"))
        with (
            patch("core.ref.get_app", return_value=SimpleNamespace(countdown=timer)),
            patch("core.external_conversation.get_vad", return_value=object()),
            patch("core.services.audio.asr.ASRService.asr", return_value="帮我开一个三分钟的计时器"),
            patch.object(jev, "classify", AsyncMock(return_value="start")) as classify,
        ):
            result = await (
                controller._run_one_turn_with_xiaoai_asr() if native else controller._run_one_turn_with_local_asr()
            )
            assert result == "local_done"
            classify.assert_awaited_once()
            timer.execute.assert_awaited_once_with("start", 180, None)
            controller._play_notify.assert_not_awaited()
            assert await controller._route_local_intent("倒计时五分钟") == "local_done"
            classify.assert_awaited_once()

    asyncio.run(run())


def test_jev_cannot_execute_after_interruption():
    async def run():
        class Controller(ExternalConversationController):
            MANAGER = Mock()

        controller = Controller(initial_notify=False)
        controller.active = True

        async def classify(*args):
            controller.active = False
            return "cancel"

        with (
            patch.object(jev, "classify", side_effect=classify),
            patch.object(IntentRouter, "execute", AsyncMock()) as execute,
        ):
            assert await controller._route_local_intent("把刚才的定时器撤掉") == "local_done"
            execute.assert_not_awaited()

    asyncio.run(run())
