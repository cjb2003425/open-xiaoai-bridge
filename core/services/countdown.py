"""Single local voice countdown, independent of conversation lifetime."""

import asyncio
import json
import math
import os
import re
import tempfile
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from threading import Lock
from zoneinfo import ZoneInfo

from core.utils.logger import logger

_DIGITS = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
           "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_NUMBER = r"[0-9零〇一二两三四五六七八九十百]+"
_PART = re.compile(rf"({_NUMBER})(小时|分钟|分|秒钟|秒)")
_QUERY = {"倒计时还剩多久", "倒计时还剩多少时间", "倒计时剩多久", "倒计时还有多久", "查询倒计时", "查询提醒", "提醒还剩多久", "提醒还有多久"}
_CANCEL = {"取消倒计时", "停止倒计时", "关闭倒计时", "取消提醒", "停止提醒", "关闭提醒"}
VOICE_TIMEZONE = ZoneInfo("Asia/Shanghai")
_ALARM_DAYS = {"今天": 0, "明天": 1, "后天": 2}
_ALARM_CLOCK = re.compile(
    rf"(?P<day>今天|明天|后天)?(?P<period>凌晨|早上|上午|中午|下午|晚上)?"
    rf"(?P<hour>{_NUMBER})(?:[:：](?P<digits>[0-9]{{2}})|"
    rf"点(?:钟)?(?:(?P<minutes>{_NUMBER})(?:分钟|分)?|(?P<fraction>一刻|半|三刻))?)"
)
_ALARM_SETTING = r"(?:设定|设置|设|定|订)(?:一个|个)?"
_ALARM_REQUESTS = tuple(
    re.compile(pattern)
    for pattern in (
        rf"{_ALARM_SETTING}(?P<clock>.+?)的?(?:闹钟|闹铃)(?:吧)?",
        rf"(?P<clock>.+?)(?:帮我|给我)?{_ALARM_SETTING}(?:闹钟|闹铃)(?:吧)?",
        r"(?P<clock>.+?)(?:叫醒我|叫我起床)(?:吧)?",
        r"(?P<clock>.+?)提醒(?:一下)?我(?P<subject>.*)",
        r"提醒(?:一下)?我(?P<clock>.+)",
    )
)


@dataclass(frozen=True)
class AlarmTime:
    hour: int
    minute: int
    day_offset: int | None = None


def _number(value: str) -> int:
    if value.isascii() and value.isdigit():
        return int(value)
    if all(c in _DIGITS for c in value):
        return int("".join(str(_DIGITS[c]) for c in value))
    total = digit = 0
    last_unit = 1000
    for char in value:
        if char in _DIGITS:
            if digit:
                raise ValueError("invalid number")
            digit = _DIGITS[char]
        elif char in "十百":
            unit = 10 if char == "十" else 100
            if unit >= last_unit:
                raise ValueError("invalid number")
            total += (digit or 1) * unit
            digit = 0
            last_unit = unit
        else:
            raise ValueError("invalid number")
    return total + digit


def _parse_alarm_time(text: str) -> AlarmTime | None:
    for alias, full in (("今早", "今天早上"), ("明早", "明天早上"), ("今晚", "今天晚上"), ("明晚", "明天晚上")):
        if text.startswith(alias):
            text = full + text.removeprefix(alias)
            break
    match = _ALARM_CLOCK.fullmatch(text)
    if match is None:
        return None
    try:
        hour = _number(match["hour"])
        minute = _number(match["digits"] or match["minutes"] or "0")
    except ValueError:
        return None
    if not (0 <= hour < 24 and 0 <= minute < 60):
        return None
    if match["fraction"]:
        minute = {"一刻": 15, "半": 30, "三刻": 45}[match["fraction"]]
    day = _ALARM_DAYS.get(match["day"])
    period = match["period"]
    if period == "晚上" and hour in (0, 12):
        hour = 0
        if day is not None:
            day += 1
    elif period in ("下午", "晚上") and 1 <= hour < 12:
        hour += 12
    elif period == "中午" and hour in (1, 2):
        hour += 12
    elif period == "凌晨" and hour == 12:
        hour = 0
    if (period in ("凌晨", "早上", "上午") and hour > 12) or (period == "下午" and hour == 0):
        return None
    return AlarmTime(hour, minute, day)


def parse_alarm_command(text: str) -> tuple[str, tuple] | None:
    text = re.sub(r"^(?:请|麻烦|帮我|给我)+", "", text)
    cancel = re.fullmatch(r"(?:取消|关闭|关掉|停止)(?:(?P<clock>.+?)的?)?(?:闹铃|闹钟)(?:吧)?", text)
    if cancel is not None:
        if cancel["clock"] is None:
            return "alarm.cancel", ()
        clock = _parse_alarm_time(cancel["clock"])
        return ("alarm.cancel", (clock,)) if clock is not None else ("invalid", ())
    if re.fullmatch(r"(?:查(?:询|看|一下)?(?:闹铃|闹钟)|(?:闹铃|闹钟)(?:几点响|什么时候响))", text):
        return "alarm.query", ()
    for pattern in _ALARM_REQUESTS:
        match = pattern.fullmatch(text)
        if match is None:
            continue
        clock = _parse_alarm_time(match["clock"])
        if clock is None:
            continue
        subject = match.groupdict().get("subject")
        if subject in ("吧", ""):
            subject = None
        if subject and (len(subject) > 80 or re.search(r"如果|假如|除非|然后|同时|再提醒|提醒我|或者", subject)):
            return None
        if subject:
            return "reminder.set", (clock, subject)
        return "alarm.set", (clock,)
    if re.fullmatch(rf"{_ALARM_SETTING}.*(?:闹铃|闹钟)(?:吧)?", text):
        return "invalid", ()
    return None


def parse_countdown_command(text: str):
    if re.search(r"\d\s*[.．]\s*\d", text):
        return ("invalid", None, None) if "倒计时" in text or "提醒我" in text else None
    text = re.sub(r"[\s，。！？,.!?]", "", text)
    text = re.sub(r"^(?:请|麻烦|帮我|给我)+", "", text)
    if text in _QUERY or re.fullmatch(r"(?:查看|查询)?(?:定时器|倒计时|提醒)(?:还剩|剩余|剩下|还有)(?:多久|多长时间|多少时间|时间)", text):
        return ("query", None, None)
    if text in _CANCEL:
        return ("cancel", None, None)
    if re.fullmatch(r"(?:设置|开始|设个|设一个)?倒计时", text) or (re.fullmatch(r"提醒我.+", text) and not _PART.search(text)):
        return ("invalid", None, None)
    subject = None
    match = re.fullmatch(r"提醒我(?:过)?(.+?)后(.+)", text)
    if match:
        subject = match.group(2)
        if len(subject) > 80 or re.search(r"如果|假如|除非|每天|每周|每月|然后|之后|并且|同时|再提醒|提醒我|还是|是什么意思|是什么|有什么用", subject):
            return None
    if not match:
        match = re.fullmatch(r"(?:设置|开始|设个|设一个)?倒计时(.+)", text)
    if not match:
        match = re.fullmatch(r"(?:设置一个|设置|设个|设一个)(.+)倒计时", text)
    if not match:
        match = re.fullmatch(r"(.+?)后提醒我(.*)", text)
        if match:
            subject = match.group(2) or None
            if subject and (len(subject) > 80 or re.search(r"如果|假如|除非|每天|每周|每月|然后|之后|并且|同时|再提醒|提醒我|还是|是什么意思|是什么|有什么用", subject)):
                return None
    if not match:
        return None
    duration = match.group(1)
    if re.fullmatch(rf"{_NUMBER}天", duration):
        return ("invalid", None, None)
    if not re.fullmatch(r"[0-9零〇一二两三四五六七八九十百小时分钟秒]+", duration):
        return None
    parts = list(_PART.finditer(duration))
    if not parts or "".join(m.group(0) for m in parts) != duration:
        return ("invalid", None, None)
    try:
        seconds = sum(_number(m.group(1)) * (3600 if m.group(2) == "小时" else 60 if m.group(2) in ("分钟", "分") else 1) for m in parts)
    except (ValueError, OverflowError):
        return ("invalid", None, None)
    if not 1 <= seconds <= 7 * 24 * 3600:
        return ("invalid", None, None)
    return ("start", seconds, subject)


def parse_countdown_candidate(text: str) -> tuple[str, int | None, str | None] | None:
    """从明确的口语指令读取动作和参数，交给 Jev 作语义判断。"""
    text = re.sub(r"^(?:请|麻烦|帮我|给我)+", "", text)
    if re.fullmatch(r"(?:查看|查一下)?(?:我刚设的|刚才的|那个)?(?:定时器|倒计时|提醒)(?:还差|还要|要等)(?:多久|多长时间)", text):
        return "query", None, None
    if re.fullmatch(
        r"(?:取消|撤销|关掉|关闭|停止)(?:我刚设的|刚才的|那个)?定时器|"
        r"把(?:我刚设的|刚才的|那个)?(?:倒计时|定时器|提醒)(?:撤掉|取消|关掉|停掉)(?:吧)?",
        text,
    ):
        return "cancel", None, None
    match = re.fullmatch(
        rf"(?:开|启动|设|设置)(?:一个|个)?((?:{_NUMBER}(?:小时|分钟|分|秒钟|秒))+)(?:的)?(?:定时器|计时器|倒计时)",
        text,
    )
    if match:
        parsed = parse_countdown_command(f"倒计时{match[1]}")
        if parsed and parsed[0] == "start":
            return parsed
    return None


def _format_duration(seconds: int) -> str:
    parts = []
    for unit, label in ((3600, "小时"), (60, "分钟"), (1, "秒")):
        value, seconds = divmod(seconds, unit)
        if value:
            parts.append(f"{value}{label}")
    return "".join(parts) or "0秒"


def resolve_voice_time(clock: AlarmTime, now: datetime) -> datetime:
    if type(clock.hour) is not int or type(clock.minute) is not int or (
        clock.day_offset is not None and (type(clock.day_offset) is not int or not 0 <= clock.day_offset <= 3)
    ):
        raise ValueError("invalid alarm time")
    when = now.replace(hour=clock.hour, minute=clock.minute, second=0, microsecond=0)
    when += timedelta(days=clock.day_offset or 0)
    if when <= now and clock.day_offset is None:
        when += timedelta(days=1)
    return when


def format_voice_time(when: datetime, now: datetime) -> str:
    day_offset = (when.date() - now.date()).days
    day = ("今天", "明天", "后天")[day_offset] if 0 <= day_offset <= 2 else f"{when.month}月{when.day}日"
    minute = f"{when.minute:02d}分" if when.minute else "整"
    return f"{day}{when.hour}点{minute}"


def write_reminder_state(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=f".{path.stem}-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            json.dump(state, file, ensure_ascii=False)
            file.flush()
            os.fsync(file.fileno())
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


class CountdownService:
    def __init__(self, state_file: Path, *, announce=None, now=time.time, monotonic=time.monotonic, retry_seconds=5):
        self.state_file = Path(state_file)
        self.announce = announce
        self.now = now
        self.monotonic = monotonic
        self.retry_seconds = retry_seconds
        self.deadline = None
        self.timer_id = None
        self.subject = None
        self._absolute = False
        self._monotonic_deadline = None
        self._task = None
        self._state_lock = Lock()
        self._legacy_alarm_pending = False

    def _save(self):
        write_reminder_state(self.state_file, {
            "id": self.timer_id, "deadline": self.deadline, "subject": self.subject, "absolute": self._absolute,
        })

    async def start(self):
        with self._state_lock:
            self._restore()

    def _restore(self):
        if self.state_file.exists():
            try:
                state = json.loads(self.state_file.read_text(encoding="utf-8"))
                deadline, timer_id = state.get("deadline"), state.get("id")
                subject = state.get("subject")
                legacy_alarm = state.get("alarm") is True
                if legacy_alarm and not subject:
                    self._legacy_alarm_pending = deadline is not None
                    return
                if isinstance(deadline, (int, float)) and math.isfinite(deadline) and isinstance(timer_id, str) and timer_id and (subject is None or isinstance(subject, str)):
                    self.deadline, self.timer_id = float(deadline), timer_id
                    self.subject = subject
                    self._absolute = state.get("absolute") is True or legacy_alarm
                    self._monotonic_deadline = self.monotonic() + max(0, self.deadline - self.now())
                    self._schedule()
            except (OSError, ValueError, TypeError, AttributeError) as exc:
                logger.error(f"[Countdown] Cannot restore timer: {exc}")

    def _cancel_delivery(self):
        task = self._task
        if task is None or task.done():
            return
        loop = task.get_loop()
        if loop is asyncio.get_running_loop():
            task.cancel()
        elif loop.is_running():
            loop.call_soon_threadsafe(task.cancel)

    def _schedule(self):
        self._cancel_delivery()
        delay = max(0, self._monotonic_deadline - self.monotonic())
        self._task = asyncio.create_task(self._run(self.timer_id, self.deadline, delay, self.subject, self._absolute))

    async def _run(self, timer_id, deadline, delay, subject, absolute):
        if absolute:
            while self.timer_id == timer_id and (remaining := deadline - self.now()) > 0:
                await asyncio.sleep(min(remaining, 5))
        else:
            await asyncio.sleep(delay)
        delivered = False
        while self.timer_id == timer_id:
            try:
                if delivered or (self.announce and await self.announce(subject)):
                    delivered = True
                    with self._state_lock:
                        if self.timer_id == timer_id:
                            self.deadline = self.timer_id = self.subject = None
                            self._absolute = False
                            try:
                                self._save()
                            except OSError:
                                self.deadline, self.timer_id, self.subject = deadline, timer_id, subject
                                self._absolute = absolute
                                raise
                            self._monotonic_deadline = None
                            logger.info("[Countdown] Reminder request completed")
                    return
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning(f"[Countdown] Reminder not delivered: {exc}")
            await asyncio.sleep(self.retry_seconds)

    async def handle(self, text: str):
        command = parse_countdown_command(text)
        if command is None:
            return None
        action, seconds, subject = command
        if action == "invalid":
            return "请说出有效的倒计时时长，最长七天。"
        return await self.execute(action, seconds, subject)

    async def execute(self, action, seconds=None, subject=None, *, clock: AlarmTime | None = None):
        with self._state_lock:
            return self._execute(action, seconds, subject, clock)

    def _execute(self, action, seconds, subject, clock):
        if action not in {"start", "query", "cancel", "reminder.set"}:
            raise ValueError("unknown countdown action")
        if self._legacy_alarm_pending:
            raise OSError("the legacy alarm still needs to be migrated")
        setting = action in ("start", "reminder.set")
        if setting:
            if action == "start" and (type(seconds) is not int or not 1 <= seconds <= 604800 or clock is not None):
                raise ValueError("invalid countdown duration")
            if action == "reminder.set" and (not isinstance(clock, AlarmTime) or seconds is not None or not subject):
                raise ValueError("invalid reminder time")
            if subject is not None and (not isinstance(subject, str) or not subject.strip() or len(subject) > 80 or any(ord(c) < 32 for c in subject)):
                raise ValueError("invalid reminder subject")
        elif seconds is not None or subject is not None or clock is not None:
            raise ValueError("unexpected countdown arguments")

        if action == "query":
            if self.deadline is None:
                return "目前没有倒计时。"
            detail = f"，提醒你{self.subject}" if self.subject else ""
            if self._absolute:
                now = datetime.fromtimestamp(self.now(), VOICE_TIMEZONE)
                when = datetime.fromtimestamp(self.deadline, VOICE_TIMEZONE)
                if when <= now:
                    return f"提醒时间已到{detail}，正在等待播报。"
                return f"提醒设在{format_voice_time(when, now)}{detail}。"
            remaining = max(0, math.ceil(self._monotonic_deadline - self.monotonic()))
            return f"倒计时已到{detail}，提醒正在等待播放。" if not remaining else f"倒计时还剩{_format_duration(remaining)}{detail}。"
        if action == "cancel":
            if self.deadline is None:
                return "目前没有倒计时。"
            old_state = self.deadline, self.timer_id, self._monotonic_deadline, self.subject, self._absolute
            label = "提醒" if self._absolute else "倒计时"
            self.deadline = self.timer_id = self.subject = None
            self._monotonic_deadline = None
            self._absolute = False
            try:
                self._save()
            except OSError:
                self.deadline, self.timer_id, self._monotonic_deadline, self.subject, self._absolute = old_state
                raise
            self._cancel_delivery()
            logger.info("[Countdown] Cancelled")
            return f"已取消{label}。"

        now_timestamp = self.now()
        if clock is not None:
            now = datetime.fromtimestamp(now_timestamp, VOICE_TIMEZONE)
            when = resolve_voice_time(clock, now)
            if when <= now:
                return "这个提醒时间已经过了，请说一个未来的时间。"
            deadline = when.timestamp()
            delay = deadline - now_timestamp
            reply = f"已设置提醒，{format_voice_time(when, now)}提醒你{subject}。"
        else:
            deadline = now_timestamp + seconds
            delay = seconds
            reply = f"{_format_duration(seconds)}后提醒你{subject}。" if subject else f"倒计时{_format_duration(seconds)}开始。"
        prefix = ""
        if self.deadline is not None:
            prefix = "已替换之前的提醒，" if self._absolute else "已替换之前的倒计时，"
        old_state = self.deadline, self.timer_id, self._monotonic_deadline, self.subject, self._absolute
        self.deadline, self.timer_id = deadline, uuid.uuid4().hex
        self.subject = subject
        self._absolute = clock is not None
        self._monotonic_deadline = self.monotonic() + delay
        try:
            self._save()
        except OSError:
            self.deadline, self.timer_id, self._monotonic_deadline, self.subject, self._absolute = old_state
            raise
        self._schedule()
        logger.info(f"[Countdown] Started: {math.ceil(delay)}s; absolute={self._absolute}; replaced={bool(prefix)}")
        return prefix + reply

    async def close(self):
        task = self._task
        if task is None or task.done():
            return

        async def stop_delivery():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

        loop = task.get_loop()
        if loop is asyncio.get_running_loop():
            await stop_delivery()
        elif loop.is_running():
            request = stop_delivery()
            try:
                future = asyncio.run_coroutine_threadsafe(request, loop)
            except RuntimeError:
                request.close()
                raise
            await asyncio.wrap_future(future)
