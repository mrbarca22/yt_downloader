"""
dlqueue - Threaded download queue on top of ytcore.
Reports progress, stage, speed, ETA, and item index; supports pause, resume,
in-place retry, cancel, and clean shutdown.
"""
from __future__ import annotations

import collections
import itertools
import logging
import os
import threading
import time
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from datetime import time as clock_time
from enum import Enum
from typing import Any

from yt_dlp.utils import DownloadCancelled

import ytcore

log = logging.getLogger("ytdl.queue")

# Process-wide id counter so ids stay unique even if the queue object is replaced.
_JOB_IDS = itertools.count(1)


def _summarize_errors(errors: list[str], rc: int) -> str:
    """Condense yt-dlp error lines into a short, user-facing job error."""
    seen: list[str] = []
    for raw in errors:
        msg = raw.removeprefix("ERROR:").strip()
        if len(msg) > 200:
            msg = msg[:197] + "..."
        if msg and msg not in seen:
            seen.append(msg)
    if not seen:
        return f"yt-dlp exited with code {rc}"
    return "; ".join(seen[-3:]) + f" (exit code {rc})"


class JobStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    PAUSED = "paused"
    HELD = "held"  # in the list but excluded from downloading ("Do not download")
    SCHEDULED = "scheduled"  # waiting for a one-off start time or the next daily window
    DONE = "done"
    FAILED = "failed"
    CANCELLED = "cancelled"

    @property
    def is_finished(self) -> bool:
        return self in (JobStatus.DONE, JobStatus.FAILED, JobStatus.CANCELLED)


class CancelledError(DownloadCancelled):
    """Raised inside a progress hook to abort the active yt-dlp transfer.

    Subclassing yt-dlp's DownloadCancelled matters: with ``ignoreerrors=True``
    (playlists) yt-dlp swallows ordinary exceptions and moves to the next item,
    but it re-raises DownloadCancelled, so the whole playlist stops.
    """


class PausedError(DownloadCancelled):
    """Raised inside a progress hook to pause the active yt-dlp transfer cleanly."""



@dataclass(frozen=True)
class Schedule:
    """When a job may download: once at a date/time, or in a daily time window.

    Times are local wall-clock times. A daily window may cross midnight
    (for example 23:00-07:00). The app must be open or minimized for the
    schedule to fire; there is no operating-system wake-up integration.
    """

    mode: str  # "once" or "daily"
    start_at: datetime | None = None
    window_start: str | None = None  # "HH:MM"
    window_end: str | None = None  # "HH:MM"

    def __post_init__(self) -> None:
        if self.mode == "once":
            if self.start_at is None:
                raise ValueError("A one-off schedule needs a start date/time.")
            start = self.start_at
            if start.tzinfo is not None:
                start = start.astimezone().replace(tzinfo=None)
            object.__setattr__(self, "start_at", start.replace(second=0, microsecond=0))
            object.__setattr__(self, "window_start", None)
            object.__setattr__(self, "window_end", None)
        elif self.mode == "daily":
            start = _parse_clock(self.window_start)
            end = _parse_clock(self.window_end)
            if start == end:
                raise ValueError("A daily download window cannot start and end at the same time.")
            object.__setattr__(self, "start_at", None)
            object.__setattr__(self, "window_start", start.strftime("%H:%M"))
            object.__setattr__(self, "window_end", end.strftime("%H:%M"))
        else:
            raise ValueError(f"Unknown schedule mode: {self.mode!r}")

    @classmethod
    def once(cls, start_at: datetime) -> Schedule:
        return cls(mode="once", start_at=start_at)

    @classmethod
    def daily(cls, window_start: str, window_end: str) -> Schedule:
        return cls(mode="daily", window_start=window_start, window_end=window_end)

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "start_at": self.start_at.isoformat() if self.start_at else None,
            "window_start": self.window_start,
            "window_end": self.window_end,
        }

    @classmethod
    def from_dict(cls, data: object) -> Schedule | None:
        if not isinstance(data, dict):
            return None
        try:
            if data.get("mode") == "once":
                raw = data.get("start_at")
                if not isinstance(raw, str):
                    return None
                return cls.once(datetime.fromisoformat(raw))
            if data.get("mode") == "daily":
                return cls.daily(str(data.get("window_start") or ""), str(data.get("window_end") or ""))
        except (TypeError, ValueError):
            return None
        return None


def _parse_clock(value: object) -> clock_time:
    if isinstance(value, clock_time):
        return value.replace(second=0, microsecond=0)
    parts = str(value or "").strip().split(":")
    if len(parts) != 2:
        raise ValueError(f"Invalid time of day: {value!r}")
    try:
        hour, minute = int(parts[0]), int(parts[1])
    except ValueError as exc:
        raise ValueError(f"Invalid time of day: {value!r}") from exc
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError(f"Invalid time of day: {value!r}")
    return clock_time(hour, minute)


def daily_window_contains(schedule: Schedule, now: datetime) -> bool:
    """True when `now` is inside a daily schedule's window (midnight-safe)."""
    if schedule.mode != "daily":
        return False
    start = _parse_clock(schedule.window_start)
    end = _parse_clock(schedule.window_end)
    current = now.time().replace(second=0, microsecond=0)
    if start < end:
        return start <= current < end
    return current >= start or current < end


def next_daily_window_start(schedule: Schedule, now: datetime) -> datetime:
    """Next date/time at which a daily window opens (today's opening if inside)."""
    start = _parse_clock(schedule.window_start)
    candidate = datetime.combine(now.date(), start)
    if daily_window_contains(schedule, now):
        # Inside a window that opened yesterday when it crosses midnight.
        if candidate > now:
            candidate -= timedelta(days=1)
        return candidate
    if candidate <= now:
        candidate += timedelta(days=1)
    return candidate


def schedule_is_due(schedule: Schedule, now: datetime) -> bool:
    if schedule.mode == "once":
        return schedule.start_at is not None and now >= schedule.start_at
    return daily_window_contains(schedule, now)


def schedule_summary(schedule: Schedule) -> str:
    if schedule.mode == "once" and schedule.start_at is not None:
        return f"once at {schedule.start_at:%Y-%m-%d %H:%M}"
    return f"daily {schedule.window_start}–{schedule.window_end}"


def schedule_stage_text(schedule: Schedule, now: datetime | None = None) -> str:
    now = now or datetime.now()
    if schedule.mode == "once" and schedule.start_at is not None:
        return f"Scheduled • starts {schedule.start_at:%Y-%m-%d %H:%M}"
    if daily_window_contains(schedule, now):
        return f"Scheduled • daily {schedule.window_start}–{schedule.window_end} • window open"
    nxt = next_daily_window_start(schedule, now)
    return (
        f"Scheduled • daily {schedule.window_start}–{schedule.window_end} "
        f"• next {nxt:%Y-%m-%d %H:%M}"
    )


@dataclass
class PlaylistSizeTracker:
    """Downloaded/estimated-total accounting for one playlist job.

    `estimates` are the initial duration-based guesses. As each item starts,
    its real total replaces the guess in `actual`; finished (or skipped)
    items settle into `completed`. The Size column still shows only the
    current item — this tracker feeds the playlist total under the queue.
    """

    durations: list[int | None] = field(default_factory=list)
    estimates: list[int | None] = field(default_factory=list)
    actual: dict[int, int] = field(default_factory=dict)
    completed: dict[int, int] = field(default_factory=dict)
    audio_only: bool = False
    current_index: int | None = None
    current_downloaded: int = 0
    current_total: int | None = None

    def __post_init__(self) -> None:
        if len(self.estimates) < len(self.durations):
            self.estimates.extend([None] * (len(self.durations) - len(self.estimates)))

    @property
    def count(self) -> int:
        return max(len(self.durations), len(self.estimates))

    def ensure_total(self, total: int | None) -> None:
        if not total or total <= self.count:
            return
        self.durations.extend([None] * (total - len(self.durations)))
        self.estimates.extend([None] * (total - len(self.estimates)))

    def note_current(
        self,
        index: int | None,
        downloaded: int | None,
        total: int | None,
    ) -> None:
        if not index or index < 1:
            return
        self.ensure_total(index)
        if self.current_index is not None and index != self.current_index:
            previous = self.current_index
            self._settle_current()
            for skipped in range(previous + 1, index):
                self.completed.setdefault(skipped, 0)
        self.current_index = index
        if self.audio_only:
            duration = self.durations[index - 1] if index - 1 < len(self.durations) else None
            output_total = int(duration * (192_000 // 8)) if duration else total
            self.current_total = output_total
            if output_total and total:
                fraction = min(1.0, max(0.0, (downloaded or 0) / total))
                self.current_downloaded = int(output_total * fraction)
            elif downloaded is not None:
                self.current_downloaded = int(downloaded)
            if output_total:
                self.actual[index] = int(output_total)
            return
        self.current_total = int(total) if total else None
        self.current_downloaded = int(downloaded or 0)
        if total:
            self.actual[index] = int(total)

    def _settle_current(self) -> None:
        index = self.current_index
        if index is None:
            return
        settled = self.current_total if self.current_total is not None else self.current_downloaded
        if index in self.completed:
            self.completed[index] = max(self.completed[index], int(settled or 0))
        else:
            # An item yt-dlp moved past without a finished hook was skipped or
            # unavailable: keep only the bytes that really arrived (often 0),
            # so its estimate leaves the playlist total.
            self.completed[index] = int(self.current_downloaded or 0)
            if self.current_total is not None and self.current_downloaded >= self.current_total:
                self.completed[index] = int(self.current_total)
        self.current_index = None
        self.current_downloaded = 0
        self.current_total = None

    def note_finished(self, index: int | None, downloaded: int | None, total: int | None) -> None:
        if not index or index < 1:
            return
        self.note_current(index, downloaded, total)
        settled = self.current_total or self.actual.get(index) or self.current_downloaded
        self.completed[index] = int(settled or 0)
        if settled:
            self.actual[index] = int(settled)
        self.current_index = None
        self.current_downloaded = 0
        self.current_total = None

    def downloaded_so_far(self) -> int:
        total = sum(self.completed.values())
        if self.current_index is not None:
            already = self.completed.get(self.current_index, 0)
            total += max(0, self.current_downloaded - already)
        return total

    def estimated_total(self, total_items: int | None = None) -> int | None:
        count = total_items or self.count
        if count < 2:
            return None
        known_actual = [v for v in {**self.actual, **self.completed}.values() if v > 0]
        average_actual = (sum(known_actual) / len(known_actual)) if known_actual else None
        values: list[float] = []
        for index in range(1, count + 1):
            if index in self.completed:
                values.append(float(self.completed[index]))
            elif index in self.actual:
                values.append(float(self.actual[index]))
            elif index - 1 < len(self.estimates) and self.estimates[index - 1]:
                values.append(float(self.estimates[index - 1] or 0))
            elif average_actual:
                values.append(average_actual)
            else:
                return None
        return int(sum(values))

    def replace_estimates(self, estimates: list[int | None], *, audio_only: bool) -> None:
        """Recalculate unfinished items after a quality/format/audio change."""
        self.audio_only = audio_only
        if len(estimates) > len(self.estimates):
            self.ensure_total(len(estimates))
        for index in range(1, self.count + 1):
            if index in self.completed:
                continue
            self.estimates[index - 1] = estimates[index - 1] if index - 1 < len(estimates) else None
            self.actual.pop(index, None)
        if self.current_index is not None and self.current_index not in self.completed:
            self.current_downloaded = 0
            self.current_total = None

    def invalidate_estimates(self) -> None:
        """Drop stale unfinished estimates when no recalculation basis exists."""
        self.replace_estimates([None] * self.count, audio_only=self.audio_only)

    def to_dict(self) -> dict[str, Any]:
        return {
            "durations": self.durations,
            "estimates": self.estimates,
            "actual": {str(k): v for k, v in self.actual.items()},
            "completed": {str(k): v for k, v in self.completed.items()},
            "audio_only": self.audio_only,
            "current_index": self.current_index,
            "current_downloaded": self.current_downloaded,
            "current_total": self.current_total,
        }

    @classmethod
    def from_dict(cls, data: object) -> PlaylistSizeTracker | None:
        if not isinstance(data, dict):
            return None

        def int_list(raw: object) -> list[int | None]:
            if not isinstance(raw, list):
                return []
            return [int(v) if isinstance(v, (int, float)) and v > 0 else None for v in raw]

        def int_map(raw: object) -> dict[int, int]:
            if not isinstance(raw, dict):
                return {}
            out: dict[int, int] = {}
            for key, value in raw.items():
                try:
                    index, amount = int(key), int(value)  # type: ignore[arg-type]
                except (TypeError, ValueError):
                    continue
                if index > 0 and amount >= 0:
                    out[index] = amount
            return out

        current = data.get("current_index")
        current_total = data.get("current_total")
        return cls(
            durations=int_list(data.get("durations")),
            estimates=int_list(data.get("estimates")),
            actual=int_map(data.get("actual")),
            completed=int_map(data.get("completed")),
            audio_only=bool(data.get("audio_only")),
            current_index=int(current) if isinstance(current, int) and current > 0 else None,
            current_downloaded=max(0, int(data.get("current_downloaded") or 0)),
            current_total=int(current_total) if isinstance(current_total, int) and current_total > 0 else None,
        )


@dataclass
class Job:
    id: int
    url: str
    output_dir: str
    label: str | None = None
    options: dict[str, Any] = field(default_factory=dict)

    status: JobStatus = JobStatus.PENDING
    progress: float = 0.0
    speed: float | None = None
    eta: float | None = None
    downloaded_bytes: int | None = None
    total_bytes: int | None = None
    total_bytes_estimated: bool = False
    stage: str = ""
    title: str | None = None
    output: collections.deque[str] = field(default_factory=lambda: collections.deque(maxlen=1000), repr=False)
    item_title: str | None = None  # title of the playlist item being downloaded right now
    index: int | None = None
    total: int | None = None
    error: str | None = None
    # Dense 1-based playlist-card indices this job covers, when it was queued
    # from the playlist card (None otherwise). Removing the job frees exactly
    # these items again instead of leaving them greyed out as "already queued".
    playlist_indices: list[int] | None = None
    playlist_size: PlaylistSizeTracker | None = None
    schedule: Schedule | None = None
    # A scheduled job the user paused by hand: the scheduler must not
    # auto-resume it. Start now (clears the schedule) or reschedule to re-arm.
    schedule_manual_pause: bool = False

    _pause_reason: str = field(default="manual", repr=False)
    _cancel: threading.Event = field(default_factory=threading.Event, repr=False)
    _pause: threading.Event = field(default_factory=threading.Event, repr=False)
    _future: Future | None = field(default=None, repr=False)
    _output_lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    @property
    def is_finished(self) -> bool:
        return self.status.is_finished

    def append_output(self, line: str) -> None:
        with self._output_lock:
            self.output.append(line)

    def output_snapshot(self) -> list[str]:
        with self._output_lock:
            return list(self.output)

    def to_dict(self) -> dict[str, Any]:
        """JSON-safe snapshot used to carry an unfinished job over to the next app start."""
        return {
            "url": self.url,
            "output_dir": self.output_dir,
            "label": self.label,
            # The proxy URL may embed credentials; it is re-read from the settings on restore.
            "options": {k: v for k, v in self.options.items() if k != "proxy"},
            "title": self.title,
            "progress": self.progress,
            "index": self.index,
            "total": self.total,
            "held": self.status is JobStatus.HELD,
            "playlist_indices": self.playlist_indices,
            "playlist_size": self.playlist_size.to_dict() if self.playlist_size else None,
            "schedule": self.schedule.to_dict() if self.schedule else None,
            "schedule_manual_pause": self.schedule_manual_pause,
            "item_title": self.item_title,
            "downloaded_bytes": self.downloaded_bytes,
            "total_bytes": self.total_bytes,
            "total_bytes_estimated": self.total_bytes_estimated,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Job:
        """Rebuild a job from `to_dict()` as PAUSED (or HELD if it was), so the user decides what runs."""

        def optional_text(value: object) -> str | None:
            return value if isinstance(value, str) and value else None

        def optional_int(value: object) -> int | None:
            try:
                return int(value)  # type: ignore[arg-type]
            except (TypeError, ValueError):
                return None

        raw_options = data.get("options")
        raw_indices = data.get("playlist_indices")
        playlist_indices = (
            [int(i) for i in raw_indices if isinstance(i, int) and i > 0]
            if isinstance(raw_indices, list)
            else None
        )
        job = cls(
            id=next(_JOB_IDS),
            url=str(data["url"]),
            output_dir=str(data.get("output_dir") or "downloads"),
            label=optional_text(data.get("label")),
            options=dict(raw_options) if isinstance(raw_options, dict) else {},
            title=optional_text(data.get("title")),
            progress=max(0.0, min(100.0, float(data.get("progress") or 0.0))),
            index=optional_int(data.get("index")),
            total=optional_int(data.get("total")),
            playlist_indices=playlist_indices or None,
            playlist_size=PlaylistSizeTracker.from_dict(data.get("playlist_size")),
            schedule=Schedule.from_dict(data.get("schedule")),
            schedule_manual_pause=bool(data.get("schedule_manual_pause")),
            item_title=optional_text(data.get("item_title")),
            downloaded_bytes=optional_int(data.get("downloaded_bytes")),
            total_bytes=optional_int(data.get("total_bytes")),
            total_bytes_estimated=bool(data.get("total_bytes_estimated")),
        )
        if job.schedule is not None and not job.schedule_manual_pause:
            job._settle(JobStatus.SCHEDULED, schedule_stage_text(job.schedule))
        elif job.schedule is not None:
            job._settle(JobStatus.PAUSED, "Paused — schedule on hold")
        elif data.get("held") is True:
            job._settle(JobStatus.HELD, "On hold")
        else:
            job._settle(JobStatus.PAUSED, "Paused (restored)")
        return job

    def _settle(self, status: JobStatus, stage: str) -> None:
        """Move to a terminal/idle state and clear the live transfer stats."""
        self.status = status
        self.stage = stage
        self.speed = None
        self.eta = None

    def cancel(self) -> bool:
        """Request cancellation. Returns True if state changed immediately."""
        self.schedule = None
        self.schedule_manual_pause = False
        self._pause.clear()
        self._cancel.set()
        if (self._future is not None and self._future.cancel()) or self.status in (
            JobStatus.PENDING,
            JobStatus.PAUSED,
            JobStatus.HELD,
            JobStatus.SCHEDULED,
        ):
            self._settle(JobStatus.CANCELLED, "Cancelled")
            return True
        return False

    def pause(self, reason: str = "manual") -> bool:
        """Request pause. Returns True if state changed immediately.

        `reason="schedule"` is the daily-window end: the job settles back to
        SCHEDULED instead of PAUSED so the next window resumes it. A manual
        pause of a scheduled job sets `schedule_manual_pause`, which blocks
        that auto-resume until the user starts or reschedules it.
        """
        if self.status not in (JobStatus.PENDING, JobStatus.RUNNING):
            return False
        self._pause_reason = reason
        if reason == "manual" and self.schedule is not None:
            self.schedule_manual_pause = True
        self._pause.set()
        if (self._future is not None and self._future.cancel()) or self.status is JobStatus.PENDING:
            if reason == "schedule" and self.schedule is not None and not self.schedule_manual_pause:
                self._settle(JobStatus.SCHEDULED, schedule_stage_text(self.schedule))
            elif self.schedule is not None and self.schedule_manual_pause:
                self._settle(JobStatus.PAUSED, "Paused — schedule on hold")
            else:
                self._settle(JobStatus.PAUSED, "Paused")
            return True
        return False


class DownloadQueue:
    """Bounded worker pool running ytcore.download jobs concurrently."""

    def __init__(
        self,
        workers: int = 3,
        on_update: Callable[[Job], None] | None = None,
        now_provider: Callable[[], datetime] = datetime.now,
    ) -> None:
        self._workers = max(1, workers)
        self._on_update = on_update
        self._now_provider = now_provider
        self._pool = ThreadPoolExecutor(max_workers=self._workers, thread_name_prefix="ytdl")
        self._lock = threading.Lock()
        self._jobs: list[Job] = []
        self._closed = False

    @property
    def workers(self) -> int:
        return self._workers

    @property
    def jobs(self) -> list[Job]:
        with self._lock:
            return list(self._jobs)

    def _find(self, job_id: int) -> Job | None:
        return next((j for j in self._jobs if j.id == job_id), None)

    def _submit_locked(self, job: Job, stage: str = "Waiting...") -> None:
        """Submit `job` to the worker pool. Caller must hold `self._lock`."""
        job._cancel.clear()
        job._pause.clear()
        job._pause_reason = "manual"
        job.error = None
        job.status = JobStatus.PENDING
        job.stage = stage
        job._future = self._pool.submit(self._run, job)

    def add(
        self,
        url: str,
        output_dir: os.PathLike | str = "downloads",
        label: str | None = None,
        *,
        hold: bool = False,
        schedule: Schedule | None = None,
        schedule_manual_pause: bool = False,
        playlist_size: PlaylistSizeTracker | None = None,
        playlist_total: int | None = None,
        now: datetime | None = None,
        **options: Any,
    ) -> Job:
        """Queue a download.

        With `hold=True` it is only listed (HELD) until `release()`. With a
        `schedule` it waits as SCHEDULED until due (a daily-window job keeps
        its schedule while running so the window end can pause it); the
        schedule takes precedence over `hold`.
        """
        now = now or datetime.now()
        with self._lock:
            if self._closed:
                raise RuntimeError("DownloadQueue is shut down")
            job = Job(
                id=next(_JOB_IDS),
                url=url,
                output_dir=str(output_dir),
                label=label,
                options=options,
                playlist_size=playlist_size,
                schedule=schedule,
                schedule_manual_pause=bool(schedule and schedule_manual_pause),
                total=playlist_total or (playlist_size.count if playlist_size else None) or None,
            )
            self._jobs.append(job)
            if schedule is not None and job.schedule_manual_pause:
                job._settle(JobStatus.PAUSED, "Paused — schedule on hold")
            elif schedule is not None and not schedule_is_due(schedule, now):
                job._settle(JobStatus.SCHEDULED, schedule_stage_text(schedule, now))
            elif hold and schedule is None:
                job._settle(JobStatus.HELD, "On hold")
            else:
                if schedule is not None and schedule.mode == "once":
                    job.schedule = None  # due now: the one-off is spent
                stage = "Scheduled window • Waiting..." if schedule is not None else "Waiting..."
                self._submit_locked(job, stage)
        self._notify(job)
        return job

    def adopt_jobs(self, jobs: list[Job]) -> None:
        """Take over finished/paused jobs from a previous queue so history/resume/retry keep working."""
        with self._lock:
            known = {j.id for j in self._jobs}
            self._jobs.extend(
                j
                for j in jobs
                if (
                    j.is_finished or j.status in (JobStatus.PAUSED, JobStatus.HELD, JobStatus.SCHEDULED)
                ) and j.id not in known
            )

    def pause(self, job_id: int, reason: str = "manual") -> bool:
        with self._lock:
            job = self._find(job_id)
        if job is None:
            return False
        changed = job.pause(reason)
        if changed:
            self._notify(job)
        return changed

    def pause_all(self) -> None:
        with self._lock:
            jobs = list(self._jobs)
        for job in jobs:
            if job.status in (JobStatus.PENDING, JobStatus.RUNNING) and job.pause():
                self._notify(job)

    def resume(self, job_id: int) -> bool:
        """Resume a paused job in place (same job id & card)."""
        with self._lock:
            if self._closed:
                return False
            job = self._find(job_id)
            # A manually paused scheduled job is restarted with start_now()
            # (clears the schedule) or schedule_job() (re-arms it), never by
            # a plain resume that the window end would immediately undo.
            if job is None or job.status is not JobStatus.PAUSED or job.schedule is not None:
                return False
            self._submit_locked(job, "Resuming...")
        self._notify(job)
        return True

    def hold(self, job_id: int) -> bool:
        """Mark a job "do not download" (clearing any schedule).

        Works on waiting, paused, scheduled, failed and cancelled jobs.
        """
        with self._lock:
            job = self._find(job_id)
            if job is None or job.status in (JobStatus.RUNNING, JobStatus.DONE, JobStatus.HELD):
                return False
            if job.status is JobStatus.PENDING and not (job._future is not None and job._future.cancel()):
                return False  # a worker has already taken it
            job._cancel.clear()
            job._pause.clear()
            job._future = None
            job.error = None
            job.schedule = None
            job.schedule_manual_pause = False
            job._settle(JobStatus.HELD, "On hold")
        self._notify(job)
        return True

    def release(self, job_id: int) -> bool:
        """Make a held job downloadable again: it goes back to the waiting line."""
        with self._lock:
            if self._closed:
                return False
            job = self._find(job_id)
            if job is None or job.status is not JobStatus.HELD:
                return False
            job.schedule = None
            job.schedule_manual_pause = False
            self._submit_locked(job)
        self._notify(job)
        return True

    def resume_all(self) -> None:
        with self._lock:
            paused_ids = [
                j.id for j in self._jobs if j.status is JobStatus.PAUSED and j.schedule is None
            ]
        for jid in paused_ids:
            self.resume(jid)

    def retry(self, job_id: int) -> bool:
        """Retry a failed or cancelled job in place (same job id & card, no duplicate item)."""
        with self._lock:
            if self._closed:
                return False
            job = self._find(job_id)
            if job is None or job.status not in (JobStatus.FAILED, JobStatus.CANCELLED):
                return False
            job.schedule = None  # a manual retry is a start-now
            job.schedule_manual_pause = False
            job.speed = None
            job.eta = None
            self._submit_locked(job, "Retrying...")
        self._notify(job)
        return True

    def cancel(self, job_id: int) -> bool:
        with self._lock:
            job = self._find(job_id)
        if job is None:
            return False
        changed = job.cancel()
        if changed:
            self._notify(job)
        return changed

    def cancel_all(self) -> None:
        with self._lock:
            jobs = list(self._jobs)
        for job in jobs:
            if not job.is_finished:
                job.cancel()
                self._notify(job)

    def schedule_job(self, job_id: int, schedule: Schedule, now: datetime | None = None) -> bool:
        """Attach/reschedule a one-off or daily-window schedule to a job.

        A running/waiting job whose new schedule is not due is paused back to
        SCHEDULED; one already inside its daily window keeps running. Done
        jobs cannot be scheduled.
        """
        now = now or datetime.now()
        pause_after = False
        with self._lock:
            if self._closed:
                return False
            job = self._find(job_id)
            if job is None or job.status is JobStatus.DONE:
                return False
            job.schedule = schedule
            job.schedule_manual_pause = False
            job.error = None
            if job.status in (JobStatus.RUNNING, JobStatus.PENDING):
                if schedule_is_due(schedule, now):
                    if schedule.mode == "once":
                        job.schedule = None
                    job.stage = "Downloading" if job.status is JobStatus.RUNNING else "Scheduled window • Waiting..."
                else:
                    pause_after = True
            elif schedule_is_due(schedule, now):
                if schedule.mode == "once":
                    job.schedule = None
                self._submit_locked(job, "Scheduled window • Waiting..." if job.schedule else "Waiting...")
            else:
                job._cancel.clear()
                job._pause.clear()
                job._future = None
                job._settle(JobStatus.SCHEDULED, schedule_stage_text(schedule, now))
        if pause_after:
            self.pause(job_id, reason="schedule")
        self._notify(job)
        return True

    def start_now(self, job_id: int) -> bool:
        """Start a scheduled/held/paused/failed job immediately, clearing its schedule."""
        with self._lock:
            if self._closed:
                return False
            job = self._find(job_id)
            if job is None or job.status is JobStatus.DONE:
                return False
            job.schedule = None
            job.schedule_manual_pause = False
            if job._pause_reason == "schedule":
                job._pause.clear()
            if job.status in (
                JobStatus.SCHEDULED,
                JobStatus.HELD,
                JobStatus.PAUSED,
                JobStatus.FAILED,
                JobStatus.CANCELLED,
            ):
                self._submit_locked(job, "Waiting...")
        self._notify(job)
        return True

    def cancel_schedule(self, job_id: int) -> bool:
        """Remove a job's schedule without starting it.

        A waiting job goes On hold; a running daily-window job keeps running
        unscheduled; a manually paused job stays paused.
        """
        with self._lock:
            job = self._find(job_id)
            if job is None or job.schedule is None:
                return False
            job.schedule = None
            job.schedule_manual_pause = False
            if job._pause_reason == "schedule":
                job._pause.clear()
            if job.status is JobStatus.SCHEDULED:
                job._future = None
                job._settle(JobStatus.HELD, "On hold")
            elif job.status is JobStatus.PAUSED:
                job._settle(JobStatus.PAUSED, "Paused")
        self._notify(job)
        return True

    def tick_schedule(self, now: datetime | None = None) -> list[int]:
        """Fire due schedules and pause daily-window jobs whose window ended.

        Called periodically by the GUI (the app must be open/minimized) and
        once at launch, so overdue one-off jobs and jobs inside their daily
        window start then. Jobs are released in queue order; the worker pool
        still enforces the parallel limit. Returns changed job ids.
        """
        now = now or datetime.now()
        changed: list[Job] = []
        pause_ids: list[int] = []
        with self._lock:
            if self._closed:
                return []
            for job in self._jobs:
                schedule = job.schedule
                if schedule is None or job.is_finished or job.schedule_manual_pause:
                    continue
                if schedule.mode == "once":
                    if job.status is JobStatus.SCHEDULED and schedule_is_due(schedule, now):
                        job.schedule = None
                        self._submit_locked(job, "Waiting...")
                        changed.append(job)
                    continue
                # Daily window.
                if daily_window_contains(schedule, now):
                    if job.status is JobStatus.SCHEDULED:
                        self._submit_locked(job, "Scheduled window • Waiting...")
                        changed.append(job)
                elif job.status in (JobStatus.PENDING, JobStatus.RUNNING):
                    pause_ids.append(job.id)
                elif job.status is JobStatus.SCHEDULED:
                    stage = schedule_stage_text(schedule, now)
                    if job.stage != stage:
                        job.stage = stage
                        changed.append(job)
        for job_id in pause_ids:
            job = self._find(job_id)
            if job is not None:
                self.pause(job_id, reason="schedule")
                changed.append(job)
        for job in changed:
            self._notify(job)
        return [job.id for job in changed]

    def unfinished_snapshot(self) -> list[dict[str, Any]]:
        """Serialized pending/running/paused jobs, to be saved before the app exits."""
        with self._lock:
            return [j.to_dict() for j in self._jobs if not j.is_finished]

    def remove_finished(self) -> list[int]:
        """Drop finished jobs (done/failed/cancelled) from the queue; returns their ids."""
        with self._lock:
            removed = [j.id for j in self._jobs if j.is_finished]
            self._jobs = [j for j in self._jobs if not j.is_finished]
        return removed

    def set_option(self, job_id: int, key: str, value: Any) -> bool:
        """Change one download option (None removes it) unless the job is running or already done."""
        with self._lock:
            job = self._find(job_id)
            if job is None or job.status in (JobStatus.RUNNING, JobStatus.DONE):
                return False
            if value is None:
                job.options.pop(key, None)
            else:
                job.options[key] = value
            return True

    def remove(self, job_ids: list[int]) -> list[int]:
        """Drop the given jobs unless they are active (running or waiting); returns the removed ids."""
        wanted = set(job_ids)
        with self._lock:
            active = (JobStatus.RUNNING, JobStatus.PENDING)
            removed = [j.id for j in self._jobs if j.id in wanted and j.status not in active]
            self._jobs = [j for j in self._jobs if j.id not in removed]
        return removed

    def counts(self) -> dict[JobStatus, int]:
        with self._lock:
            c = {s: 0 for s in JobStatus}
            for j in self._jobs:
                c[j.status] += 1
            return c

    def shutdown(self, wait: bool = True, cancel_pending: bool = False) -> None:
        with self._lock:
            self._closed = True
            jobs = list(self._jobs)
        if cancel_pending:
            for j in jobs:
                if not j.is_finished:
                    j.cancel()
        self._pool.shutdown(wait=wait, cancel_futures=cancel_pending)

    def _notify(self, job: Job) -> None:
        if self._on_update is None:
            return
        try:
            self._on_update(job)
        except Exception:
            log.exception("on_update callback raised")

    def _run(self, job: Job) -> None:
        if job._cancel.is_set():
            job.schedule = None
            job.schedule_manual_pause = False
            job._settle(JobStatus.CANCELLED, "Cancelled")
            self._notify(job)
            return
        if job._pause.is_set():
            if (
                job._pause_reason == "schedule"
                and job.schedule is not None
                and not job.schedule_manual_pause
            ):
                job._settle(JobStatus.SCHEDULED, schedule_stage_text(job.schedule))
            elif job.schedule is not None and job.schedule_manual_pause:
                job._settle(JobStatus.PAUSED, "Paused — schedule on hold")
            else:
                job._settle(JobStatus.PAUSED, "Paused")
            self._notify(job)
            return
        if (
            job.schedule is not None
            and job.schedule.mode == "daily"
            and not job.schedule_manual_pause
            and not daily_window_contains(job.schedule, self._now_provider())
        ):
            # Submitted just before the window ended, picked up just after:
            # wait for the next window instead of downloading outside it.
            job._settle(JobStatus.SCHEDULED, schedule_stage_text(job.schedule))
            self._notify(job)
            return

        job.status = JobStatus.RUNNING
        job.stage = "Starting..."
        self._notify(job)

        last_notify = 0.0
        # A merged download fires "finished" once per stream (video, then audio). Count them per
        # item so progress doesn't hit 100% / "Post-processing" after the first stream.
        streams_done = 0
        streams_item: object = None

        def hook(d: dict[str, Any]) -> None:
            nonlocal last_notify, streams_done, streams_item
            if job._cancel.is_set():
                raise CancelledError()
            if job._pause.is_set():
                raise PausedError()

            info = d.get("info_dict") or {}
            title = info.get("title")
            if title:
                job.title = title
                job.item_title = title

            # playlist_autonumber counts within the selected items (matches n_entries);
            # playlist_index is the original position and breaks progress for partial selections.
            idx = info.get("playlist_autonumber") or info.get("playlist_index")
            tot = info.get("n_entries") or info.get("playlist_count")
            if idx:
                job.index = int(idx)
            if tot:
                job.total = int(tot)
            if job.playlist_size is not None:
                job.playlist_size.ensure_total(job.total)

            status = d.get("status")
            now = time.monotonic()

            item_key = info.get("id") or info.get("webpage_url")
            if item_key != streams_item:
                streams_item, streams_done = item_key, 0
            n_streams = max(1, len(info.get("requested_formats") or ()))

            if status == "downloading":
                job.stage = "Downloading"
                job.speed = d.get("speed")
                job.eta = d.get("eta")

                total_b = d.get("total_bytes") or d.get("total_bytes_estimate")
                done_b = d.get("downloaded_bytes")
                format_sizes = [
                    fmt.get("filesize") or fmt.get("filesize_approx")
                    for fmt in (info.get("requested_formats") or [])
                    if isinstance(fmt, dict)
                ]
                if format_sizes and all(isinstance(size, (int, float)) and size > 0 for size in format_sizes):
                    job.total_bytes = int(sum(format_sizes))
                    job.total_bytes_estimated = any(
                        not fmt.get("filesize")
                        for fmt in (info.get("requested_formats") or [])
                        if isinstance(fmt, dict)
                    )
                    job.downloaded_bytes = int(sum(format_sizes[:streams_done]) + (done_b or 0))
                else:
                    job.total_bytes = int(total_b) if total_b else None
                    job.total_bytes_estimated = bool(total_b and not d.get("total_bytes"))
                    job.downloaded_bytes = int(done_b) if done_b is not None else None
                if total_b and done_b is not None:
                    stream_pct = min(100.0, max(0.0, (done_b / total_b) * 100.0))
                    file_pct = min(100.0, (min(streams_done, n_streams - 1) * 100.0 + stream_pct) / n_streams)
                else:
                    file_pct = job.progress

                if job.index and job.total and job.total > 1:
                    job.progress = ((job.index - 1) + file_pct / 100.0) / job.total * 100.0
                else:
                    job.progress = file_pct
                if job.playlist_size is not None and job.index:
                    job.playlist_size.note_current(job.index, job.downloaded_bytes, job.total_bytes)

                if now - last_notify >= 0.12:
                    last_notify = now
                    self._notify(job)

            elif status == "finished":
                streams_done += 1
                job.speed = None
                job.eta = None
                if job.total_bytes:
                    job.downloaded_bytes = job.total_bytes
                if streams_done >= n_streams:  # last stream of this item is down
                    if job.playlist_size is not None and job.index:
                        job.playlist_size.note_finished(
                            job.index, job.downloaded_bytes, job.total_bytes
                        )
                    job.stage = "Post-processing"
                    if job.index and job.total and job.total > 1:
                        job.progress = (job.index / job.total) * 100.0
                    else:
                        job.progress = 100.0
                last_notify = now
                self._notify(job)

        def postprocessor_hook(_d: dict[str, Any]) -> None:
            if job._cancel.is_set():
                raise CancelledError()
            if job._pause.is_set():
                raise PausedError()

        errors: list[str] = []
        opts = dict(job.options)
        opts["progress_hook"] = hook
        opts["postprocessor_hook"] = postprocessor_hook
        opts["error_sink"] = errors.append
        opts["log_sink"] = job.append_output

        try:
            rc = ytcore.download(job.url, job.output_dir, **opts)
        except PausedError:
            if (
                job._pause_reason == "schedule"
                and job.schedule is not None
                and not job.schedule_manual_pause
            ):
                job._settle(JobStatus.SCHEDULED, schedule_stage_text(job.schedule))
            elif job.schedule is not None and job.schedule_manual_pause:
                job._settle(JobStatus.PAUSED, "Paused — schedule on hold")
            else:
                job._settle(JobStatus.PAUSED, "Paused")
            self._notify(job)
            return
        except CancelledError:
            job.schedule = None
            job.schedule_manual_pause = False
            job._settle(JobStatus.CANCELLED, "Cancelled")
            self._notify(job)
            return
        except Exception as exc:  # noqa: BLE001
            log.warning("Job %s failed (%s): %s", job.id, job.url, exc)
            job.status = JobStatus.FAILED
            job.stage = "Failed"
            job.error = str(exc)
            job.speed = None
            job.eta = None
            self._notify(job)
            return

        # A transfer that actually completed wins over a late pause/cancel request
        # (e.g. clicked during merge/post-processing, when no progress hook fires).
        if rc == 0:
            job.schedule = None
            job.schedule_manual_pause = False
            job.status = JobStatus.DONE
            job.stage = "Done"
            job.progress = 100.0
        elif job._cancel.is_set():
            job.schedule = None
            job.schedule_manual_pause = False
            job.status = JobStatus.CANCELLED
            job.stage = "Cancelled"
        elif job._pause.is_set():
            if (
                job._pause_reason == "schedule"
                and job.schedule is not None
                and not job.schedule_manual_pause
            ):
                job.status = JobStatus.SCHEDULED
                job.stage = schedule_stage_text(job.schedule)
            elif job.schedule is not None and job.schedule_manual_pause:
                job.status = JobStatus.PAUSED
                job.stage = "Paused — schedule on hold"
            else:
                job.status = JobStatus.PAUSED
                job.stage = "Paused"
        else:
            job.status = JobStatus.FAILED
            job.stage = "Failed"
            job.error = job.error or _summarize_errors(errors, rc)

        job.speed = None
        job.eta = None
        self._notify(job)
