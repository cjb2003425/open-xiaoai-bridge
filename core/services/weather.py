"""QWeather queries for the local voice intent."""

import asyncio
import math
import re
import time
from collections import OrderedDict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from enum import Enum
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import aiohttp

from core.utils.base import get_env
from core.utils.logger import logger

_DAY = {"今天": 0, "明天": 1, "后天": 2, "现在": None, "当前": None, "目前": None}
_LOCAL_PLACE = ("这里", "当地", "本地", "这儿", "外面", "外头", "我这儿", "我这边", "我这地方")
_UMBRELLA = (
    r"(?:出门)?(?:(?:要不要带|需不需要带|用不用带|带不带)(?:一?[把个])?(?:雨)?伞|"
    r"(?:我该带|我需要带|我应该带|要带|该带)(?:一?[把个])?(?:雨)?伞吗)"
)
_TEMPERATURE = r"气温(?:是多少|多少度?|怎么样|几度)?|冷不冷|冷吗|热不热|热吗|(?:有)?多[冷热]"
_BELOW_FREEZING = re.compile(
    r"(?:的?(?:最低)?(?:气温|温度))?(?:会不会|会否|是否会?|会)?"
    r"(?:(?:下降到|降到|跌到)(?:(?:零|0)度以下|零下(?:以下)?)|"
    r"(?:低于|低过)(?:零|0)度|到零下)(?:吗|么|呢|吧|啊)?$"
)
_QUERY = re.compile(
    r"(?:请问)?"
    r"(?:我想知道|我想问一下|想知道|(?:请|帮我|给我)*(?:查一下|查询|查查|查|看看|看一下|告诉我))?"
    r"(?P<place>[0-9\u3400-\u9fff]{0,16}?)"
    rf"(?:的)?(?P<topic>(?:天气(?:预报|情况|报告)?|(?:气象)?预报)(?:怎么样|如何|咋样|啥样|啥情况|什么情况|好不好|好吗)?|"
    rf"(?:的?天气)?(?:{_TEMPERATURE})|(?:会不会|会|有没有|有|在)?下[雨雪]|(?:的?天气)?(?:有没有雨|有雨没|有雨吗|是否下雨)|"
    rf"降水概率|降雨概率|{_UMBRELLA})"
    r"(?:吗|呢|吧|啊|呀)?"
)
_HOST = re.compile(r"[a-z0-9-]+(?:\.[a-z0-9-]+)*\.qweatherapi\.com")
_CURRENT_TTL = 3 * 60
_FORECAST_TTL = 20 * 60
_MAX_DAILY_DAYS = 10
_PREFETCH_HOURS = (6, 7, 8, 9)
_PREFETCH_TIMEZONE = ZoneInfo("Asia/Shanghai")
_PAST_PERIOD = "这个时段已经过去了，可以问今天晚些时候或明天的天气。"


@dataclass(frozen=True)
class DayPart:
    day: int
    label: str
    first_hour: int
    last_hour: int  # 排除结束小时


class ForecastWeek(Enum):
    CURRENT = "current"
    NEXT = "next"
    ROLLING = "rolling"

    def offsets(self, today: date) -> tuple[int, int]:
        days_until_monday = 7 - today.weekday()
        if self is ForecastWeek.NEXT:
            return days_until_monday, days_until_monday + 7
        return 0, 7 if self is ForecastWeek.ROLLING else days_until_monday


WeatherWhen = int | DayPart | ForecastWeek | None
WeatherCandidate = tuple[str | None, WeatherWhen, bool] | tuple[str | None, int, bool, int]

_DAY_PARTS = {
    f"{day_name}{part}": DayPart(day_index, f"{day_name}{part}", first, last)
    for day_index, day_name in enumerate(("今天", "明天", "后天"))
    for part, first, last in (("上午", 6, 12), ("中午", 11, 14), ("下午", 12, 18), ("晚上", 18, 24))
}
for today, tomorrow, part in (("今早", "明早", "上午"), ("今晚", "明晚", "晚上")):
    _DAY_PARTS[today] = _DAY_PARTS["今天" + part]
    _DAY_PARTS[tomorrow] = _DAY_PARTS["明天" + part]
for part in ("上午", "中午", "下午", "晚上"):
    _DAY_PARTS[part] = _DAY_PARTS["今天" + part]
for name in ("今天", "明天", "后天", ""):
    _DAY_PARTS[name + "早上"] = _DAY_PARTS[(name or "今天") + "上午"]
_WEEKS = {
    **dict.fromkeys(("这周", "这一周", "本周", "这个星期", "这星期", "这礼拜"), ForecastWeek.CURRENT),
    **dict.fromkeys(("下周", "下一周", "下星期", "下个星期", "下礼拜", "下个礼拜"), ForecastWeek.NEXT),
    **dict.fromkeys(("接下来一周", "未来一周", "未来七天", "未来7天", "一周"), ForecastWeek.ROLLING),
}
_TIME_LABELS = {**_DAY_PARTS, **_WEEKS, **_DAY}
_INVALID_PLACE = re.compile(
    r"昨天|前天|今晚|今早|明晚|明早|早上|上午|下午|中午|晚上|凌晨|傍晚|夜里|夜间|晚间|周|星期|礼拜|下个|未来|接下来|"
    r"[0-9]|[零〇一二两三四五六七八九十百廿]+(?:年|月|日|号)|"
    r"为什么|怎么|如何|是否|喜欢|讨论|影响|变化|不要|不需|不必|不想|别|和|还是|以及|"
    r"如果|假如|听说|据说|他说|她说|他问|她问|问我|转告|邮件|然后|朋友|孩子|室内|房间|家里|"
    r"气温|温度|倒计时|定时器|提醒|查询|查一下|告诉我|"
    r"现在|当前|目前|今天|明天|后天"
)


@dataclass(frozen=True)
class _Place:
    name: str
    coordinates: str
    timezone: ZoneInfo | None


_places: OrderedDict[tuple[str, str], tuple[float, _Place]] = OrderedDict()
_weather: OrderedDict[tuple[str, str, str], tuple[float, date | None, dict]] = OrderedDict()


def _remember(cache, key, value):
    cache[key] = value
    cache.move_to_end(key)
    if len(cache) > 64:
        cache.popitem(last=False)


def parse_weather_query(text: str) -> tuple[str | None, WeatherWhen, bool] | None:
    """从完整问句提取城市、预报时段和是否关注降水。"""
    match = _QUERY.fullmatch(text)
    if not match:
        return None
    city = match["place"].removesuffix("的")
    has_place_or_time = bool(city)
    day = None
    for label, offset in _TIME_LABELS.items():
        if city.startswith(label) or city.endswith(label):
            prefixed = city.startswith(label)
            day = offset
            city = city.removeprefix(label).removeprefix("的") if prefixed else city.removesuffix(label)
            if prefixed and isinstance(day, ForecastWeek) and re.match(r"^[一二三四五六日天]", city):
                return None
            break
    city = city.removesuffix("的")
    if city in _LOCAL_PLACE:
        city = ""
    if city and (len(city) < 2 or _INVALID_PLACE.search(city)):
        return None
    topic = match["topic"]
    if topic.startswith("预报") and day is None:
        return None
    if not has_place_or_time and re.fullmatch(r"冷不冷|冷吗|热不热|热吗|(?:有)?多[冷热]", topic):
        return None
    rain = any(word in topic for word in ("雨", "雪", "降水", "伞"))
    if day is None and (
        "预报" in topic or "概率" in topic or "伞" in topic
        or (rain and (topic.startswith(("会", "有", "是否")) or "有雨" in topic))
    ):
        day = 0
    return city or None, day, rain


def parse_weather_candidate(text: str) -> WeatherCandidate | None:
    """将支持的口语天气问句转换为现有天气解析器的格式。"""
    if re.search(r"如果|假如|听说|据说|他说|她说|他问|她问|问我|转告|邮件|并且|或者|但是|然后", text):
        return None
    text = re.sub(r"^(?:我想知道|我想问一下|想知道)", "", text)
    text = re.sub(r"(?:外面|外头)(?=(?:现在|当前|目前)(?:气温|多少|几度))", "", text)
    freezing = _BELOW_FREEZING.search(text)
    if freezing is not None:
        if re.search(r"(?<!会)不会|不要|不想|没有", text):
            return None
        scope = parse_weather_query(text[:freezing.start()] + "气温")
        if scope is not None and type(scope[1]) is int:
            return scope[0], scope[1], False, 0
        return None
    outdoors = r"(?:外面|外头|外边|户外|室外)的?"
    variants = {
        r"天气(?:咋样|怎么样[啊呀]|如何[啊呀])": "天气怎么样",
        r"(?:的?天气)?(?:有没有雨|有雨没|有雨吗|是否下雨)": "会下雨吗",
        r"(?:出门)?(?:要不要带|需不需要带|用不用带|带不带)(?:雨)?伞": "会下雨吗",
        r"(?:出门|出去)?(?:有必要|要不要|需不需要|用不用|该不该)(?:拿|带|备)(?:一?[把个])?(?:雨)?伞(?:吗|呢)?": "会下雨吗",
        r"(?:(?:外面|外头)的?)?(?:气温是?(?:多少(?:摄氏)?度?|几度)|多少(?:摄氏)?度|几度)": "气温多少",
        rf"{outdoors}(?:气温|温度)(?:是|有)?(?:多少(?:摄氏度|度)?|几度)(?:吗|啊|呢)?": "气温多少",
        rf"(?:{outdoors})?(?:的?(?:天气|气温))?(?:(?:会不会|会否|是不是)(?:有点|挺|比较|特别|太|很)?[冷热凉](?:一点|一些)?|凉不凉)(?:吗|啊|呀|呢)?": "气温多少",
        rf"(?:{outdoors})?(?:天气)?(?:(?:会不会|会否|是不是)(?:是)?(?:晴天|多云|阴天)|(?:是(?:个)?)?(?:晴天|多云|阴天)(?:吗|对吗))": "天气怎么样",
        r"(?:的?天气(?:预报)?)?(?:是(?:个)?下雨天吗|(?:是)?要下[雨雪](?:了)?吗|有雨雪吗)": "会下雨吗",
        r"(?:降水|降雨)概率(?:有)?(?:多高|多大|是多少)(?:吗|啊|呢)?": "降水概率",
        r"天气(?:状况|状态|情况)?(?:具体|大概|到底|看起来|该会|会变|该)?(?:是)?(?:什么情况|怎么样|怎样|咋样|啥样(?:子)?)(?:啊|呢|呀)?": "天气怎么样",
        r"天气(?:状况|状态)(?:啊|呢|呀)?": "天气怎么样",
        rf"{outdoors}天(?:怎么样|怎样|咋样)(?:啊|呢|呀)?": "天气怎么样",
        r"(?:啥天气|啥天儿)(?:啊|呢|呀)?": "天气怎么样",
    }
    for pattern, replacement in variants.items():
        rewritten, changed = re.subn(rf"{pattern}$", replacement, text)
        if changed:
            return parse_weather_query(rewritten)
    return None


class WeatherUnavailable(Exception):
    """The provider could not supply the requested data."""


class _CityLookupError(Exception):
    """A city name could not be resolved unambiguously."""


async def _get_json(session: aiohttp.ClientSession, url: str, **params) -> dict:
    for attempt in range(2):
        try:
            async with asyncio.timeout(14):
                async with session.get(url, params=params, allow_redirects=False) as response:
                    if response.status != 200:
                        raise WeatherUnavailable
                    data = await response.json()
                    if not isinstance(data, dict):
                        raise WeatherUnavailable
                    return data
        except (TimeoutError, aiohttp.ServerDisconnectedError):
            if attempt == 1:
                raise WeatherUnavailable from None
    raise WeatherUnavailable


def _rain_probability(period: dict) -> int | None:
    chance = (period.get("precipitation") or {}).get("probability")
    return round(chance * 100) if type(chance) in (int, float) and 0 <= chance <= 1 else None


def _format_daily(city: str, day: int, forecast: dict, rain: bool) -> str:
    daytime = forecast["daytime"]
    nighttime = forecast["nighttime"]
    day_text = daytime["condition"]["text"]
    night_text = nighttime["condition"]["text"]
    conditions = day_text if day_text == night_text else f"白天{day_text}，夜间{night_text}"
    low = round(forecast["temperatureMin"]["value"])
    high = round(forecast["temperatureMax"]["value"])
    summary = f"{city}{('今天', '明天', '后天')[day]}{conditions}，{low}到{high}摄氏度"
    if rain:
        for label, period in (("白天", daytime), ("夜间", nighttime)):
            chance = _rain_probability(period)
            if chance is not None:
                summary += f"，{label}降水概率百分之{chance}"
    return f"{summary}。数据来自和风天气。"


def _precipitation_summary(periods: list[dict], rain: bool) -> str:
    if not rain:
        return ""
    chances = [chance for period in periods if (chance := _rain_probability(period)) is not None]
    return f"，最高降水概率百分之{max(chances)}" if chances else ""


def _format_week(city: str, week: ForecastWeek, now: datetime, data: dict, rain: bool) -> str:
    today = now.date()
    start, end = week.offsets(today)
    required_dates = [today + timedelta(days=offset) for offset in range(start, min(end, _MAX_DAILY_DAYS))]
    forecasts = {}
    for day in data["days"]:
        timestamp = datetime.fromisoformat(day["forecastStartTime"])
        local_date = timestamp.astimezone(now.tzinfo).date() if timestamp.tzinfo else timestamp.date()
        forecasts[local_date] = day
    days = [forecasts[local_date] for local_date in required_dates]
    if not days:
        raise WeatherUnavailable
    low = round(min(day["temperatureMin"]["value"] for day in days))
    high = round(max(day["temperatureMax"]["value"] for day in days))
    periods = [day[key] for day in days for key in ("daytime", "nighttime")]
    conditions = "、".join(dict.fromkeys(day["daytime"]["condition"]["text"] for day in days))
    if week is ForecastWeek.NEXT:
        label = "下周"
        if len(days) < end - start:
            last = required_dates[-1]
            label = f"下周目前可查到{last.month}月{last.day}日"
    elif week is ForecastWeek.ROLLING:
        label = "未来七天"
    else:
        label = f"本周从今天起的{len(days)}天"
    precipitation = _precipitation_summary(periods, rain)
    return f"{city}{label}，预计{conditions}，最低{low}、最高{high}摄氏度{precipitation}。数据来自和风天气。"


def _hourly_bounds(part: DayPart, now: datetime) -> tuple[datetime, datetime]:
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=part.day)
    return midnight + timedelta(hours=part.first_hour), midnight + timedelta(hours=part.last_hour)


def _format_hourly(city: str, part: DayPart, now: datetime, data: dict, rain: bool) -> str:
    start, end = _hourly_bounds(part, now)
    if end <= now:
        return _PAST_PERIOD
    forecasts = {}
    for hour in data["hours"]:
        at = datetime.fromisoformat(hour["forecastTime"])
        at = at.astimezone(now.tzinfo) if at.tzinfo else at.replace(tzinfo=now.tzinfo)
        forecasts[at] = hour
    start = max(start, now.replace(minute=0, second=0, microsecond=0))
    if start < now and start not in forecasts:
        start += timedelta(hours=1)
    count = int((end - start) / timedelta(hours=1))
    if count <= 0:
        raise WeatherUnavailable
    hours = [forecasts[start + timedelta(hours=i)] for i in range(count)]
    conditions = "、".join(dict.fromkeys(hour["condition"]["text"] for hour in hours))
    temperatures = [hour["temperature"]["value"] for hour in hours]
    low, high = round(min(temperatures)), round(max(temperatures))
    temperature = f"{low}摄氏度" if low == high else f"{low}到{high}摄氏度"
    precipitation = _precipitation_summary(hours, rain)
    return f"{city}{part.label}，预计{conditions}，{temperature}{precipitation}。数据来自和风天气。"


async def _lookup_place(session, base_url: str, city: str) -> _Place:
    lookup = await _get_json(
        session, f"{base_url}/geo/v2/city/lookup", location=city, lang="zh", number=10,
    )
    if lookup.get("code") == "404":
        raise _CityLookupError(f"没有找到{city}，请再说一次城市名。")
    if lookup.get("code") != "200":
        raise WeatherUnavailable
    matches = [
        place for place in lookup["location"]
        if place["name"].removesuffix("市") == city.removesuffix("市")
    ]
    if not matches:
        raise _CityLookupError(f"没有找到{city}，请再说一次城市名。")
    if len(matches) > 1:
        raise _CityLookupError(f"有多个地方叫{city}，请说一个更具体的城市名。")
    place = matches[0]
    lat, lon = float(place["lat"]), float(place["lon"])
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise WeatherUnavailable
    try:
        timezone = ZoneInfo(place["tz"])
    except (KeyError, ZoneInfoNotFoundError, ValueError):
        timezone = None
    return _Place(place["name"], f"{lat:.2f}/{lon:.2f}", timezone)


def _format_weather(
    place: _Place, day: WeatherWhen, rain: bool, data: dict, now: datetime | None, minimum_below: int | None,
) -> str:
    if minimum_below is not None:
        if type(day) is not int:
            raise WeatherUnavailable
        low = data["days"][day]["temperatureMin"]["value"]
        if type(low) not in (int, float) or not math.isfinite(low):
            raise WeatherUnavailable
        label = ("今天", "明天", "后天")[day]
        lowest = f"零下{-low:g}" if low < 0 else f"{low:g}"
        answer = "会" if low < minimum_below else "不会"
        return (
            f"{place.name}{label}{answer}低于{minimum_below:g}摄氏度，预计最低{lowest}摄氏度。"
            "数据来自和风天气。"
        )
    if isinstance(day, (DayPart, ForecastWeek)):
        if now is None:
            raise WeatherUnavailable
        if isinstance(day, DayPart):
            return _format_hourly(place.name, day, now, data, rain)
        return _format_week(place.name, day, now, data, rain)
    if day is not None:
        return _format_daily(place.name, day, data["days"][day], rain)
    condition = data["condition"]["text"]
    temperature = round(data["temperature"]["value"])
    return f"{place.name}现在{condition}，{temperature}摄氏度。数据来自和风天气。"


def _daily_days(day: WeatherWhen, now: datetime | None) -> int:
    if day is ForecastWeek.NEXT and now is not None:
        return min(_MAX_DAILY_DAYS, day.offsets(now.date())[1])
    return 7


async def query_weather(
    city: str | None, day: WeatherWhen, rain: bool, minimum_below: int | None = None, *, refresh: bool = False,
) -> str:
    city = city or get_env("QWEATHER_DEFAULT_CITY", "").strip()
    if not city:
        return "请说一下要查的城市，比如广州明天的天气。"

    host = get_env("QWEATHER_API_HOST", "").strip().lower()
    key = get_env("QWEATHER_API_KEY", "").strip()
    if not _HOST.fullmatch(host) or not key:
        return "和风天气还没有配置好。"

    base_url = f"https://{host}"
    place_key = (host, city.removesuffix("市"))
    forecast = day is not None
    hourly = isinstance(day, DayPart)
    endpoint = "hourly" if hourly else "daily" if forecast else "current"
    weather_key = (*place_key, endpoint)
    try:
        cached_place = _places.get(place_key)
        place = cached_place[1] if cached_place and cached_place[0] > time.monotonic() else None
        now = datetime.now(place.timezone) if place and place.timezone else None
        cached_weather = _weather.get(weather_key)
        if not refresh and place and cached_weather and cached_weather[0] > time.monotonic():
            if not forecast or (now is not None and cached_weather[1] == now.date()):
                data = cached_weather[2]
                if day is not ForecastWeek.NEXT or len(data["days"]) >= _daily_days(day, now):
                    return _format_weather(place, day, rain, data, now, minimum_below)

        async with asyncio.timeout(28), aiohttp.ClientSession(headers={"X-QW-Api-Key": key}) as session:
            if place is None:
                place = await _lookup_place(session, base_url, city)
                _remember(_places, place_key, (time.monotonic() + 24 * 3600, place))
            now = datetime.now(place.timezone) if place.timezone else None
            if isinstance(day, DayPart):
                if now is None:
                    raise WeatherUnavailable
                if _hourly_bounds(day, now)[1] <= now:
                    return _PAST_PERIOD
            params = {"lang": "zh"}
            if hourly:
                params.update(hours=72, localTime="true")
            elif forecast:
                params.update(days=_daily_days(day, now), localTime="true")
            data = await _get_json(session, f"{base_url}/weather/v1/{endpoint}/{place.coordinates}", **params)
            answer = _format_weather(place, day, rain, data, now, minimum_below)
            ttl = _FORECAST_TTL if forecast else _CURRENT_TTL
            _remember(_weather, weather_key, (time.monotonic() + ttl, now.date() if now else None, data))
            return answer
    except _CityLookupError as exc:
        return str(exc)
    except (WeatherUnavailable, TimeoutError, aiohttp.ClientError, KeyError,
            TypeError, ValueError, IndexError, OverflowError):
        return "暂时查不到天气，请稍后再试。"


async def warm_default_weather(*, refresh: bool = False):
    """Fill the default city's cache once without delaying service startup."""
    if not get_env("QWEATHER_DEFAULT_CITY", "").strip():
        return
    for label, day in (("forecast", 0), ("current", None)):
        started = time.monotonic()
        answer = await query_weather(None, day, False, refresh=refresh)
        if answer.endswith("数据来自和风天气。"):
            logger.info(f"[Weather] Default {label} cached in {time.monotonic() - started:.2f}s")
        else:
            logger.warning(f"[Weather] Default {label} prefetch failed")


def _next_prefetch(now: datetime) -> datetime:
    local = now.astimezone(_PREFETCH_TIMEZONE)
    for hour in _PREFETCH_HOURS:
        slot = local.replace(hour=hour, minute=0, second=0, microsecond=0)
        if slot > local:
            return slot
    return (local + timedelta(days=1)).replace(
        hour=_PREFETCH_HOURS[0], minute=0, second=0, microsecond=0,
    )


async def run_weather_prefetch():
    """Warm the cache at startup and refresh it at the scheduled local hours."""
    if not get_env("QWEATHER_DEFAULT_CITY", "").strip():
        return
    next_slot = _next_prefetch(datetime.now(_PREFETCH_TIMEZONE))
    await warm_default_weather()
    while True:
        logger.info(f"[Weather] Next prefetch: {next_slot.isoformat(timespec='minutes')}")
        while (delay := (next_slot - datetime.now(_PREFETCH_TIMEZONE)).total_seconds()) > 0:
            await asyncio.sleep(min(delay, 60))
        await warm_default_weather(refresh=True)
        next_slot = _next_prefetch(datetime.now(_PREFETCH_TIMEZONE))
