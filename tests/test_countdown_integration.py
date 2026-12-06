import asyncio
from types import SimpleNamespace
from unittest import mock

import pytest

from core.external_conversation import ExternalConversationController


def test_countdown_is_handled_before_exit_and_backend():
    async def run():
        class Controller(ExternalConversationController):
            MANAGER = mock.Mock()

        controller = Controller(initial_notify=False)
        controller._wait_for_speech = mock.AsyncMock(return_value=b"audio")
        controller._stop_recording = mock.AsyncMock()
        controller._play_tts = mock.AsyncMock()
        controller._play_notify = mock.AsyncMock()
        controller._start_recording = mock.AsyncMock()
        controller._wait_for_silence = mock.AsyncMock()
        timer = SimpleNamespace(execute=mock.AsyncMock(return_value="已取消倒计时。"))
        app = SimpleNamespace(countdown=timer)
        with (
            mock.patch("core.external_conversation.get_vad", return_value=object()),
            mock.patch("core.ref.get_app", return_value=app),
            mock.patch("core.services.audio.asr.ASRService.asr", return_value="停止倒计时"),
        ):
            result = await controller._run_one_turn_with_local_asr()
        assert result == "local_done"
        timer.execute.assert_awaited_once_with("cancel", None, None)
        controller._play_tts.assert_awaited_once_with("已取消倒计时。")
        controller.backend._send_and_track.assert_not_called()
        controller._play_notify.assert_not_awaited()
        controller._start_recording.assert_awaited_once()
        controller._wait_for_silence.assert_not_awaited()
    asyncio.run(run())


@pytest.mark.parametrize("command", ["倒计时五分钟", "倒计时还剩多久", "取消倒计时"])
@pytest.mark.parametrize("native", [False, True])
def test_countdown_result_ends_conversation(command, native):
    async def run():
        class Controller(ExternalConversationController):
            MANAGER = mock.Mock()

        controller = Controller(initial_notify=False)
        controller.active = True
        controller.uses_xiaoai_asr = mock.Mock(return_value=native)
        controller._wait_for_speech = mock.AsyncMock(return_value=b"audio")
        controller._wait_for_xiaoai_asr_text = mock.AsyncMock(return_value=command)
        controller._stop_recording = mock.AsyncMock()
        controller._play_tts = mock.AsyncMock()
        controller._play_notify = mock.AsyncMock()
        controller._start_recording = mock.AsyncMock()
        controller._wait_for_silence = mock.AsyncMock()
        controller._stop_xiaoai_native_listening = mock.AsyncMock()
        controller._call_after_wakeup = mock.AsyncMock()
        timer = SimpleNamespace(execute=mock.AsyncMock(side_effect=["已处理倒计时。", AssertionError("unexpected next turn")]))
        with (
            mock.patch("core.external_conversation.get_vad", return_value=object()),
            mock.patch("core.ref.get_app", return_value=SimpleNamespace(countdown=timer)),
            mock.patch("core.services.audio.asr.ASRService.asr", return_value=command),
        ):
            await asyncio.wait_for(controller._conversation_loop(), timeout=0.2)
        timer.execute.assert_awaited_once()
        controller._play_tts.assert_awaited_once_with("已处理倒计时。")
        controller._play_notify.assert_not_awaited()
        controller._start_recording.assert_awaited_once()
        controller._wait_for_silence.assert_not_awaited()
        controller._call_after_wakeup.assert_not_awaited()
        if native:
            controller._stop_xiaoai_native_listening.assert_awaited_once()
        else:
            controller._stop_xiaoai_native_listening.assert_not_awaited()
    asyncio.run(run())


def test_alarm_interrupts_active_conversation_before_playing():
    async def run():
        from core.app import MainApp
        from core.wakeup_session import EventManager

        speaker = SimpleNamespace(play=mock.AsyncMock(return_value=True), run_shell=mock.AsyncMock(return_value=SimpleNamespace(exit_code=0)))
        order = []
        speaker.play.side_effect = lambda **kwargs: order.append("announce") or True

        async def reset():
            order.append("interrupt")

        with (
            mock.patch("core.ref.get_speaker", return_value=speaker),
            mock.patch.object(EventManager, "reset_all_sessions", side_effect=reset),
        ):
            assert await MainApp._announce_countdown(object()) is True
        assert order == ["interrupt", "announce"]
        assert speaker.play.await_args.kwargs["blocking"] is True
    asyncio.run(run())


def test_alarm_speaks_subject():
    async def run():
        from core.app import MainApp
        from core.wakeup_session import EventManager
        speaker = SimpleNamespace(play=mock.AsyncMock(return_value=True), run_shell=mock.AsyncMock(return_value=SimpleNamespace(exit_code=0)))
        with (mock.patch("core.ref.get_speaker", return_value=speaker), mock.patch.object(EventManager, "reset_all_sessions", new_callable=mock.AsyncMock)):
            assert await MainApp._announce_countdown(object(), "关火")
        speaker.play.assert_awaited_once_with(text="时间到了，提醒你关火。", blocking=True)
    asyncio.run(run())


def test_storage_failure_is_spoken_without_sending_to_backend():
    async def run():
        class Controller(ExternalConversationController):
            MANAGER = mock.Mock()

        controller = Controller(initial_notify=False)
        controller._stop_recording = mock.AsyncMock()
        controller._play_tts = mock.AsyncMock()
        controller._play_notify = mock.AsyncMock()
        controller._start_recording = mock.AsyncMock()
        app = SimpleNamespace(countdown=SimpleNamespace(execute=mock.AsyncMock(side_effect=OSError("disk"))))
        with mock.patch("core.ref.get_app", return_value=app):
            assert await controller._handle_local_countdown("倒计时五分钟", None)
        assert "失败" in controller._play_tts.await_args.args[0]
        controller.backend._send_and_track.assert_not_called()
        controller._play_notify.assert_not_awaited()
        controller._start_recording.assert_awaited_once()
    asyncio.run(run())


def test_cancelling_alarm_stops_remote_playback_before_releasing_handoff():
    async def run():
        from core.app import MainApp
        from core.wakeup_session import EventManager

        playing = asyncio.Event()

        async def play(**_kwargs):
            playing.set()
            await asyncio.Future()

        speaker = SimpleNamespace(play=mock.AsyncMock(side_effect=play), stop_device_audio=mock.AsyncMock(), run_shell=mock.AsyncMock(return_value=SimpleNamespace(exit_code=0)))
        with (
            mock.patch("core.ref.get_speaker", return_value=speaker),
            mock.patch.object(EventManager, "reset_all_sessions", new_callable=mock.AsyncMock),
        ):
            task = asyncio.create_task(MainApp._announce_countdown(object()))
            await playing.wait()
            assert EventManager._transition_lock.locked()
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        speaker.stop_device_audio.assert_awaited_once()
        assert not EventManager._transition_lock.locked()
    asyncio.run(run())


def test_uncertain_tts_dispatch_is_not_retried():
    async def run():
        from core.app import MainApp
        from core.wakeup_session import EventManager

        speaker = SimpleNamespace(
            run_shell=mock.AsyncMock(return_value=SimpleNamespace(exit_code=0)),
            play=mock.AsyncMock(return_value=False),
        )
        with (
            mock.patch("core.ref.get_speaker", return_value=speaker),
            mock.patch.object(EventManager, "reset_all_sessions", new_callable=mock.AsyncMock),
        ):
            assert await MainApp._announce_countdown(object()) is True
        speaker.play.assert_awaited_once()
        assert speaker.play.await_args.kwargs["blocking"] is True
    asyncio.run(run())


def test_offline_speaker_does_not_consume_pending_reminder():
    async def run():
        from core.app import MainApp

        speaker = SimpleNamespace(
            run_shell=mock.AsyncMock(return_value=SimpleNamespace(exit_code=-1)),
            play=mock.AsyncMock(),
        )
        with mock.patch("core.ref.get_speaker", return_value=speaker):
            assert await MainApp._announce_countdown(object()) is False
        speaker.play.assert_not_awaited()
    asyncio.run(run())
