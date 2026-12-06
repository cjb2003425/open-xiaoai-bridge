import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest

from core.chatgpt_conversation import ChatGPTConversationController
from core.services.countdown import AlarmTime
from core.services.intent_router import IntentRouter


@pytest.mark.parametrize("text,status,intent", [
    ("停止倒计时", "command", "cancel"),
    ("如何停止倒计时", "unmatched", None),
    ("退出", "exit", None),
    ("提醒我", "clarify", None),
    ("", "unmatched", None),
    ("十秒后提醒我喝水", "command", "start"),
    ("不要取消提醒", "clarify", None),
    ("十秒后提醒我关火还是喝水", "clarify", None),
    ("什么是倒计时", "unmatched", None),
    ("今天几号", "command", "date.query"),
    ("今天农历的日期是多少", "command", "date.lunar.query"),
    ("今天是农历几月几日", "command", "date.lunar.query"),
    ("请问今天阴历初几", "command", "date.lunar.query"),
    ("农历日期", "command", "date.lunar.query"),
    ("农历九月初九是什么节日", "unmatched", None),
    ("今天的日期是多少？", "command", "date.query"),
    ("请问今天是几月几日", "command", "date.query"),
    ("今天星期几", "command", "date.query"),
    ("告诉我今天周几", "command", "date.query"),
    ("现在是礼拜几", "command", "date.query"),
    ("今天几号上映", "unmatched", None),
    ("今天是什么节日", "unmatched", None),
    ("今天几号然后讲个笑话", "unmatched", None),
    ("现在几点了", "command", "time.query"),
    ("几点了？", "command", "time.query"),
    ("请问现在几点钟了", "command", "time.query"),
    ("告诉我现在几点几分", "command", "time.query"),
    ("现在的时间是多少", "command", "time.query"),
    ("现在几点出门比较好", "unmatched", None),
    ("你几点下班", "unmatched", None),
    ("现在几点了帮我设个倒计时", "unmatched", None),
    ("十点钟提醒一下我", "command", "alarm.set"),
    ("设置10:00的闹铃", "command", "alarm.set"),
    ("取消闹铃", "command", "alarm.cancel"),
    ("闹钟几点响", "command", "alarm.query"),
    ("取消明天十点的闹铃", "command", "alarm.cancel"),
    ("明早十点提醒我喝水", "command", "reminder.set"),
    ("设置25:00的闹铃", "clarify", "alarm.set"),
    ("不要设置十点的闹铃", "unmatched", None),
    ("九点钟", "unmatched", None),
    ("不要帮我设定一个九点钟的闹钟", "unmatched", None),
    ("今天早上九点钟别叫醒我", "unmatched", None),
])
def test_local_routing(text, status, intent):
    result = IntentRouter.match(text, ["退出", "停止", "再见"])
    assert (result.status, result.intent, result.original_text) == (status, intent, text)


def test_invalid_result_does_not_execute():
    async def run():
        timer = AsyncMock()
        result = IntentRouter.match("不要取消提醒", ["退出", "停止"])
        await IntentRouter.execute(result, timer)
        timer.execute.assert_not_awaited()
    asyncio.run(run())


@pytest.mark.parametrize(("text", "clock", "subject"), [
    ("十点钟提醒一下我", AlarmTime(10, 0), None),
    ("九点钟设定个闹铃", AlarmTime(9, 0), None),
    ("帮我设定一个九点钟的闹钟", AlarmTime(9, 0), None),
    ("今天早上九点钟叫醒我", AlarmTime(9, 0, 0), None),
    ("设个明天早上10：05的闹铃", AlarmTime(10, 5, 1), None),
    ("设一个晚上十点半的闹钟", AlarmTime(22, 30), None),
    ("明早十点钟提醒我喝水", AlarmTime(10, 0, 1), "喝水"),
    ("今晚十二点提醒我", AlarmTime(0, 0, 1), None),
])
def test_alarm_routes_the_exact_clock_and_subject(text, clock, subject):
    timer = SimpleNamespace(execute=AsyncMock(return_value="已设置闹铃。"))
    alarms = SimpleNamespace(execute=AsyncMock(return_value="已设置闹铃。"))
    result = IntentRouter.match(text, ["退出"])
    assert asyncio.run(IntentRouter.execute(result, timer, alarms)) == "已设置闹铃。"
    if subject:
        timer.execute.assert_awaited_once_with("reminder.set", subject=subject, clock=clock)
        alarms.execute.assert_not_awaited()
    else:
        alarms.execute.assert_awaited_once_with("alarm.set", clock)
        timer.execute.assert_not_awaited()


@pytest.mark.parametrize(("utc_now", "expected"), [
    (datetime(2026, 12, 2, 15, 59, tzinfo=UTC), "今天是农历十月二十四。"),
    (datetime(2026, 12, 2, 16, 0, tzinfo=UTC), "今天是农历十月二十五。"),
    (datetime(2025, 7, 25, 0, 0, tzinfo=UTC), "今天是农历闰六月初一。"),
])
def test_lunar_date_uses_beijing_day_and_preserves_leap_month(utc_now, expected):
    command = IntentRouter.match("今天农历的日期是多少", ["退出"])
    with patch("core.services.intent_router.datetime") as clock:
        clock.now.side_effect = utc_now.astimezone
        assert asyncio.run(IntentRouter.execute(command, None)) == expected


@pytest.mark.parametrize("native", [False, True])
@pytest.mark.parametrize(("text", "utc_hour", "minute", "expected"), [
    ("今天几号", 16, 5, "今天是2026年11月30日，星期一。"),
    ("现在几点了", 16, 5, "现在是0点05分。"),
    ("现在几点了", 12, 0, "现在是20点整。"),
    ("十点钟提醒一下我", 13, 44, "已设置明天10点整的闹铃。"),
])
def test_local_clock_is_spoken_once(native, text, utc_hour, minute, expected):
    async def run():
        now_utc = datetime(2026, 11, 29, utc_hour, minute, tzinfo=UTC)
        controller = ChatGPTConversationController(initial_notify=False)
        controller.active = True
        controller.backend = Mock()
        controller._wait_for_speech = AsyncMock(return_value=b"audio")
        controller._wait_for_xiaoai_asr_text = AsyncMock(return_value=text)
        controller._stop_recording = AsyncMock()
        controller._start_recording = AsyncMock()
        controller._play_tts = AsyncMock()
        controller._play_notify = AsyncMock()
        alarms = SimpleNamespace(execute=AsyncMock(return_value="已设置明天10点整的闹铃。"))
        with (
            patch("core.ref.get_app", return_value=SimpleNamespace(alarms=alarms)),
            patch("core.external_conversation.get_vad", return_value=object()),
            patch("core.services.audio.asr.ASRService.asr", return_value=text),
            patch("core.services.intent_router.datetime") as clock,
        ):
            clock.now.side_effect = now_utc.astimezone
            turn = controller._run_one_turn_with_xiaoai_asr if native else controller._run_one_turn_with_local_asr
            assert await turn() == "local_done"
        controller._play_tts.assert_awaited_once_with(expected)
        controller._play_notify.assert_not_awaited()
        assert not controller.backend.mock_calls

    asyncio.run(run())


@pytest.mark.parametrize("name,args,text,status", [
    ("set_reminder", {"seconds": 10, "subject": "喝水"}, "十秒后提醒我喝水", "command"),
    ("query_reminder", {}, "查询提醒", "command"),
    ("cancel_reminder", {}, "取消提醒", "command"),
    ("cancel_reminder", {}, "不要取消提醒", "clarify"),
    ("cancel_reminder", {}, "现在还有提醒吗", "clarify"),
    ("set_reminder", {"seconds": 10, "subject": "喝水"}, "别在十秒后提醒我喝水", "clarify"),
    ("set_reminder", {"seconds": 600, "subject": "喝水"}, "五到十分钟后提醒我喝水", "clarify"),
    ("set_reminder", {"seconds": 50}, "十秒后提醒我", "clarify"),
    ("set_reminder", {"seconds": 10, "subject": "关火"}, "十秒后提醒我不要关火", "clarify"),
    ("set_reminder", {"seconds": 10, "extra": 1}, "十秒后提醒我", "clarify"),
    ("unknown", {}, "查询提醒", "clarify"),
])
def test_tool_proposals(name, args, text, status):
    assert IntentRouter.from_tool(name, args, text).status == status
