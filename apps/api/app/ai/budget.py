import os
import threading
import time
from collections import deque
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone

VN_TZ = timezone(timedelta(hours=7))


class QuotaExceeded(RuntimeError):
    def __init__(self, message: str, suggestions: list[str] | None = None):
        super().__init__(message)
        self.suggestions: list[str] = list(suggestions or [])


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
        return value if value > 0 else default
    except ValueError:
        return default


class Budget:
    """Thread-safe per-session RPM and daily GMT+7 AI call budget."""

    def __init__(
        self,
        rpm_per_session: int | None = None,
        daily_quota: int | None = None,
        mono_clock: Callable[[], float] = time.monotonic,
        utc_clock: Callable[[], float] = time.time,
    ):
        self.rpm_per_session = (
            rpm_per_session if rpm_per_session is not None else _env_int("AI_RPM_PER_SESSION", 5)
        )
        self.daily_quota = daily_quota if daily_quota is not None else _env_int("AI_DAILY_QUOTA", 150)
        self._mono_clock = mono_clock
        self._utc_clock = utc_clock
        self._lock = threading.Lock()
        self._sessions: dict[str, deque[float]] = {}
        self._day: date = self._current_day()
        self._daily_count: int = 0

    def _current_day(self) -> date:
        return datetime.fromtimestamp(self._utc_clock(), tz=VN_TZ).date()

    def _prune_sessions(self, cutoff: float) -> None:
        stale_keys: list[str] = []
        for sid, timestamps in self._sessions.items():
            while timestamps and timestamps[0] <= cutoff:
                timestamps.popleft()
            if not timestamps:
                stale_keys.append(sid)
        for sid in stale_keys:
            del self._sessions[sid]

    def reserve(self, sid: str) -> None:
        with self._lock:
            today = self._current_day()
            if today != self._day:
                self._day = today
                self._daily_count = 0

            now = self._mono_clock()
            cutoff = now - 60.0
            self._prune_sessions(cutoff)

            if self._daily_count >= self.daily_quota:
                raise QuotaExceeded(
                    "Hạn mức gọi trợ lý AI trong ngày đã hết. "
                    "Bạn vẫn có thể dùng câu hỏi mẫu hoặc thao tác trực tiếp."
                )

            session_calls = self._sessions.get(sid)
            if session_calls is not None and len(session_calls) >= self.rpm_per_session:
                raise QuotaExceeded(
                    "Bạn đã vượt giới hạn hỏi AI trong phút này. "
                    "Vui lòng thử lại sau ít giây hoặc chọn câu hỏi mẫu bên dưới."
                )

            if session_calls is None:
                session_calls = deque()
                self._sessions[sid] = session_calls
            session_calls.append(now)
            self._daily_count += 1
