import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest

from core.chatgpt_conversation import ChatGPTConversationController
from core.services import intent_classifier
from core.services.intent_router import IntentRouter
from core.services.weather import DayPart, ForecastWeek


@pytest.mark.parametrize(
    ("text", "arguments"),
    [
        ("这周外边会不会挺冷", (None, ForecastWeek.CURRENT, False)),
        ("下一周会不会挺冷", (None, ForecastWeek.NEXT, False)),
        ("广州明天下午出去有必要拿伞吗", ("广州", DayPart(1, "明天下午", 12, 18), True)),
        ("现在的天气状态怎样", (None, None, False)),
        ("明天温度会下降到零度以下吗？", (None, 1, False, 0)),
        ("明天温度会降到零下", (None, 1, False, 0)),
        ("明天温度会下降到零下以下吗", (None, 1, False, 0)),
        ("上海明天最低气温会不会下降到0度以下", ("上海", 1, False, 0)),
    ],
)
def test_classifier_recovers_valid_weather_commands(text, arguments):
    assert IntentRouter.match(text, ["退出"]).status == "unmatched"
    result = IntentRouter.match_with_classifier(text)
    assert (result.status, result.intent, result.arguments, result.source) == (
        "command", "weather.query", arguments, "classifier",
    )


@pytest.mark.parametrize(
    "text",
    [
        "北京明天有运动会吗",
        "烤箱的温度是多少度",
        "朋友说这周会不会挺冷",
        "如果下一周会不会挺冷",
        "别取消倒计时",
        "二十一号天气到底怎样",
        "明天上海不会降到零下",
        "家里明天温度会下降到零度以下吗",
        "这一周会不会挺冷然后帮我取消提醒",
    ],
)
def test_weather_validator_rejects_unrelated_or_unavailable_requests(text):
    with patch.object(intent_classifier, "classify", return_value="weather.query"):
        assert IntentRouter.match_with_classifier(text).status == "unmatched"


@pytest.mark.parametrize("native", [False, True])
def test_classifier_recovered_command_plays_once_and_ends_turn(native):
    async def run():
        transcript = "这周外边会不会挺冷"
        controller = ChatGPTConversationController(initial_notify=False)
        controller.active = True
        controller.backend = Mock()
        controller._wait_for_speech = AsyncMock(return_value=b"audio")
        controller._wait_for_xiaoai_asr_text = AsyncMock(return_value=transcript)
        controller._stop_recording = AsyncMock()
        controller._start_recording = AsyncMock()
        controller._play_tts = AsyncMock()
        controller._play_notify = AsyncMock()
        with (
            patch("core.ref.get_app", return_value=SimpleNamespace()),
            patch("core.external_conversation.get_vad", return_value=object()),
            patch("core.services.audio.asr.ASRService.asr", return_value=transcript),
            patch("core.services.intent_router.query_weather", new=AsyncMock(return_value="本周最低四度。")) as query,
        ):
            turn = controller._run_one_turn_with_xiaoai_asr if native else controller._run_one_turn_with_local_asr
            assert await turn() == "local_done"
        query.assert_awaited_once_with(None, ForecastWeek.CURRENT, False)
        controller._play_tts.assert_awaited_once_with("本周最低四度。")
        controller._play_notify.assert_not_awaited()
        assert not controller.backend.mock_calls

    asyncio.run(run())
