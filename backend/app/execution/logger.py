"""Writes real process output to task_logs, batched, from several threads."""

import threading
import time

from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from app.models import TaskLog
from app.models.enums import LogLevel


class TaskLogger:
    def __init__(
        self, factory: sessionmaker, task_id, flush_every: int = 25, flush_seconds: float = 0.5
    ):
        self.factory, self.task_id = factory, task_id
        self.flush_every, self.flush_seconds = flush_every, flush_seconds
        self._buf: list[TaskLog] = []
        self._lock = threading.Lock()
        self._last = time.monotonic()
        with factory() as s:
            self._seq = (
                s.scalar(select(func.max(TaskLog.seq)).where(TaskLog.task_id == task_id)) or 0
            )

    def log(
        self,
        message: str,
        *,
        level: LogLevel = LogLevel.info,
        stream: str = "system",
        data: dict | None = None,
    ) -> None:
        with self._lock:
            self._seq += 1
            self._buf.append(
                TaskLog(
                    task_id=self.task_id,
                    seq=self._seq,
                    level=level,
                    stream=stream,
                    message=message[:20_000],
                    data=data,
                )
            )
            due = (
                len(self._buf) >= self.flush_every
                or time.monotonic() - self._last >= self.flush_seconds
            )
        if due:
            self.flush()

    def output(self, stream: str, line: str) -> None:
        self.log(
            line, stream=stream, level=LogLevel.warning if stream == "stderr" else LogLevel.info
        )

    def flush(self) -> None:
        with self._lock:
            buf, self._buf = self._buf, []
            self._last = time.monotonic()
        if buf:
            with self.factory() as s:
                s.add_all(buf)
                s.commit()
