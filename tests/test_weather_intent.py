import asyncio
from collections import OrderedDict
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from core.external_conversation import ExternalConversationController
from core.services.intent_router import IntentRouter
from core.services import weather
from core.services.weather import _get_json, query_weather


@pytest.mark.parametrize(
    ("text", "arguments"),
    [
        ("现在天气怎么样？", (None, None, False)),
        ("今天天气怎么样", (None, 0, False)),
        ("查一下广州明天的天气", ("广州", 1, False)),
        ("北京后天天气怎么样", ("北京", 2, False)),
        ("明天会下雨吗", (None, 1, True)),
        ("帮我查一下现在哪里有雨", None),
        ("为什么北京会下雨", None),
        ("十秒后提醒我看天气", None),
        ("给妈妈发电子邮件问她天气如何", None),
        ("广州明天下午出门要不要带伞", ("广州", weather.DayPart(1, "明天下午", 12, 18), True)),
        ("上海明晚的天气怎么样", ("上海", weather.DayPart(1, "明天晚上", 18, 24), False)),
        ("今晚下雨吗", (None, weather.DayPart(0, "今天晚上", 18, 24), True)),
        ("上午外面冷吗", (None, weather.DayPart(0, "今天上午", 6, 12), False)),
        ("广州明天早上冷吗", ("广州", weather.DayPart(1, "明天上午", 6, 12), False)),
        ("广州的天气有雨吗", ("广州", 0, True)),
        ("明天中午会下雪吗", (None, weather.DayPart(1, "明天中午", 11, 14), True)),
        ("这周冷不冷", (None, weather.ForecastWeek.CURRENT, False)),
        ("这一周冷不冷", (None, weather.ForecastWeek.CURRENT, False)),
        ("这周的天气冷不冷", (None, weather.ForecastWeek.CURRENT, False)),
        ("下周冷不冷", (None, weather.ForecastWeek.NEXT, False)),
        ("下一周冷不冷", (None, weather.ForecastWeek.NEXT, False)),
        ("广州下一周冷不冷", ("广州", weather.ForecastWeek.NEXT, False)),
        ("广州下周冷不冷", ("广州", weather.ForecastWeek.NEXT, False)),
        ("下个星期上海会下雨吗", ("上海", weather.ForecastWeek.NEXT, True)),
        ("下周一冷不冷", None),
        ("杭州未来7天的天气", ("杭州", weather.ForecastWeek.ROLLING, False)),
        ("一周冷不冷", (None, weather.ForecastWeek.ROLLING, False)),
        ("今天我该带把伞吗", (None, 0, True)),
        ("我准备带伞", None),
        ("广州不需要带伞吗", None),
        ("用烤箱烤土豆温度是多少", None),
        ("如果明天下午下雨", None),
        ("我朋友冷吗", None),
        ("本周六北京的天气", None),
    ],
)
def test_weather_match(text, arguments):
    result = IntentRouter.match(text, ["退出"])
    if arguments is None:
        assert result.intent != "weather.query"
    else:
        assert (result.intent, result.arguments) == ("weather.query", arguments)


def test_weather_uses_configured_city_and_formats_forecast(monkeypatch):
    monkeypatch.setenv("QWEATHER_DEFAULT_CITY", "广州")
    monkeypatch.setenv("QWEATHER_API_HOST", "sample.test.qweatherapi.com")
    monkeypatch.setenv("QWEATHER_API_KEY", "fake-test-key")
    day = {
        "daytime": {"condition": {"text": "小雨"}, "precipitation": {"probability": 0.4}},
        "nighttime": {"condition": {"text": "阴"}, "precipitation": {"probability": 0}},
        "temperatureMin": {"value": 17.1},
        "temperatureMax": {"value": 22.9},
    }
    with patch(
        "core.services.weather._get_json",
        new=AsyncMock(side_effect=[
            {"code": "200", "location": [{"name": "广州", "lat": "23.126", "lon": "113.264"}]},
            {"days": [{}, day]},
        ]),
    ) as get_json:
        result = asyncio.run(query_weather(None, 1, True))
    assert result == "广州明天白天小雨，夜间阴，17到23摄氏度，白天降水概率百分之40，夜间降水概率百分之0。数据来自和风天气。"
    assert get_json.await_args_list[0].kwargs["location"] == "广州"
    assert get_json.await_args_list[1].args[1].endswith("/weather/v1/daily/23.13/113.26")


@pytest.mark.parametrize(
    ("temperature", "expected"),
    [
        (-0.2, "会低于0摄氏度，预计最低零下0.2摄氏度"),
        (0, "不会低于0摄氏度，预计最低0摄氏度"),
        (0.4, "不会低于0摄氏度，预计最低0.4摄氏度"),
    ],
)
def test_below_freezing_uses_unrounded_daily_minimum(monkeypatch, temperature, expected):
    monkeypatch.setattr(weather, "_places", OrderedDict())
    monkeypatch.setattr(weather, "_weather", OrderedDict())
    monkeypatch.setenv("QWEATHER_DEFAULT_CITY", "广州")
    monkeypatch.setenv("QWEATHER_API_HOST", "temperature-test.qweatherapi.com")
    monkeypatch.setenv("QWEATHER_API_KEY", "fake-test-key")
    provider = AsyncMock(side_effect=[
        {"code": "200", "location": [{"name": "广州", "lat": "23.13", "lon": "113.26"}]},
        {"days": [{"temperatureMin": {"value": 12}}, {"temperatureMin": {"value": temperature}}]},
    ])
    with patch.object(weather, "_get_json", provider):
        result = asyncio.run(query_weather(None, 1, False, 0))
    assert result == f"广州明天{expected}。数据来自和风天气。"


def test_weather_query_uses_local_playback_without_countdown():
    class Controller(ExternalConversationController):
        MANAGER = SimpleNamespace()

    controller = Controller(initial_notify=False)
    controller._play_tts = AsyncMock()
    controller._stop_recording = AsyncMock()
    controller._start_recording = AsyncMock()
    with (
        patch("core.ref.get_app", return_value=SimpleNamespace()),
        patch("core.services.intent_router.query_weather", new=AsyncMock(return_value="广州现在晴。")) as query,
    ):
        assert asyncio.run(controller._route_local_intent("广州现在天气")) == "local_done"
    query.assert_awaited_once_with("广州", None, False)
    controller._play_tts.assert_awaited_once_with("广州现在晴。")


def test_missing_weather_config_does_not_make_request(monkeypatch):
    monkeypatch.delenv("QWEATHER_API_KEY", raising=False)
    with patch("core.services.weather._get_json", new_callable=AsyncMock) as get_json:
        assert asyncio.run(query_weather("广州", None, False)) == "和风天气还没有配置好。"
    get_json.assert_not_called()


def test_weather_does_not_use_a_fuzzy_city_match(monkeypatch):
    monkeypatch.setenv("QWEATHER_API_HOST", "sample.test.qweatherapi.com")
    monkeypatch.setenv("QWEATHER_API_KEY", "fake-test-key")
    with patch(
        "core.services.weather._get_json",
        new=AsyncMock(return_value={"code": "200", "location": [{"name": "广州市"}]}),
    ) as get_json:
        assert "没有找到" in asyncio.run(query_weather("广洲", None, False))
    assert get_json.await_count == 1


def test_weather_retries_one_transient_timeout():
    response = SimpleNamespace(status=200, json=AsyncMock(return_value={"code": "200"}))
    request = MagicMock()
    request.__aenter__.side_effect = [TimeoutError(), response]
    session = SimpleNamespace(get=MagicMock(return_value=request))
    assert asyncio.run(_get_json(session, "https://sample.qweatherapi.com/test")) == {"code": "200"}
    assert session.get.call_count == 2


def test_three_day_forecast_reuses_weather_and_city_lookup(monkeypatch):
    monkeypatch.setenv("QWEATHER_API_HOST", "cache-test.qweatherapi.com")
    monkeypatch.setenv("QWEATHER_API_KEY", "fake-test-key")
    forecast = {
        "daytime": {"condition": {"text": "晴"}, "precipitation": {"probability": 0}},
        "nighttime": {"condition": {"text": "晴"}},
        "temperatureMin": {"value": 12},
        "temperatureMax": {"value": 20},
    }
    with patch("core.services.weather._get_json", new=AsyncMock(side_effect=[
        {"code": "200", "location": [
            {"name": "西安", "lat": "34.26", "lon": "108.94", "tz": "Asia/Shanghai"},
        ]},
        {"days": [forecast] * 3},
        {"condition": {"text": "晴"}, "temperature": {"value": 16}},
        {"condition": {"text": "晴"}, "temperature": {"value": 17}},
    ])) as get_json:
        assert "今天晴" in asyncio.run(query_weather("西安", 0, False))
        assert "后天晴" in asyncio.run(query_weather("西安市", 2, True))
        assert "16摄氏度" in asyncio.run(query_weather("西安", None, False))
        assert "16摄氏度" in asyncio.run(query_weather("西安", None, False))
        assert "17摄氏度" in asyncio.run(query_weather("西安", None, False, refresh=True))
        assert "17摄氏度" in asyncio.run(query_weather("西安", None, False))
    assert get_json.await_count == 4
    assert get_json.await_args_list[1].kwargs["days"] == 7


def _freeze_clock(monkeypatch, local_timestamp):
    clock = datetime.fromisoformat(local_timestamp)

    class FixedDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return clock.astimezone(tz)

    monkeypatch.setattr(weather, "datetime", FixedDateTime)


def test_week_forecast_uses_local_date_and_shares_daily_cache(monkeypatch):
    _freeze_clock(monkeypatch, "2026-11-26T14:30+08:00")
    monkeypatch.setenv("QWEATHER_API_HOST", "week-test.qweatherapi.com")
    monkeypatch.setenv("QWEATHER_API_KEY", "fake-test-key")
    location = {"code": "200", "location": [{"name": "广州", "lat": 23.13, "lon": 113.26, "tz": "Asia/Shanghai"}]}
    day = {
        "daytime": {"condition": {"text": "阴"}, "precipitation": {"probability": 0.2}},
        "nighttime": {"condition": {"text": "多云"}},
        "temperatureMin": {"value": 13},
        "temperatureMax": {"value": 20},
    }
    days = [
        {
            **day,
            "forecastStartTime": f"2026-11-{day_number:02d}T06:00:00+08:00",
            "temperatureMin": {"value": 13 if index < 4 else 8},
        }
        for index, day_number in enumerate((26, 27, 28, 29, 30))
    ] + [
        {**day, "forecastStartTime": f"2026-12-{day_number:02d}T06:00:00+08:00", "temperatureMin": {"value": 8}}
        for day_number in (1, 2)
    ]
    provider = AsyncMock(side_effect=[location, {"days": days}])
    with patch.object(weather, "_get_json", provider):
        remaining = asyncio.run(query_weather("广州", weather.ForecastWeek.CURRENT, True))
        rolling = asyncio.run(query_weather("广州", weather.ForecastWeek.ROLLING, False))
        tomorrow = asyncio.run(query_weather("广州", 1, False))
    assert "本周从今天起的4天" in remaining
    assert "最低13、最高20摄氏度" in remaining
    assert "最高降水概率百分之20" in remaining
    assert "未来七天" in rolling and "最低8、最高20摄氏度" in rolling
    assert "广州明天白天阴，夜间多云" in tomorrow
    assert provider.await_count == 2
    assert provider.await_args.kwargs["days"] == 7


@pytest.mark.parametrize(
    ("local_timestamp", "wanted_days", "expected_label", "first_next_week_offset"),
    [
        ("2026-11-29T14:30+08:00", 8, "广州下周，", 1),
        ("2026-11-30T14:30+08:00", 10, "广州下周目前可查到12月9日，", 7),
    ],
)
def test_next_week_expands_daily_cache_and_uses_next_monday(monkeypatch, local_timestamp, wanted_days, expected_label,
                                                          first_next_week_offset):
    _freeze_clock(monkeypatch, local_timestamp)
    monkeypatch.setenv("QWEATHER_API_HOST", f"next-week-{wanted_days}.qweatherapi.com")
    monkeypatch.setenv("QWEATHER_API_KEY", "fake-test-key")
    location = {"code": "200", "location": [{"name": "广州", "lat": 23.13, "lon": 113.26, "tz": "Asia/Shanghai"}]}
    clock = datetime.fromisoformat(local_timestamp).replace(hour=6, minute=0)
    days = [
        {
            "forecastStartTime": (clock + timedelta(days=i)).astimezone(weather.ZoneInfo("UTC")).isoformat(),
            "daytime": {"condition": {"text": "阴"}},
            "nighttime": {"condition": {"text": "阴"}},
            "temperatureMin": {"value": 13 if i >= first_next_week_offset else 2},
            "temperatureMax": {"value": 23 if i >= first_next_week_offset else 4},
        }
        for i in range(wanted_days)
    ]
    provider = AsyncMock(side_effect=[location, {"days": days[:7]}, {"days": days}])
    with patch.object(weather, "_get_json", provider):
        assert "今天阴" in asyncio.run(query_weather("广州", 0, False))
        result = asyncio.run(query_weather("广州", weather.ForecastWeek.NEXT, False))
        assert result.startswith(expected_label)
        assert "最低13、最高23摄氏度" in result
        assert result == asyncio.run(query_weather("广州", weather.ForecastWeek.NEXT, False))
    assert provider.await_count == 3
    assert provider.await_args.kwargs["days"] == wanted_days


def test_hourly_forecast_uses_requested_period_and_reuses_cache(monkeypatch):
    _freeze_clock(monkeypatch, "2026-11-26T19:30+08:00")
    monkeypatch.setenv("QWEATHER_API_HOST", "hour-test.qweatherapi.com")
    monkeypatch.setenv("QWEATHER_API_KEY", "fake-test-key")
    location = {"code": "200", "location": [{"name": "广州", "lat": 23.13, "lon": 113.26, "tz": "Asia/Shanghai"}]}
    cloud = {"condition": {"text": "阴"}, "temperature": {"value": 19}, "precipitation": {"probability": 0.4}}
    rain = {"condition": {"text": "小雨"}, "temperature": {"value": 22}, "precipitation": {"probability": 0.75}}
    points = [
        {"forecastTime": f"2026-11-26T{hour:02d}:00Z", **cloud} for hour in range(12, 16)
    ] + [
        {"forecastTime": f"2026-11-27T{hour:02d}:00Z", **rain} for hour in range(4, 11)
    ]
    provider = AsyncMock(side_effect=[location, {"hours": points}])
    with patch.object(weather, "_get_json", provider):
        tonight = asyncio.run(query_weather("广州", weather.DayPart(0, "今天晚上", 18, 24), True))
        tomorrow = asyncio.run(query_weather("广州", weather.DayPart(1, "明天下午", 12, 18), True))
        past = asyncio.run(query_weather("广州", weather.DayPart(0, "今天上午", 6, 12), False))
    assert "广州今天晚上，预计阴，19摄氏度，最高降水概率百分之40" in tonight
    assert "广州明天下午，预计小雨，22摄氏度，最高降水概率百分之75" in tomorrow
    assert "这个时段已经过去了" in past
    assert provider.await_count == 2
    assert provider.await_args.args[1].endswith("/weather/v1/hourly/23.13/113.26")
    assert provider.await_args.kwargs["hours"] == 72


def test_weather_prefetch_runs_at_each_beijing_hour(monkeypatch):
    monkeypatch.setenv("QWEATHER_DEFAULT_CITY", "西安")
    clock = datetime.fromisoformat("2026-11-29T05:59:50+08:00")
    hits = []

    async def advance(seconds):
        nonlocal clock
        clock += timedelta(seconds=seconds)

    async def prefetch(*, refresh=False):
        hits.append((clock.isoformat(timespec="minutes"), refresh))
        if len(hits) == 6:
            raise asyncio.CancelledError

    with (
        patch.object(weather, "datetime", SimpleNamespace(now=lambda tz: clock.astimezone(tz))),
        patch.object(weather.asyncio, "sleep", new=advance),
        patch.object(weather, "warm_default_weather", new=prefetch),
        pytest.raises(asyncio.CancelledError),
    ):
        asyncio.run(weather.run_weather_prefetch())

    assert hits == [
        ("2026-11-29T05:59+08:00", False),
        ("2026-11-29T06:00+08:00", True),
        ("2026-11-29T07:00+08:00", True),
        ("2026-11-29T08:00+08:00", True),
        ("2026-11-29T09:00+08:00", True),
        ("2026-11-30T06:00+08:00", True),
    ]
