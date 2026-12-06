import asyncio
import json
from datetime import datetime
from unittest.mock import AsyncMock, patch

from core.services.alarms import AlarmService
from core.services.countdown import CountdownService, write_reminder_state
from core.services.intent_router import IntentRouter


def test_multiple_alarms_and_a_reminder_are_independent(tmp_path):
    async def run():
        now = datetime.fromisoformat("2026-11-29T21:44:00+08:00").timestamp()
        countdown_path = tmp_path / "countdown.json"
        alarms_path = tmp_path / "alarms.json"
        timer = CountdownService(countdown_path, now=lambda: now)
        alarms = AlarmService(alarms_path, announce=AsyncMock(return_value=True), now=lambda: now)
        await alarms.start(countdown_path)
        await timer.start()

        async def speak(text, service=alarms):
            return await IntentRouter.execute(IntentRouter.match(text, ["退出"]), timer, service)

        await speak("五分钟后提醒我喝水")
        before_alarm = countdown_path.read_bytes()
        assert await speak("十点钟提醒一下我") == "已设置明天10点整的闹铃。"
        assert await speak("设置后天十点的闹铃") == "已设置后天10点整的闹铃。"
        assert "已经设置" in await speak("设置明天10:00的闹铃")
        assert countdown_path.read_bytes() == before_alarm
        assert "有2个闹铃" in await speak("查看闹铃")
        assert "请说要取消的日期和时间" in await speak("取消闹铃")
        assert "请说要取消的日期和时间" in await speak("取消十点的闹铃")

        await alarms.close()
        restored = AlarmService(alarms_path, announce=AsyncMock(return_value=True), now=lambda: now)
        await restored.start(countdown_path)
        assert "有2个闹铃" in await speak("查看闹铃", restored)
        assert await speak("取消明天十点的闹铃", restored) == "已取消明天10点整的闹铃。"
        assert countdown_path.read_bytes() == before_alarm
        after_alarm = alarms_path.read_bytes()
        assert await speak("取消提醒", restored) == "已取消倒计时。"
        assert alarms_path.read_bytes() == after_alarm
        assert await speak("取消闹铃", restored) == "已取消后天10点整的闹铃。"
        assert await speak("查看闹铃", restored) == "目前没有设置闹铃。"
        await restored.close()
        await timer.close()

    asyncio.run(run())


def test_alarm_list_speaks_each_due_alarm_once(tmp_path):
    async def run():
        path = tmp_path / "alarms.json"
        write_reminder_state(path, {"alarms": [100, 101], "legacy_id": None})
        calls = []
        finished = asyncio.Event()

        async def announce(subject, *, alarm):
            calls.append((subject, alarm))
            if len(calls) == 2:
                finished.set()
            return True

        alarms = AlarmService(path, announce=announce, now=lambda: 102)
        await alarms.start()
        await asyncio.wait_for(finished.wait(), 1)
        assert calls == [(None, True), (None, True)]
        assert json.loads(path.read_text())["alarms"] == []
        await alarms.close()

    asyncio.run(run())


def test_legacy_alarm_migration_is_idempotent_after_cleanup_failure(tmp_path):
    async def run():
        previous = tmp_path / "countdown.json"
        new_path = tmp_path / "alarms.json"
        write_reminder_state(previous, {"id": "legacy", "deadline": 100, "alarm": True, "subject": None})
        done = asyncio.Event()

        async def announce(subject, *, alarm):
            done.set()
            return True

        def fail_cleanup(path, state):
            if path == previous:
                raise OSError("legacy path was unavailable")
            return write_reminder_state(path, state)

        first = AlarmService(new_path, announce=announce, now=lambda: 101)
        with patch("core.services.alarms.write_reminder_state", side_effect=fail_cleanup):
            await first.start(previous)
            await asyncio.wait_for(done.wait(), 1)
        await first.close()
        assert json.loads(new_path.read_text()) == {"alarms": [], "legacy_id": "legacy"}
        assert json.loads(previous.read_text())["id"] == "legacy"

        again = AsyncMock(return_value=True)
        second = AlarmService(new_path, announce=again, now=lambda: 102)
        await second.start(previous)
        await asyncio.sleep(0)
        again.assert_not_awaited()
        assert json.loads(previous.read_text())["deadline"] is None
        await second.close()

    asyncio.run(run())
