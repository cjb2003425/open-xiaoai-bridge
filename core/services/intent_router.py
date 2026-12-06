"""Local intent classification and validated command dispatch."""

import re
from dataclasses import dataclass
from datetime import datetime

from lunar_python import Solar

from core.services import intent_classifier, jev
from core.services.countdown import (
    VOICE_TIMEZONE, _PART, _number, parse_alarm_command, parse_countdown_candidate, parse_countdown_command,
)
from core.services.weather import parse_weather_candidate, parse_weather_query, query_weather
from core.utils.logger import logger

_CLOCK_QUERY_PREFIX = r"(?:请问|请?告诉我|帮我查一下|帮我查查)?"
_DATE_QUERY = re.compile(
    _CLOCK_QUERY_PREFIX
    + r"(?:(?:今天|现在)(?:是)?(?:几号|几日|几月几[号日]|星期几|周几|礼拜几|什么日期)"
    r"|今天的?日期(?:是?(?:什么|多少))?)"
    r"(?:啊|呀|呢|吗)?"
)
_LUNAR_DATE_QUERY = re.compile(
    _CLOCK_QUERY_PREFIX
    + r"(?:(?:今天|今日|现在)(?:的|是)?(?:农历|阴历)|(?:农历|阴历)(?:今天|今日|现在)?)"
    r"的?(?:日期(?:是?(?:什么|多少))?|是?(?:几月(?:几[号日]|初几)?|初几|几[号日]|什么日期))?"
    r"(?:啊|呀|呢|吗)?"
)
_TIME_QUERY = re.compile(
    _CLOCK_QUERY_PREFIX
    + r"(?:(?:现在|当前|此刻)?是?几点(?:钟|几分)?了?"
    r"|(?:现在|当前|此刻)的?时间(?:是?多少)?|现在是什么时间)"
    r"(?:啊|呀|呢|吗)?"
)


def _weather_candidate(text: str):
    arguments = parse_weather_candidate(text)
    if arguments is not None:
        return ("weather.query", *arguments)
    return None


_JEV_MATCHERS = (
    (parse_countdown_candidate, {
        "start": "明确要求现在设置一个指定相对时长的倒计时或提醒",
        "query": "明确查询当前倒计时或提醒还剩多久",
        "cancel": "明确要求取消当前倒计时或提醒",
    }),
    (_weather_candidate, {
        "weather.query": "明确查询某地或本地的实时天气、未来几天的天气、气温或是否下雨",
    }),
)
_CLASSIFIER_VALIDATORS = {"weather.query": parse_weather_candidate}


def _candidate_text(text: str) -> str | None:
    compact = text.strip().rstrip("。！？.!?")
    if not compact or re.search(r"[，,。！？!?]|如何|怎么做|为什么|如果|假如|并且|然后|还是|或者", compact):
        return None
    return compact


@dataclass(frozen=True)
class IntentResult:
    status: str
    intent: str | None = None
    arguments: tuple = ()
    original_text: str = ""
    source: str = "local"


class IntentRouter:
    @staticmethod
    def match(text: str, exit_keywords: list[str]) -> IntentResult:
        def result(status, intent=None, arguments=()):
            return IntentResult(status, intent, arguments, text, "local")

        compact = re.sub(r"[\s，。！？,.!?]", "", text)
        if not compact:
            return result("unmatched")
        if re.search(r"^(?:如何|怎么|为什么|什么是)|是什么意思|有什么用", compact):
            return result("unmatched")
        if re.search(r"倒计时|定时器|提醒", compact) and re.search(r"不要|别取消|不取消|如果|假如|除非|还是|或者|然后|并且|同时", compact):
            return result("clarify")
        alarm = parse_alarm_command(compact)
        if alarm is not None:
            action, arguments = alarm
            if action == "invalid":
                return result("clarify", "alarm.set")
            return result("command", action, arguments)
        parsed = parse_countdown_command(text)
        if parsed:
            action, seconds, subject = parsed
            if action == "invalid":
                return result("clarify")
            return result("command", action, (seconds, subject))
        if compact in ("提醒我", "倒计时", "设置提醒"):
            return result("clarify")
        if compact in exit_keywords:
            return result("exit")
        if _LUNAR_DATE_QUERY.fullmatch(compact):
            return result("command", "date.lunar.query")
        if _DATE_QUERY.fullmatch(compact):
            return result("command", "date.query")
        if _TIME_QUERY.fullmatch(compact):
            return result("command", "time.query")
        weather = parse_weather_query(compact)
        if weather is not None:
            return result("command", "weather.query", weather)
        return result("unmatched")

    @staticmethod
    def match_with_classifier(text: str) -> IntentResult:
        unmatched = IntentResult("unmatched", original_text=text)
        compact = _candidate_text(text)
        if compact is None:
            return unmatched
        choice = intent_classifier.classify(compact)
        validate = _CLASSIFIER_VALIDATORS.get(choice)
        if validate is None:
            return unmatched
        arguments = validate(compact)
        if arguments is None:
            return unmatched
        logger.info(f"本地分类器匹配指令 {choice}", module="IntentRouter")
        return IntentResult("command", choice, arguments, text, "classifier")

    @staticmethod
    async def match_with_jev(text: str) -> IntentResult:
        unmatched = IntentResult("unmatched", original_text=text)
        compact = _candidate_text(text)
        if compact is None:
            return unmatched
        candidates = {}
        criteria = {}
        for match, descriptions in _JEV_MATCHERS:
            candidate = match(compact)
            if candidate is not None:
                action, *arguments = candidate
                candidates[action] = tuple(arguments)
                criteria.update(descriptions)
        if len(candidates) != 1:
            return unmatched
        choice = await jev.classify(text, criteria)
        if choice in candidates:
            logger.info(f"Jev 匹配指令 {choice}", module="IntentRouter")
            return IntentResult("command", choice, candidates[choice], text, "jev")
        return unmatched

    @staticmethod
    async def execute(result: IntentResult, countdown, alarms=None) -> str:
        if result.status == "command" and result.intent in {"date.query", "date.lunar.query", "time.query"}:
            now = datetime.now(VOICE_TIMEZONE)
            if result.intent == "time.query":
                minute = f"{now.minute:02d}分" if now.minute else "整"
                return f"现在是{now.hour}点{minute}。"
            today = now.date()
            if result.intent == "date.lunar.query":
                lunar = Solar.fromYmd(today.year, today.month, today.day).getLunar()
                day = lunar.getDayInChinese().replace("廿", "二十")
                return f"今天是农历{lunar.getMonthInChinese()}月{day}。"
            weekday = "一二三四五六日"[today.weekday()]
            return f"今天是{today.year}年{today.month}月{today.day}日，星期{weekday}。"
        if result.status == "command" and result.intent == "weather.query":
            return await query_weather(*result.arguments)
        if result.status == "command" and result.intent in {"alarm.set", "alarm.query", "alarm.cancel"}:
            if alarms is None:
                return "抱歉，闹铃服务暂时不可用。"
            return await alarms.execute(result.intent, *result.arguments)
        if result.status == "command" and result.intent == "reminder.set":
            if countdown is None:
                return "抱歉，提醒服务暂时不可用。"
            clock, subject = result.arguments
            return await countdown.execute("reminder.set", subject=subject, clock=clock)
        if result.status != "command" or result.intent not in {"start", "query", "cancel"} or len(result.arguments) != 2:
            return "抱歉，无法确定提醒内容，请重新说一遍。"
        if countdown is None:
            return "抱歉，倒计时服务暂时不可用。"
        return await countdown.execute(result.intent, *result.arguments)

    @staticmethod
    def from_tool(name, arguments, original_text) -> IntentResult:
        def unclear():
            return IntentResult("clarify", original_text=original_text, source="tool")

        if not isinstance(arguments, dict) or re.search(r"如果|假如|除非|每天|每周|每月|明天|后天|每隔|还是|或者|然后|并且|别|不要|不取消|不是|是什么意思|有多长|如何|怎么|为什么|\d\s*[.．]\s*\d|[0-9零〇一二两三四五六七八九十百]+到[0-9零〇一二两三四五六七八九十百]+", original_text):
            return unclear()
        if name in ("query_reminder", "cancel_reminder") and not arguments:
            if name == "cancel_reminder" and not re.search(r"取消|停止|关闭|撤销|删掉|删除", original_text):
                return unclear()
            action = "query" if name == "query_reminder" else "cancel"
            return IntentResult("command", action, (None, None), original_text, "tool")
        if name != "set_reminder" or set(arguments) - {"seconds", "subject"} or "seconds" not in arguments or not re.search(r"倒计时|定时|提醒", original_text):
            return unclear()
        parts = list(_PART.finditer(original_text))
        if not parts:
            return unclear()
        try:
            seconds = sum(_number(p.group(1)) * (3600 if p.group(2) == "小时" else 60 if p.group(2) in ("分钟", "分") else 1) for p in parts)
        except (ValueError, OverflowError):
            return unclear()
        subject = arguments.get("subject")
        if type(arguments["seconds"]) is not int or seconds != arguments["seconds"] or not 1 <= seconds <= 604800 or (subject is not None and (not isinstance(subject, str) or not subject.strip() or len(subject) > 80 or subject not in original_text)):
            return unclear()
        marker = original_text.find("提醒我")
        requested_item = re.search(r"提醒我(.+?)[。！？,.!?]*$", original_text) if marker > parts[-1].end() else None
        if requested_item and subject != requested_item.group(1):
            return unclear()
        if 0 <= marker < parts[0].start():
            trailing = original_text[parts[-1].end():].strip("后。！？,.!? ")
            if trailing and subject != trailing:
                return unclear()
        return IntentResult("command", "start", (seconds, subject), original_text, "tool")
