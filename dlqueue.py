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
        )
        if data.get("held") is True:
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
        self._pause.clear()
        self._cancel.set()
        if (self._future is not None and self._future.cancel()) or self.status in (
            JobStatus.PENDING,
            JobStatus.PAUSED,
            JobStatus.HELD,
        ):
            self._settle(JobStatus.CANCELLED, "Cancelled")
            return True
        return False

    def pause(self) -> bool:
        """Request pause. Returns True if state changed immediately."""
        if self.status not in (JobStatus.PENDING, JobStatus.RUNNING):
            return False
        self._pause.set()
        if (self._future is not None and self._future.cancel()) or self.status is JobStatus.PENDING:
            self._settle(JobStatus.PAUSED, "Paused")
            return True
        return False


class DownloadQueue:
    """Bounded worker pool running ytcore.download jobs concurrently."""

    def __init__(self, workers: int = 3, on_update: Callable[[Job], None] | None = None) -> None:
        self._workers = max(1, workers)
        self._on_update = on_update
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

    def add(
        self,
        url: str,
        output_dir: os.PathLike | str = "downloads",
        label: str | None = None,
        *,
        hold: bool = False,
        **options: Any,
    ) -> Job:
        """Queue a download. With `hold=True` it is only listed (status HELD) until `release()` is called."""
        with self._lock:
            if self._closed:
                raise RuntimeError("DownloadQueue is shut down")
            job = Job(id=next(_JOB_IDS), url=url, output_dir=str(output_dir), label=label, options=options)
            self._jobs.append(job)
            if hold:
                job._settle(JobStatus.HELD, "On hold")
            else:
                job._future = self._pool.submit(self._run, job)
        self._notify(job)
        return job

    def adopt_jobs(self, jobs: list[Job]) -> None:
        """Take over finished/paused jobs from a previous queue so history/resume/retry keep working."""
        with self._lock:
            known = {j.id for j in self._jobs}
            self._jobs.extend(
                j
                for j in jobs
                if (j.is_finished or j.status in (JobStatus.PAUSED, JobStatus.HELD)) and j.id not in known
            )

    def pause(self, job_id: int) -> bool:
        with self._lock:
            job = next((j for j in self._jobs if j.id == job_id), None)
        if job is None:
            return False
        changed = job.pause()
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
            job = next((j for j in self._jobs if j.id == job_id), None)
            if job is None or job.status is not JobStatus.PAUSED:
                return False
            job._pause.clear()
            job._cancel.clear()
            job.error = None
            job.status = JobStatus.PENDING
            job.stage = "Resuming..."
            job._future = self._pool.submit(self._run, job)
        self._notify(job)
        return True

    def hold(self, job_id: int) -> bool:
        """Mark a job "do not download". Works on waiting, paused, failed and cancelled jobs."""
        with self._lock:
            job = next((j for j in self._jobs if j.id == job_id), None)
            if job is None or job.status in (JobStatus.RUNNING, JobStatus.DONE, JobStatus.HELD):
                return False
            if job.status is JobStatus.PENDING and not (job._future is not None and job._future.cancel()):
                return False  # a worker has already taken it
            job._cancel.clear()
            job._pause.clear()
            job._future = None
            job.error = None
            job._settle(JobStatus.HELD, "On hold")
        self._notify(job)
        return True

    def release(self, job_id: int) -> bool:
        """Make a held job downloadable again: it goes back to the waiting line."""
        with self._lock:
            if self._closed:
                return False
            job = next((j for j in self._jobs if j.id == job_id), None)
            if job is None or job.status is not JobStatus.HELD:
                return False
            job._cancel.clear()
            job._pause.clear()
            job.error = None
            job.status = JobStatus.PENDING
            job.stage = "Waiting..."
            job._future = self._pool.submit(self._run, job)
        self._notify(job)
        return True

    def resume_all(self) -> None:
        with self._lock:
            paused_ids = [j.id for j in self._jobs if j.status is JobStatus.PAUSED]
        for jid in paused_ids:
            self.resume(jid)

    def retry(self, job_id: int) -> bool:
        """Retry a failed or cancelled job in place (same job id & card, no duplicate item)."""
        with self._lock:
            if self._closed:
                return False
            job = next((j for j in self._jobs if j.id == job_id), None)
            if job is None or job.status not in (JobStatus.FAILED, JobStatus.CANCELLED):
                return False
            job._cancel.clear()
            job._pause.clear()
            job.error = None
            job.speed = None
            job.eta = None
            job.status = JobStatus.PENDING
            job.stage = "Retrying..."
            job._future = self._pool.submit(self._run, job)
        self._notify(job)
        return True

    def cancel(self, job_id: int) -> bool:
        with self._lock:
            job = next((j for j in self._jobs if j.id == job_id), None)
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
            job = next((j for j in self._jobs if j.id == job_id), None)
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
            job.status = JobStatus.CANCELLED
            job.stage = "Cancelled"
            self._notify(job)
            return
        if job._pause.is_set():
            job.status = JobStatus.PAUSED
            job.stage = "Paused"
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
            job._settle(JobStatus.PAUSED, "Paused")
            self._notify(job)
            return
        except CancelledError:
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
            job.status = JobStatus.DONE
            job.stage = "Done"
            job.progress = 100.0
        elif job._cancel.is_set():
            job.status = JobStatus.CANCELLED
            job.stage = "Cancelled"
        elif job._pause.is_set():
            job.status = JobStatus.PAUSED
            job.stage = "Paused"
        else:
            job.status = JobStatus.FAILED
            job.stage = "Failed"
            job.error = job.error or _summarize_errors(errors, rc)

        job.speed = None
        job.eta = None
        self._notify(job)
