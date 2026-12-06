import asyncio
from datetime import datetime
from unittest.mock import AsyncMock
import json

from core.services.countdown import AlarmTime, CountdownService, parse_countdown_command


def test_parse_explicit_commands():
    cases = [
        ("倒计时五分钟", "start", 300),
        ("倒计时5分钟", "start", 300),
        ("倒计时一小时三十分钟", "start", 5400),
        ("设置倒计时三十秒", "start", 30),
        ("取消倒计时", "cancel", None),
        ("停止倒计时", "cancel", None),
        ("倒计时还剩多久", "query", None),
    ]
    for text, action, seconds in cases:
        assert parse_countdown_command(text) == (action, seconds, None)


def test_natural_reminder_intents():
    cases = [
        ("请帮我倒计时五分钟。", ("start", 300, None)),
        ("设置一个五分钟倒计时", ("start", 300, None)),
        ("五分钟后提醒我", ("start", 300, None)),
        ("5分钟后提醒我关火", ("start", 300, "关火")),
        ("提醒我十秒后喝水", ("start", 10, "喝水")),
        ("帮我查询倒计时", ("query", None, None)),
        ("查询提醒", ("query", None, None)),
        ("提醒还剩多久", ("query", None, None)),
        ("取消提醒", ("cancel", None, None)),
    ]
    for text, expected in cases:
        assert parse_countdown_command(text) == expected


def test_reminder_boundaries():
    for text in ("什么是倒计时", "倒计时五分钟是什么意思", "明天五分钟后提醒我关火", "每天五分钟后提醒我关火", "五分钟后提醒我关火如果下雨", "五分钟后提醒我是什么意思", "五分钟后提醒我关火还是十分钟后提醒"):
        assert parse_countdown_command(text) is None
    for text in ("提醒我关火", "帮我设个倒计时", "零秒后提醒我关火", "八天后提醒我关火", "1.5分钟后提醒我关火"):
        parsed = parse_countdown_command(text)
        assert parsed is not None and parsed[0] == "invalid"


def test_unrelated_or_invalid_commands_are_not_started():
    for text in ("什么是倒计时", "解释倒计时五分钟", "退出", "倒计时零分钟"):
        parsed = parse_countdown_command(text)
        assert parsed is None or parsed[0] == "invalid"


def test_countdown_questions_are_left_for_the_backend():
    for text in ("倒计时是什么", "倒计时五分钟是什么意思", "倒计时有什么用"):
        assert parse_countdown_command(text) is None


def test_timer_remaining_time_queries():
    for text in ("定时器还剩多长时间", "查看定时器剩余时间", "定时器还剩多久", "倒计时还剩多长时间", "查询提醒剩余时间"):
        assert parse_countdown_command(text) == ("query", None, None)
    for text in ("定时器是什么", "如何查看定时器剩余时间", "定时器剩余时间是什么意思"):
        assert parse_countdown_command(text) is None
    assert parse_countdown_command("提醒我五分钟后关火") == ("start", 300, "关火")


def test_structured_actions_reject_invalid_parameters(tmp_path):
    async def run():
        timer = CountdownService(tmp_path / "countdown.json")
        await timer.execute("start", 60, "关火")
        prior = timer.timer_id
        for args in (("start", True, None), ("start", 1.5, None), ("start", 0, None), ("start", 604801, None), ("start", 60, "x" * 81), ("wrong", None, None), ("cancel", 5, None)):
            try:
                await timer.execute(*args)
            except ValueError:
                pass
            else:
                raise AssertionError(f"accepted {args!r}")
            assert timer.timer_id == prior
        assert "关火" in await timer.execute("query")
        assert "取消" in await timer.execute("cancel")
        await timer.close()
    asyncio.run(run())


def test_running_timer_uses_monotonic_clock_for_remaining_time(tmp_path):
    async def run():
        wall, monotonic = [100.0], [20.0]
        timer = CountdownService(tmp_path / "countdown.json", now=lambda: wall[0], monotonic=lambda: monotonic[0])
        await timer.handle("倒计时十秒")
        wall[0] += 3600
        monotonic[0] += 2
        assert "8秒" in await timer.handle("倒计时还剩多久")
        await timer.close()
    asyncio.run(run())


def test_clock_reminder_uses_next_occurrence_and_restores_it(tmp_path):
    async def run():
        path = tmp_path / "countdown.json"
        now = datetime.fromisoformat("2026-11-29T21:44:05.451+08:00").timestamp()
        tomorrow = datetime.fromisoformat("2026-11-30T10:00:00+08:00").timestamp()
        timer = CountdownService(path, now=lambda: now)
        assert await timer.execute("reminder.set", clock=AlarmTime(10, 0), subject="喝水") == "已设置提醒，明天10点整提醒你喝水。"
        assert json.loads(path.read_text())["deadline"] == tomorrow
        previous = timer.timer_id
        assert "已经过了" in await timer.execute("reminder.set", clock=AlarmTime(10, 0, 0), subject="喝水")
        assert timer.timer_id == previous
        await timer.close()

        restored = CountdownService(path, now=lambda: now)
        await restored.start()
        assert await restored.execute("query") == "提醒设在明天10点整，提醒你喝水。"
        assert await restored.execute("cancel") == "已取消提醒。"
        assert json.loads(path.read_text())["deadline"] is None
        await restored.close()
    asyncio.run(run())


def test_clock_reminder_and_countdown_share_one_slot(tmp_path):
    async def run():
        now = datetime.fromisoformat("2026-11-29T09:55:00+08:00").timestamp()
        timer = CountdownService(tmp_path / "countdown.json", now=lambda: now)
        await timer.execute("start", 120)
        assert await timer.execute("reminder.set", clock=AlarmTime(10, 0), subject="喝水") == (
            "已替换之前的倒计时，已设置提醒，今天10点整提醒你喝水。"
        )
        assert timer.deadline == now + 300
        assert "已替换之前的提醒" in await timer.execute("start", 60)
        await timer.close()
    asyncio.run(run())


def test_legacy_clock_reminder_preserves_its_subject(tmp_path):
    async def run():
        path = tmp_path / "countdown.json"
        path.write_text(json.dumps({"id": "alarm", "deadline": 100, "subject": "喝水", "alarm": True}))
        announce = AsyncMock(return_value=True)
        timer = CountdownService(path, now=lambda: 100, announce=announce)
        await timer.start()
        await asyncio.wait_for(timer._task, timeout=0.5)
        announce.assert_awaited_once_with("喝水")
        assert json.loads(path.read_text())["deadline"] is None
        await timer.close()
    asyncio.run(run())


def test_delivery_state_write_failure_is_retried_without_replaying(tmp_path):
    async def run():
        state = tmp_path / "countdown.json"
        state.write_text(json.dumps({"id": "abc", "deadline": 50.0}))
        calls = []

        async def announce(subject):
            calls.append(1)
            return True

        timer = CountdownService(state, now=lambda: 100.0, announce=announce, retry_seconds=0.01)
        original_save = timer._save
        attempts = []

        def flaky_save():
            attempts.append(1)
            if len(attempts) == 1:
                raise OSError("disk temporarily unavailable")
            original_save()

        timer._save = flaky_save
        await timer.start()
        await asyncio.sleep(0.1)
        assert len(calls) == 1
        assert len(attempts) >= 2
        assert json.loads(state.read_text())["deadline"] is None
        await timer.close()
    asyncio.run(run())


def test_failed_state_write_preserves_existing_timer(tmp_path):
    async def run():
        timer = CountdownService(tmp_path / "countdown.json", now=lambda: 100.0)
        await timer.handle("倒计时五分钟")
        prior_id, prior_deadline = timer.timer_id, timer.deadline
        original = timer._save

        def fail_save():
            raise OSError("disk unavailable")

        timer._save = fail_save
        for command in ("倒计时十秒", "取消倒计时"):
            try:
                await timer.handle(command)
            except OSError:
                pass
            else:
                raise AssertionError("write failure was ignored")
            assert timer.timer_id == prior_id
            assert timer.deadline == prior_deadline
        timer._save = original
        await timer.close()
    asyncio.run(run())


def test_replacement_and_cancel_survive_restart(tmp_path):
    async def run():
        state = tmp_path / "countdown.json"
        timer = CountdownService(state, now=lambda: 100.0)
        assert "5分钟" in await timer.handle("倒计时五分钟")
        assert "替换" in await timer.handle("倒计时十秒")
        assert json.loads(state.read_text())["deadline"] == 110.0
        restored = CountdownService(state, now=lambda: 101.0)
        await restored.start()
        assert "9秒" in await restored.handle("倒计时还剩多久")
        assert "取消" in await restored.handle("取消倒计时")
        assert "没有" in await restored.handle("倒计时还剩多久")
        await restored.close()
        await timer.close()
    asyncio.run(run())


def test_overdue_timer_retries_until_delivery_then_clears(tmp_path):
    async def run():
        state = tmp_path / "countdown.json"
        state.write_text(json.dumps({"id": "abc", "deadline": 50.0}))
        calls = []

        async def announce(subject):
            calls.append(1)
            return len(calls) > 1

        timer = CountdownService(state, now=lambda: 100.0, announce=announce, retry_seconds=0.01)
        await timer.start()
        await asyncio.sleep(0.1)
        assert len(calls) == 2
        assert json.loads(state.read_text())["deadline"] is None
        await timer.close()
    asyncio.run(run())


def test_replacing_or_cancelling_prevents_old_timer_firing(tmp_path):
    async def run():
        calls = []

        async def announce(subject):
            calls.append("alarm")
            return True

        timer = CountdownService(tmp_path / "countdown.json", announce=announce)
        await timer.handle("倒计时一秒")
        await timer.handle("倒计时十秒")
        await asyncio.sleep(1.1)
        assert calls == []
        await timer.handle("取消倒计时")
        await asyncio.sleep(0.05)
        assert calls == []
        await timer.close()
    asyncio.run(run())


def test_subject_survives_restart_and_replacement_failure(tmp_path):
    async def run():
        path = tmp_path / "countdown.json"
        timer = CountdownService(path, now=lambda: 100.0)
        assert "关火" in await timer.handle("五分钟后提醒我关火")
        assert json.loads(path.read_text())["subject"] == "关火"
        restored = CountdownService(path, now=lambda: 101.0)
        await restored.start()
        assert "关火" in await restored.handle("查询倒计时")
        original_save = restored._save
        restored._save = lambda: (_ for _ in ()).throw(OSError("disk"))
        for command in ("十秒后提醒我喝水", "取消倒计时"):
            try:
                await restored.handle(command)
            except OSError:
                pass
            assert restored.subject == "关火"
        restored._save = original_save
        assert "替换" in await restored.handle("十秒后提醒我喝水")
        assert restored.subject == "喝水"
        await restored.handle("取消倒计时")
        assert restored.subject is None
        await timer.close()
        await restored.close()
    asyncio.run(run())


def test_overdue_reminder_uses_saved_subject(tmp_path):
    async def run():
        state = tmp_path / "countdown.json"
        state.write_text(json.dumps({"id": "abc", "deadline": 50, "subject": "关火"}))
        subjects = []
        async def announce(subject):
            subjects.append(subject)
            return True
        timer = CountdownService(state, now=lambda: 100.0, announce=announce)
        await timer.start()
        await asyncio.sleep(0.05)
        assert subjects == ["关火"]
        assert json.loads(state.read_text())["subject"] is None
        await timer.close()
    asyncio.run(run())
