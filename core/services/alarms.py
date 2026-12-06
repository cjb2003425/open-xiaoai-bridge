"""本地单次闹铃列表和到期播报。"""

import asyncio
import json
import time
from datetime import datetime, timedelta
from pathlib import Path
from threading import Lock

from core.services.countdown import AlarmTime, VOICE_TIMEZONE, format_voice_time, resolve_voice_time, write_reminder_state
from core.utils.logger import logger

_LAST_DEADLINE = datetime.max.replace(tzinfo=VOICE_TIMEZONE).timestamp()


def _valid_deadline(value) -> bool:
    return type(value) in (int, float) and 0 < value < _LAST_DEADLINE


class AlarmService:
    def __init__(self, path: Path, *, announce, now=time.time, retry_seconds=5):
        self.path = path
        self.announce = announce
        self.now = now
        self.retry_seconds = retry_seconds
        self._alarms = set()
        self._legacy_id = None
        self._lock = Lock()
        self._task = None
        self._wake = None

    def _save(self, alarms, legacy_id):
        write_reminder_state(self.path, {"alarms": sorted(alarms), "legacy_id": legacy_id})
        self._alarms = alarms
        self._legacy_id = legacy_id

    def _migrate(self, countdown_path: Path):
        if not countdown_path.exists():
            return
        try:
            previous = json.loads(countdown_path.read_text(encoding="utf-8"))
            deadline, legacy_id = previous.get("deadline"), previous.get("id")
        except (OSError, ValueError, AttributeError) as exc:
            logger.warning(f"读取旧闹铃记录失败：{type(exc).__name__}", module="Alarm")
            return
        if previous.get("alarm") is not True or previous.get("subject"):
            return
        if not _valid_deadline(deadline) or not isinstance(legacy_id, str) or not legacy_id:
            return
        if self._legacy_id != legacy_id:
            try:
                self._save(self._alarms | {deadline}, legacy_id)
            except OSError:
                logger.warning("旧闹铃迁移失败，已保留原记录", module="Alarm")
                return
        try:
            write_reminder_state(countdown_path, {"id": None, "deadline": None, "subject": None, "absolute": False})
        except OSError:
            logger.warning("旧闹铃已迁移，清理原记录失败", module="Alarm")

    async def start(self, countdown_path: Path | None = None):
        with self._lock:
            if self._task is not None and not self._task.done():
                return
            if self.path.exists():
                state = json.loads(self.path.read_text(encoding="utf-8"))
                alarms = state["alarms"]
                if not isinstance(alarms, list) or not all(_valid_deadline(value) for value in alarms):
                    raise ValueError("invalid alarm state")
                self._alarms = set(alarms)
                self._legacy_id = state.get("legacy_id")
            if countdown_path is not None:
                self._migrate(countdown_path)
            self._wake = asyncio.Event()
            self._task = asyncio.create_task(self._run())
            logger.info(f"已加载{len(self._alarms)}个闹铃", module="Alarm")

    async def execute(self, action: str, clock: AlarmTime | None = None) -> str:
        with self._lock:
            if self._task is None or self._task.done():
                return "抱歉，闹铃服务暂时不可用。"
            now = datetime.fromtimestamp(self.now(), VOICE_TIMEZONE)
            if action == "alarm.set" and isinstance(clock, AlarmTime):
                when = resolve_voice_time(clock, now)
                if when <= now:
                    return "这个闹铃时间已经过了，请说一个未来的时间。"
                label = format_voice_time(when, now)
                deadline = when.timestamp()
                if deadline in self._alarms:
                    return f"{label}的闹铃已经设置好了。"
                self._save(self._alarms | {deadline}, self._legacy_id)
                self._task.get_loop().call_soon_threadsafe(self._wake.set)
                return f"已设置{label}的闹铃。"
            if action == "alarm.query" and clock is None:
                ordered = sorted(self._alarms)
                if not ordered:
                    return "目前没有设置闹铃。"
                times = "、".join(
                    format_voice_time(datetime.fromtimestamp(value, VOICE_TIMEZONE), now) for value in ordered[:5]
                )
                if len(ordered) > 5:
                    return f"一共{len(ordered)}个闹铃，最近的5个是{times}。"
                return f"有{len(ordered)}个闹铃，{times}。"
            if action == "alarm.cancel" and (clock is None or isinstance(clock, AlarmTime)):
                return self._cancel(clock, now)
            raise ValueError("invalid alarm action")

    def _cancel(self, clock: AlarmTime | None, now: datetime) -> str:
        if not self._alarms:
            return "目前没有设置闹铃。"
        matches = sorted(self._alarms)
        if clock is not None:
            resolve_voice_time(clock, now)
            day = now.date() + timedelta(days=clock.day_offset) if clock.day_offset is not None else None
            matches = [
                value for value in matches
                if (when := datetime.fromtimestamp(value, VOICE_TIMEZONE)).hour == clock.hour
                and when.minute == clock.minute and (day is None or day == when.date())
            ]
        if not matches:
            return "没有找到这个时刻的闹铃。"
        if len(matches) > 1:
            return "有多个闹铃，请说要取消的日期和时间，例如取消明天上午十点的闹铃。"
        deadline = matches[0]
        self._save(self._alarms - {deadline}, self._legacy_id)
        self._task.get_loop().call_soon_threadsafe(self._wake.set)
        return f"已取消{format_voice_time(datetime.fromtimestamp(deadline, VOICE_TIMEZONE), now)}的闹铃。"

    async def _run(self):
        delivered = set()
        retry_at = {}
        while True:
            self._wake.clear()
            with self._lock:
                alarms = self._alarms.copy()
            delivered.intersection_update(alarms)
            retry_at = {deadline: at for deadline, at in retry_at.items() if deadline in alarms}
            if not alarms:
                await self._wake.wait()
                continue
            deadline = min(alarms, key=lambda value: (max(value, retry_at.get(value, value)), value))
            delay = max(deadline, retry_at.get(deadline, deadline)) - self.now()
            if delay > 0:
                try:
                    await asyncio.wait_for(self._wake.wait(), min(delay, 5))
                except TimeoutError:
                    pass
                continue
            try:
                with self._lock:
                    if deadline not in self._alarms:
                        continue
                if deadline in delivered or await self.announce(None, alarm=True):
                    delivered.add(deadline)
                    with self._lock:
                        if deadline in self._alarms:
                            self._save(self._alarms - {deadline}, self._legacy_id)
                    continue
            except Exception as exc:
                logger.warning(f"闹铃播报或保存失败：{type(exc).__name__}", module="Alarm")
            retry_at[deadline] = self.now() + self.retry_seconds

    async def close(self):
        if self._task is not None and not self._task.done():
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
