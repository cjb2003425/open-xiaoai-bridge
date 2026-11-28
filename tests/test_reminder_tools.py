import asyncio
from types import SimpleNamespace
from unittest import mock

from core.openai import OpenAIManager
from core.openai_conversation import OpenAIConversationController


def response(content=None, calls=None):
    return {"choices": [{"message": {"content": content, "tool_calls": calls or []}}]}


def call(name, arguments):
    return {"type": "function", "function": {"name": name, "arguments": arguments}}


def test_voice_request_single_call_and_normal_history():
    async def run():
        create = mock.AsyncMock(return_value=response(content="你好"))
        client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
        with mock.patch.object(OpenAIManager, "_ensure_client", new=mock.AsyncMock(return_value=client)), mock.patch.object(OpenAIManager, "_sessions", {}):
            result = await OpenAIManager.request_voice_response("你好")
            assert result == {"kind": "chat", "text": "你好"}
            assert create.await_count == 1
            assert len(create.await_args.kwargs["tools"]) == 3
            assert OpenAIManager._sessions[OpenAIManager._session_key][-1]["content"] == "你好"
    asyncio.run(run())


def test_voice_request_rejects_ambiguous_tools():
    async def run():
        for calls in ([call("set_reminder", '{"seconds":60}')], [call("unknown", "{}")], [call("query_reminder", "{}"), call("cancel_reminder", "{}")], [call("set_reminder", "{")], [call("cancel_reminder", '{"extra":1}')]):
            create = mock.AsyncMock(return_value=response(calls=calls))
            client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
            with mock.patch.object(OpenAIManager, "_ensure_client", new=mock.AsyncMock(return_value=client)), mock.patch.object(OpenAIManager, "_sessions", {}):
                result = await OpenAIManager.request_voice_response("一段话")
            if calls[0]["function"]["name"] == "set_reminder" and len(calls) == 1 and calls[0]["function"]["arguments"] == '{"seconds":60}':
                assert result["kind"] == "tool"
            else:
                assert result["kind"] == "error"
    asyncio.run(run())


def test_tool_controller_executes_once_and_speaks_result():
    async def run():
        controller = OpenAIConversationController(initial_notify=False)
        controller.active = True
        controller._stop_recording = mock.AsyncMock()
        controller._start_recording = mock.AsyncMock()
        controller._play_tts = mock.AsyncMock()
        timer = SimpleNamespace(execute=mock.AsyncMock(return_value="倒计时1分钟开始。"))
        with mock.patch("core.ref.get_app", return_value=SimpleNamespace(countdown=timer)):
            assert await controller._handle_voice_tool({"name": "set_reminder", "arguments": {"seconds": 60}}, "一分钟后提醒我")
        timer.execute.assert_awaited_once_with("start", 60, None)
        controller._play_tts.assert_awaited_once()
    asyncio.run(run())


def test_unverified_tool_parameters_do_not_execute():
    async def run():
        controller = OpenAIConversationController(initial_notify=False)
        controller.active = True
        controller._stop_recording = mock.AsyncMock()
        controller._start_recording = mock.AsyncMock()
        controller._play_tts = mock.AsyncMock()
        timer = SimpleNamespace(execute=mock.AsyncMock())
        with mock.patch("core.ref.get_app", return_value=SimpleNamespace(countdown=timer)):
            for args, speech in (({"seconds": 600}, "五分钟后提醒我"), ({"seconds": 300}, "五分钟后提醒我关火"), ({"seconds": 300, "subject": "喝水"}, "五分钟后提醒我关火"), ({"seconds": 300}, "设置1.5分钟的提醒"), ({"seconds": 300, "subject": "关火"}, "五分钟后提醒我不要关火"), ({"seconds": 300}, "五分钟有多长")):
                await controller._handle_voice_tool({"name": "set_reminder", "arguments": args}, speech)
            await controller._handle_voice_tool({"name": "cancel_reminder", "arguments": {}}, "别取消提醒")
        timer.execute.assert_not_awaited()
    asyncio.run(run())


def test_cancelled_voice_request_does_not_execute_tool():
    async def run():
        create = mock.AsyncMock(side_effect=asyncio.CancelledError())
        client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
        with mock.patch.object(OpenAIManager, "_ensure_client", new=mock.AsyncMock(return_value=client)):
            try:
                await OpenAIManager.request_voice_response("提醒我")
            except asyncio.CancelledError:
                return
            raise AssertionError("cancellation swallowed")
    asyncio.run(run())


def test_stopped_controller_ignores_late_tool():
    async def run():
        controller = OpenAIConversationController(initial_notify=False)
        controller.active = False
        timer = SimpleNamespace(execute=mock.AsyncMock())
        with mock.patch("core.ref.get_app", return_value=SimpleNamespace(countdown=timer)):
            assert not await controller._handle_voice_tool({"name": "cancel_reminder", "arguments": {}}, "取消提醒")
        timer.execute.assert_not_awaited()
    asyncio.run(run())
