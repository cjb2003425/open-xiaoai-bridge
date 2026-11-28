"""Single local voice countdown, independent of conversation lifetime."""

import asyncio
import json
import math
import os
import re
import tempfile
import time
import uuid
from pathlib import Path

from core.utils.logger import logger

_DIGITS = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
           "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_NUMBER = r"[0-9零〇一二两三四五六七八九十百]+"
_PART = re.compile(rf"({_NUMBER})(小时|分钟|分|秒钟|秒)")
_QUERY = {"倒计时还剩多久", "倒计时还剩多少时间", "倒计时剩多久", "倒计时还有多久", "查询倒计时", "查询提醒", "提醒还剩多久", "提醒还有多久"}
_CANCEL = {"取消倒计时", "停止倒计时", "关闭倒计时", "取消提醒", "停止提醒", "关闭提醒"}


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


def _format_duration(seconds: int) -> str:
    parts = []
    for unit, label in ((3600, "小时"), (60, "分钟"), (1, "秒")):
        value, seconds = divmod(seconds, unit)
        if value:
            parts.append(f"{value}{label}")
    return "".join(parts) or "0秒"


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
        self._monotonic_deadline = None
        self._task = None

    def _save(self):
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(prefix=".countdown-", dir=self.state_file.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump({"id": self.timer_id, "deadline": self.deadline, "subject": self.subject}, f, ensure_ascii=False)
                f.flush()
                os.fsync(f.fileno())
            os.replace(name, self.state_file)
        finally:
            if os.path.exists(name):
                os.unlink(name)

    async def start(self):
        if self.state_file.exists():
            try:
                state = json.loads(self.state_file.read_text(encoding="utf-8"))
                deadline, timer_id = state.get("deadline"), state.get("id")
                subject = state.get("subject")
                if isinstance(deadline, (int, float)) and math.isfinite(deadline) and isinstance(timer_id, str) and timer_id and (subject is None or isinstance(subject, str)):
                    self.deadline, self.timer_id = float(deadline), timer_id
                    self.subject = subject
                    self._monotonic_deadline = self.monotonic() + max(0, self.deadline - self.now())
                    self._schedule()
            except (OSError, ValueError, TypeError, AttributeError) as exc:
                logger.error(f"[Countdown] Cannot restore timer: {exc}")

    def _schedule(self):
        if self._task and not self._task.done():
            self._task.cancel()
        self._task = asyncio.create_task(self._run(self.timer_id, max(0, self._monotonic_deadline - self.monotonic()), self.subject))

    async def _run(self, timer_id, delay, subject):
        await asyncio.sleep(delay)
        delivered = False
        while self.timer_id == timer_id:
            try:
                if delivered or (self.announce and await self.announce(subject)):
                    delivered = True
                    if self.timer_id == timer_id:
                        old_deadline, old_subject = self.deadline, self.subject
                        self.deadline = self.timer_id = self.subject = None
                        try:
                            self._save()
                        except OSError:
                            self.deadline, self.timer_id, self.subject = old_deadline, timer_id, old_subject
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

    async def execute(self, action, seconds=None, subject=None):
        if action not in {"start", "query", "cancel"}:
            raise ValueError("unknown countdown action")
        if action == "start":
            if type(seconds) is not int or not 1 <= seconds <= 604800:
                raise ValueError("invalid countdown duration")
            if subject is not None and (not isinstance(subject, str) or not subject.strip() or len(subject) > 80 or any(ord(c) < 32 for c in subject)):
                raise ValueError("invalid reminder subject")
        elif seconds is not None or subject is not None:
            raise ValueError("unexpected countdown arguments")
        if action == "query":
            if self.deadline is None:
                return "目前没有倒计时。"
            remaining = max(0, math.ceil(self._monotonic_deadline - self.monotonic()))
            detail = f"，提醒你{self.subject}" if self.subject else ""
            return f"倒计时已到{detail}，提醒正在等待播放。" if not remaining else f"倒计时还剩{_format_duration(remaining)}{detail}。"
        if action == "cancel":
            if self.deadline is None:
                return "目前没有倒计时。"
            old_state = self.deadline, self.timer_id, self._monotonic_deadline, self.subject
            self.deadline = self.timer_id = self.subject = None
            self._monotonic_deadline = None
            try:
                self._save()
            except OSError:
                self.deadline, self.timer_id, self._monotonic_deadline, self.subject = old_state
                raise
            if self._task and not self._task.done():
                self._task.cancel()
            logger.info("[Countdown] Cancelled")
            return "已取消倒计时。"
        replaced = self.deadline is not None
        old_state = self.deadline, self.timer_id, self._monotonic_deadline, self.subject
        self.deadline, self.timer_id = self.now() + seconds, uuid.uuid4().hex
        self.subject = subject
        self._monotonic_deadline = self.monotonic() + seconds
        try:
            self._save()
        except OSError:
            self.deadline, self.timer_id, self._monotonic_deadline, self.subject = old_state
            raise
        self._schedule()
        logger.info(f"[Countdown] Started: {seconds}s; replaced={replaced}")
        prefix = '已替换之前的倒计时，' if replaced else ''
        return f"{prefix}{_format_duration(seconds)}后提醒你{subject}。" if subject else f"{prefix}倒计时{_format_duration(seconds)}开始。"

    async def close(self):
        if self._task and not self._task.done():
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
