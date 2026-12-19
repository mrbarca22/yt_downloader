import threading
import time

import pytest
from yt_dlp.utils import DownloadCancelled

import ytcore
from dlqueue import CancelledError, DownloadQueue, JobStatus


def wait_for(cond, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.01)
    return False


def test_cancelled_error_is_yt_dlp_download_cancelled():
    # Needed so ignoreerrors=True (playlists) re-raises instead of skipping to the next item.
    assert issubclass(CancelledError, DownloadCancelled)


def test_job_success(monkeypatch):
    monkeypatch.setattr(ytcore, "download", lambda url, out, **kw: 0)
    q = DownloadQueue(workers=1)
    job = q.add("u", "o")
    assert wait_for(lambda: job.is_finished)
    assert job.status is JobStatus.DONE and job.progress == 100.0
    q.shutdown()


def test_nonzero_return_code_is_failure(monkeypatch):
    monkeypatch.setattr(ytcore, "download", lambda url, out, **kw: 1)
    q = DownloadQueue(workers=1)
    job = q.add("u", "o")
    assert wait_for(lambda: job.is_finished)
    assert job.status is JobStatus.FAILED and "code 1" in job.error
    q.shutdown()


def test_exception_is_failure(monkeypatch):
    def boom(url, out, **kw):
        raise RuntimeError("nope")

    monkeypatch.setattr(ytcore, "download", boom)
    q = DownloadQueue(workers=1)
    job = q.add("u", "o")
    assert wait_for(lambda: job.is_finished)
    assert job.status is JobStatus.FAILED and job.error == "nope"
    q.shutdown()


def test_ids_unique_across_queues(monkeypatch):
    monkeypatch.setattr(ytcore, "download", lambda url, out, **kw: 0)
    q1, q2 = DownloadQueue(1), DownloadQueue(1)
    ids = [q1.add("a").id, q2.add("b").id, q1.add("c").id]
    assert len(set(ids)) == 3
    q1.shutdown()
    q2.shutdown()


def _blocking_download(started: threading.Event):
    """Fake download that keeps calling the progress hook until the hook raises."""

    def fake(url, out, progress_hook=None, **kw):
        started.set()
        for _ in range(500):
            progress_hook({"status": "downloading", "downloaded_bytes": 1, "total_bytes": 10})
            time.sleep(0.01)
        return 0

    return fake


def test_cancel_running_job(monkeypatch):
    started = threading.Event()
    monkeypatch.setattr(ytcore, "download", _blocking_download(started))
    q = DownloadQueue(workers=1)
    job = q.add("u", "o")
    assert started.wait(2)
    assert q.cancel(job.id) is False  # running: flag set, state flips when the hook raises
    assert wait_for(lambda: job.status is JobStatus.CANCELLED)
    q.shutdown()


def test_cancel_pending_job(monkeypatch):
    started = threading.Event()
    monkeypatch.setattr(ytcore, "download", _blocking_download(started))
    q = DownloadQueue(workers=1)
    first = q.add("a")
    second = q.add("b")
    assert started.wait(2)
    assert q.cancel(second.id) is True
    assert second.status is JobStatus.CANCELLED
    q.cancel(first.id)
    q.shutdown()


def test_shutdown_cancel_pending_also_stops_running_jobs(monkeypatch):
    # Regression: closing the window used to leave running downloads alive until they finished.
    started = threading.Event()
    monkeypatch.setattr(ytcore, "download", _blocking_download(started))
    q = DownloadQueue(workers=1)
    job = q.add("u", "o")
    assert started.wait(2)
    t0 = time.monotonic()
    q.shutdown(wait=True, cancel_pending=True)
    assert time.monotonic() - t0 < 2.0
    assert job.status is JobStatus.CANCELLED


def test_adopt_jobs_keeps_finished_history(monkeypatch):
    monkeypatch.setattr(ytcore, "download", lambda url, out, **kw: 0)
    old = DownloadQueue(1)
    job = old.add("u")
    assert wait_for(lambda: job.is_finished)
    new = DownloadQueue(2)
    new.adopt_jobs(old.jobs)
    assert [j.id for j in new.jobs] == [job.id]
    assert new.cancel(job.id) is False
    old.shutdown()
    new.shutdown()


def _run_fake_playlist(tmp_path, exc_type):
    """Run yt-dlp's real playlist loop (ignoreerrors=True); item 1 raises exc_type while 'downloading'."""
    import yt_dlp
    from yt_dlp.extractor.common import InfoExtractor

    seen: list[str] = []

    class PlaylistIE(InfoExtractor):
        _VALID_URL = r"fake:playlist"
        IE_NAME = "fakeplaylist"

        def _real_extract(self, url):
            entries = [{"_type": "url", "id": str(i), "url": f"fake:item{i}", "ie_key": "Item"} for i in (1, 2, 3)]
            return self.playlist_result(entries, "pl", "pl")

    class ItemIE(InfoExtractor):
        _VALID_URL = r"fake:item(?P<id>\d+)"
        IE_NAME = "fakeitem"

        def _real_extract(self, url):
            vid = self._match_id(url)
            return {"id": vid, "title": f"t{vid}", "url": "http://invalid.invalid/x.mp4", "ext": "mp4"}

    class FakeYDL(yt_dlp.YoutubeDL):
        def process_info(self, info_dict):
            seen.append(info_dict["id"])
            raise exc_type()

    opts = {"ignoreerrors": True, "quiet": True, "no_warnings": True, "outtmpl": str(tmp_path / "%(id)s.%(ext)s")}
    with FakeYDL(opts, auto_init=False) as ydl:
        ydl.add_info_extractor(PlaylistIE(ydl))
        ydl.add_info_extractor(ItemIE(ydl))
        try:
            ydl.download(["fake:playlist"])
        except DownloadCancelled:
            pass
    return seen


def test_playlist_cancel_stops_whole_download_with_real_yt_dlp(tmp_path):
    # New behaviour: CancelledError aborts the whole playlist.
    assert _run_fake_playlist(tmp_path, CancelledError) == ["1"]


def test_plain_exception_would_have_skipped_to_next_item(tmp_path):
    # Documents the old bug: a non-DownloadCancelled exception is swallowed by ignoreerrors.
    class OldCancelledError(Exception):
        pass

    assert _run_fake_playlist(tmp_path, OldCancelledError) == ["1", "2", "3"]


def test_pause_and_resume_in_place(monkeypatch):
    started = threading.Event()
    calls = 0

    def fake(url, out, progress_hook=None, **kw):
        nonlocal calls
        calls += 1
        if calls == 1:
            started.set()
            for _ in range(500):
                progress_hook({"status": "downloading", "downloaded_bytes": 5, "total_bytes": 10})
                time.sleep(0.01)
            return 0
        progress_hook({"status": "finished"})
        return 0

    monkeypatch.setattr(ytcore, "download", fake)
    q = DownloadQueue(workers=1)
    job = q.add("u", "o")
    assert started.wait(2)
    q.pause(job.id)
    assert wait_for(lambda: job.status is JobStatus.PAUSED)
    assert len(q.jobs) == 1

    assert q.resume(job.id) is True
    assert wait_for(lambda: job.status is JobStatus.DONE)
    assert len(q.jobs) == 1  # same job reused in place
    q.shutdown()


def test_retry_reuses_same_job_in_place(monkeypatch):
    attempt = 0

    def flaky(url, out, **kw):
        nonlocal attempt
        attempt += 1
        if attempt == 1:
            raise RuntimeError("network dropped")
        return 0

    monkeypatch.setattr(ytcore, "download", flaky)
    q = DownloadQueue(workers=1)
    job = q.add("u", "o")
    assert wait_for(lambda: job.status is JobStatus.FAILED)
    orig_id = job.id

    assert q.retry(orig_id) is True
    assert wait_for(lambda: job.status is JobStatus.DONE)
    assert len(q.jobs) == 1
    assert q.jobs[0].id == orig_id
    q.shutdown()


def test_pause_all_and_resume_all(monkeypatch):
    started = threading.Event()
    release = threading.Event()

    def fake(url, out, progress_hook=None, **kw):
        started.set()
        for _ in range(500):
            progress_hook({"status": "downloading", "downloaded_bytes": 1, "total_bytes": 10})
            if release.is_set():
                return 0
            time.sleep(0.01)
        return 0

    monkeypatch.setattr(ytcore, "download", fake)
    q = DownloadQueue(workers=1)
    j1 = q.add("a")
    j2 = q.add("b")
    assert started.wait(2)
    q.pause_all()
    assert wait_for(lambda: j1.status is JobStatus.PAUSED and j2.status is JobStatus.PAUSED)

    release.set()
    q.resume_all()
    assert wait_for(lambda: j1.status is JobStatus.DONE and j2.status is JobStatus.DONE)
    assert len(q.jobs) == 2
    q.shutdown()


def test_resume_all_does_not_restart_skipped_jobs(monkeypatch):
    monkeypatch.setattr(ytcore, "download", lambda url, out, **kw: 0)
    q = DownloadQueue(workers=1)
    skipped = q.add("skip-me", "o", hold=True)
    q.resume_all()
    time.sleep(0.05)
    assert skipped.status is JobStatus.HELD
    q.shutdown()


def test_remove_finished_drops_jobs_and_counts(monkeypatch):
    monkeypatch.setattr(ytcore, "download", lambda url, out, **kw: 1)
    q = DownloadQueue(workers=1)
    job = q.add("u", "o")
    assert wait_for(lambda: job.is_finished)
    assert q.counts()[JobStatus.FAILED] == 1
    assert q.remove_finished() == [job.id]
    assert q.jobs == [] and q.counts()[JobStatus.FAILED] == 0
    assert q.retry(job.id) is False  # cleared jobs can no longer be resurrected
    q.shutdown()


@pytest.mark.parametrize("action", ["pause", "cancel"])
def test_completed_download_wins_over_late_pause_or_cancel(monkeypatch, action):
    # Regression: pause/cancel clicked during merge (no progress hook) used to hide a finished download.
    started, release = threading.Event(), threading.Event()

    def fake(url, out, **kw):
        started.set()
        release.wait(2)
        return 0

    monkeypatch.setattr(ytcore, "download", fake)
    q = DownloadQueue(workers=1)
    job = q.add("u", "o")
    assert started.wait(2)
    getattr(job, action)()
    release.set()
    assert wait_for(lambda: job.status is JobStatus.DONE)
    q.shutdown()


def test_failed_job_reports_ytdlp_error_messages(monkeypatch):
    def fake(url, out, error_sink=None, **kw):
        error_sink("ERROR: [youtube] abc: Video unavailable")
        error_sink("ERROR: [youtube] abc: Video unavailable")  # duplicates collapse
        error_sink("ERROR: [youtube] def: Private video")
        return 1

    monkeypatch.setattr(ytcore, "download", fake)
    q = DownloadQueue(workers=1)
    job = q.add("u", "o")
    assert wait_for(lambda: job.is_finished)
    assert job.status is JobStatus.FAILED
    assert job.error.count("Video unavailable") == 1
    assert "Private video" in job.error and "exit code 1" in job.error
    q.shutdown()


def test_workers_property(monkeypatch):
    q = DownloadQueue(workers=4)
    assert q.workers == 4
    q.shutdown()


def test_job_settle_clears_transfer_stats():
    from dlqueue import Job, JobStatus

    job = Job(id=999, url="u", output_dir="o", speed=1.0, eta=2.0)
    job._settle(JobStatus.PAUSED, "Paused")
    assert (job.status, job.stage, job.speed, job.eta) == (JobStatus.PAUSED, "Paused", None, None)


def test_unfinished_jobs_roundtrip_as_paused():
    from dlqueue import Job, JobStatus

    job = Job(id=1, url="https://x/y", output_dir="out", options={"max_height": 720}, progress=42.0)
    clone = Job.from_dict(job.to_dict())
    assert clone.id != job.id
    assert clone.status is JobStatus.PAUSED
    assert (clone.url, clone.output_dir, clone.options, clone.progress) == (
        "https://x/y", "out", {"max_height": 720}, 42.0,
    )


def test_partial_playlist_selection_uses_autonumber_for_progress(monkeypatch):
    # Items 5 and 9 of 50 selected: yt-dlp reports playlist_index=5 but playlist_autonumber=1, n_entries=2.
    def fake_download(url, out, progress_hook=None, **kw):
        progress_hook(
            {
                "status": "downloading",
                "downloaded_bytes": 50,
                "total_bytes": 100,
                "info_dict": {"playlist_index": 5, "playlist_autonumber": 1, "n_entries": 2},
            }
        )
        return 0

    monkeypatch.setattr(ytcore, "download", fake_download)
    q = DownloadQueue(workers=1)
    seen = []
    q._on_update = lambda j: seen.append(j.progress)
    job = q.add("u", "o")
    assert wait_for(lambda: job.is_finished)
    assert (job.index, job.total) == (1, 2)
    assert (job.downloaded_bytes, job.total_bytes, job.total_bytes_estimated) == (50, 100, False)
    assert 25.0 in seen  # (0 + 0.5) / 2
    q.shutdown()


def test_progress_does_not_reset_between_video_and_audio_streams(monkeypatch):
    # Regression: "finished" fires per stream; progress used to jump to 100% after the video
    # stream and then fall back to ~0% when the audio stream started.
    seen = []
    info = {"id": "abc", "requested_formats": [{}, {}]}

    def fake(url, out, progress_hook=None, **kw):
        progress_hook({"status": "downloading", "downloaded_bytes": 10, "total_bytes": 10, "info_dict": info})
        progress_hook({"status": "finished", "info_dict": info})  # video done
        seen.append(("after video", q.jobs[0].progress, q.jobs[0].stage))
        progress_hook({"status": "downloading", "downloaded_bytes": 5, "total_bytes": 10, "info_dict": info})
        seen.append(("audio half", q.jobs[0].progress, q.jobs[0].stage))
        progress_hook({"status": "finished", "info_dict": info})  # audio done
        seen.append(("after audio", q.jobs[0].progress, q.jobs[0].stage))
        return 0

    monkeypatch.setattr(ytcore, "download", fake)
    q = DownloadQueue(workers=1)
    q.add("u", "o")
    assert wait_for(lambda: q.jobs[0].is_finished)
    q.shutdown()
    (_, p1, s1), (_, p2, _), (_, p3, s3) = seen
    assert p1 == 50.0 and s1 == "Downloading"
    assert p2 == 75.0  # monotonic, never back towards 0
    assert p3 == 100.0 and s3 == "Post-processing"


def test_proxy_credentials_are_not_persisted():
    from dlqueue import Job

    job = Job(id=1, url="https://x/y", output_dir="out", options={"proxy": "http://u:p@h:1", "max_height": 720})
    assert "proxy" not in job.to_dict()["options"]
    assert job.to_dict()["options"]["max_height"] == 720


def test_job_collects_ytdlp_output_lines(monkeypatch):
    def fake_download(url, out, log_sink=None, **kw):
        log_sink("[youtube] Extracting URL")
        log_sink("[download] 100% of 1MiB")
        return 0

    monkeypatch.setattr(ytcore, "download", fake_download)
    q = DownloadQueue(workers=1)
    job = q.add("u", "o")
    assert wait_for(lambda: job.is_finished)
    assert list(job.output) == ["[youtube] Extracting URL", "[download] 100% of 1MiB"]


def test_job_output_snapshot_and_restored_types_are_safe():
    from dlqueue import Job

    job = Job(id=99, url="u", output_dir="o")
    job.append_output("one")
    assert job.output_snapshot() == ["one"]

    restored = Job.from_dict({
        "url": "https://x/y", "output_dir": "out", "label": 3,
        "options": "bad", "title": 4, "progress": 150,
        "index": "2", "total": "bad",
    })
    assert restored.label is None
    assert restored.title is None
    assert restored.options == {}
    assert restored.progress == 100.0
    assert restored.index == 2
    assert restored.total is None


def test_remove_keeps_active_jobs(monkeypatch):
    gate = threading.Event()
    monkeypatch.setattr(ytcore, "download", lambda url, out, **kw: gate.wait(5) and 0)
    q = DownloadQueue(workers=1)
    running = q.add("u1", "o")
    assert wait_for(lambda: running.status is JobStatus.RUNNING)
    assert q.remove([running.id]) == []  # running jobs stay
    gate.set()
    assert wait_for(lambda: running.is_finished)
    assert q.remove([running.id]) == [running.id]
    assert q.jobs == []


def test_set_option_only_for_jobs_that_have_not_run_or_finished(monkeypatch):
    gate = threading.Event()
    monkeypatch.setattr(ytcore, "download", lambda url, out, **kw: gate.wait(5) and 0)
    q = DownloadQueue(workers=1)
    running = q.add("u1", "o")
    waiting = q.add("u2", "o")
    assert wait_for(lambda: running.status is JobStatus.RUNNING)
    assert q.set_option(running.id, "custom_filename", "x") is False
    assert q.set_option(waiting.id, "custom_filename", "My Name") is True
    assert waiting.options["custom_filename"] == "My Name"
    assert q.set_option(waiting.id, "custom_filename", None) is True
    assert "custom_filename" not in waiting.options
    assert q.set_option(9999, "k", 1) is False
    gate.set()
    q.shutdown()  # let "u2" finish now; otherwise it runs later, inside whichever test patched download next


# ----- "do not download" (HELD) -----
def _blocked_queue(monkeypatch):
    """A one-worker queue whose first job blocks, so later jobs stay PENDING."""
    release = threading.Event()
    started = []

    def fake(url, out, **kw):
        started.append(url)
        release.wait(5)
        return 0

    monkeypatch.setattr(ytcore, "download", fake)
    q = DownloadQueue(workers=1)
    blocker = q.add("blocker", "o")
    assert wait_for(lambda: blocker.status is JobStatus.RUNNING)
    return q, release, started


def test_add_with_hold_lists_the_job_but_never_runs_it(monkeypatch):
    started = []
    monkeypatch.setattr(ytcore, "download", lambda url, out, **kw: started.append(url) or 0)
    q = DownloadQueue(workers=1)
    job = q.add("held-url", "o", hold=True, max_height=720)
    assert job.status is JobStatus.HELD and job.options == {"max_height": 720}
    time.sleep(0.1)
    assert "held-url" not in started and not job.is_finished
    q.shutdown()


def test_release_runs_a_held_job(monkeypatch):
    monkeypatch.setattr(ytcore, "download", lambda url, out, **kw: 0)
    q = DownloadQueue(workers=1)
    job = q.add("u", "o", hold=True)
    assert q.release(job.id) is True
    assert wait_for(lambda: job.status is JobStatus.DONE)
    assert q.release(job.id) is False  # not held any more
    q.shutdown()


def test_hold_a_waiting_job_keeps_it_from_starting(monkeypatch):
    q, release, started = _blocked_queue(monkeypatch)
    job = q.add("later", "o")
    assert q.hold(job.id) is True
    assert job.status is JobStatus.HELD
    release.set()
    time.sleep(0.15)
    assert started == ["blocker"] and job.status is JobStatus.HELD
    q.shutdown()


def test_hold_refuses_running_done_and_held_jobs(monkeypatch):
    q, release, _ = _blocked_queue(monkeypatch)
    running = q.jobs[0]
    assert q.hold(running.id) is False
    release.set()
    assert wait_for(lambda: running.status is JobStatus.DONE)
    assert q.hold(running.id) is False
    held = q.add("u", "o", hold=True)
    assert q.hold(held.id) is False
    assert q.hold(99999) is False
    q.shutdown()


def test_hold_works_on_failed_and_paused_jobs_and_release_resubmits(monkeypatch):
    monkeypatch.setattr(ytcore, "download", lambda url, out, **kw: 1)
    q = DownloadQueue(workers=1)
    job = q.add("u", "o")
    assert wait_for(lambda: job.status is JobStatus.FAILED)
    assert q.hold(job.id) is True and job.error is None
    monkeypatch.setattr(ytcore, "download", lambda url, out, **kw: 0)
    assert q.release(job.id) is True
    assert wait_for(lambda: job.status is JobStatus.DONE)
    q.shutdown()


def test_held_jobs_are_not_finished_are_snapshotted_and_restored_as_held(monkeypatch):
    from dlqueue import Job

    monkeypatch.setattr(ytcore, "download", lambda url, out, **kw: 0)
    q = DownloadQueue(workers=1)
    job = q.add("u", "o", hold=True)
    assert q.remove_finished() == []
    snap = q.unfinished_snapshot()
    assert [d["held"] for d in snap] == [True]
    restored = Job.from_dict(snap[0])
    assert restored.status is JobStatus.HELD
    assert Job.from_dict({**snap[0], "held": False}).status is JobStatus.PAUSED
    assert q.counts()[JobStatus.HELD] == 1
    assert q.remove([job.id]) == [job.id]  # held jobs can be removed
    q.shutdown()


def test_cancel_all_cancels_held_jobs_and_adopt_keeps_them(monkeypatch):
    monkeypatch.setattr(ytcore, "download", lambda url, out, **kw: 0)
    q = DownloadQueue(workers=1)
    job = q.add("u", "o", hold=True)
    q.cancel_all()
    assert job.status is JobStatus.CANCELLED
    q.shutdown()
    q2 = DownloadQueue(workers=1)
    from dlqueue import Job

    held = Job.from_dict({"url": "u", "held": True})
    q2.adopt_jobs([held])
    assert q2.jobs == [held]
    q2.shutdown()


# ----- playlist size tracker -----
def test_playlist_size_tracker_refines_estimates_with_actual_sizes():
    from dlqueue import PlaylistSizeTracker

    tracker = PlaylistSizeTracker(
        durations=[60, 120, None],
        estimates=[600, 1200, 900],  # unknown duration used the 90s average
    )
    assert tracker.downloaded_so_far() == 0
    assert tracker.estimated_total(3) == 2700

    tracker.note_current(1, 250, 500)  # real total replaces the 600 guess
    assert tracker.downloaded_so_far() == 250
    assert tracker.estimated_total(3) == 2600
    tracker.note_finished(1, 500, 500)
    tracker.note_current(2, 300, 1500)
    assert tracker.downloaded_so_far() == 800
    assert tracker.estimated_total(3) == 2900

    # Item 2 is skipped/unavailable: only arrived bytes settle, estimate drops.
    tracker.note_current(3, 0, 900)
    assert tracker.completed[2] == 300
    assert tracker.estimated_total(3) == 1700


def test_playlist_size_tracker_no_basis_and_audio_output_scaling():
    from dlqueue import PlaylistSizeTracker

    tracker = PlaylistSizeTracker(durations=[None, None], estimates=[None, None])
    assert tracker.estimated_total(2) is None  # no invented total
    tracker.note_current(1, 100, 1000)
    assert tracker.downloaded_so_far() == 100
    assert tracker.estimated_total(2) == 2000  # average actual fills the rest

    audio = PlaylistSizeTracker(durations=[100, 100], estimates=[2_400_000, 2_400_000], audio_only=True)
    audio.note_current(1, 500, 1000)  # half the source stream downloaded
    assert audio.current_total == 2_400_000  # 192 kbps output, not source size
    assert audio.downloaded_so_far() == 1_200_000


def test_playlist_size_and_schedule_survive_job_roundtrip():
    from datetime import datetime, timedelta

    from dlqueue import Job, PlaylistSizeTracker, Schedule

    tracker = PlaylistSizeTracker(durations=[60, 60], estimates=[600, 600], completed={1: 500})
    schedule = Schedule.once(datetime.now() + timedelta(days=1))
    job = Job(
        id=1,
        url="https://x/pl",
        output_dir="out",
        options={"playlist": True},
        index=2,
        total=2,
        playlist_size=tracker,
        schedule=schedule,
    )
    job._settle(JobStatus.SCHEDULED, "Scheduled")
    clone = Job.from_dict(job.to_dict())
    assert clone.status is JobStatus.SCHEDULED
    assert clone.schedule == schedule
    assert clone.playlist_size is not None
    assert clone.playlist_size.completed == {1: 500}
    assert clone.playlist_size.estimated_total(2) == 1100


# ----- scheduling -----
def test_daily_window_logic_crossing_midnight():
    from datetime import datetime

    from dlqueue import Schedule, daily_window_contains, next_daily_window_start

    schedule = Schedule.daily("23:00", "07:00")
    assert daily_window_contains(schedule, datetime(2026, 1, 1, 23, 30))
    assert daily_window_contains(schedule, datetime(2026, 1, 2, 6, 59))
    assert not daily_window_contains(schedule, datetime(2026, 1, 2, 7, 0))
    assert not daily_window_contains(schedule, datetime(2026, 1, 2, 12, 0))
    assert next_daily_window_start(schedule, datetime(2026, 1, 2, 12, 0)) == datetime(2026, 1, 2, 23, 0)
    assert next_daily_window_start(schedule, datetime(2026, 1, 2, 6, 0)) == datetime(2026, 1, 1, 23, 0)

    day = Schedule.daily("02:00", "07:00")
    assert daily_window_contains(day, datetime(2026, 1, 1, 2, 0))
    assert not daily_window_contains(day, datetime(2026, 1, 1, 7, 0))
    with pytest.raises(ValueError):
        Schedule.daily("02:00", "02:00")


def test_one_off_schedule_waits_then_tick_starts_it(monkeypatch):
    from datetime import datetime, timedelta

    from dlqueue import Schedule

    started = []
    monkeypatch.setattr(ytcore, "download", lambda url, out, **kw: started.append(url) or 0)
    q = DownloadQueue(workers=1)
    now = datetime(2026, 1, 1, 12, 0)
    job = q.add("later", "o", schedule=Schedule.once(now + timedelta(hours=2)), now=now)
    assert job.status is JobStatus.SCHEDULED and "starts 2026-01-01 14:00" in job.stage
    assert q.tick_schedule(now + timedelta(hours=1)) == []
    time.sleep(0.05)
    assert started == []
    # Overdue at launch/tick: starts, and the one-off schedule is spent.
    assert q.tick_schedule(now + timedelta(hours=3)) == [job.id]
    assert wait_for(lambda: job.status is JobStatus.DONE)
    assert started == ["later"] and job.schedule is None
    q.shutdown()


def test_daily_window_pauses_at_end_and_resumes_next_window(monkeypatch):
    from datetime import datetime

    from dlqueue import Schedule

    started = threading.Event()
    calls = 0

    def fake(url, out, progress_hook=None, **kw):
        nonlocal calls
        calls += 1
        if calls == 1:
            started.set()
            for _ in range(500):
                progress_hook({"status": "downloading", "downloaded_bytes": 1, "total_bytes": 10})
                time.sleep(0.01)
            return 0
        return 0

    monkeypatch.setattr(ytcore, "download", fake)
    clock = [datetime(2026, 1, 1, 3, 0)]
    q = DownloadQueue(workers=1, now_provider=lambda: clock[0])
    job = q.add("night", "o", schedule=Schedule.daily("02:00", "07:00"), now=clock[0])
    assert started.wait(2)
    clock[0] = datetime(2026, 1, 1, 7, 0)
    q.tick_schedule(clock[0])  # window ends
    assert wait_for(lambda: job.status is JobStatus.SCHEDULED)
    assert job.schedule is not None and not job.schedule_manual_pause
    clock[0] = datetime(2026, 1, 1, 12, 0)
    q.tick_schedule(clock[0])  # still outside: no resume
    time.sleep(0.05)
    assert job.status is JobStatus.SCHEDULED and calls == 1
    clock[0] = datetime(2026, 1, 2, 2, 0)
    q.tick_schedule(clock[0])  # next window
    assert wait_for(lambda: job.status is JobStatus.DONE)
    assert calls == 2 and job.schedule is None
    q.shutdown()


def test_manual_pause_of_scheduled_job_blocks_auto_resume(monkeypatch):
    from datetime import datetime

    from dlqueue import Schedule

    started = threading.Event()
    calls = 0

    def fake(url, out, progress_hook=None, **kw):
        nonlocal calls
        calls += 1
        started.set()
        for _ in range(500):
            progress_hook({"status": "downloading", "downloaded_bytes": 1, "total_bytes": 10})
            time.sleep(0.01)
        return 0

    monkeypatch.setattr(ytcore, "download", fake)
    clock = [datetime(2026, 1, 1, 3, 0)]
    q = DownloadQueue(workers=1, now_provider=lambda: clock[0])
    job = q.add("night", "o", schedule=Schedule.daily("02:00", "07:00"), now=clock[0])
    assert started.wait(2)
    q.pause(job.id)  # manual pause
    assert wait_for(lambda: job.status is JobStatus.PAUSED)
    assert job.schedule_manual_pause is True
    assert q.resume(job.id) is False  # plain resume would fight the schedule
    clock[0] = datetime(2026, 1, 2, 3, 0)
    q.tick_schedule(clock[0])  # next window: still no auto-resume
    time.sleep(0.05)
    assert job.status is JobStatus.PAUSED and calls == 1
    # Start Now clears the schedule and runs immediately.
    monkeypatch.setattr(ytcore, "download", lambda url, out, **kw: 0)
    assert q.start_now(job.id) is True
    assert wait_for(lambda: job.status is JobStatus.DONE)
    assert job.schedule is None and not job.schedule_manual_pause
    q.shutdown()


def test_schedule_controls_hold_cancel_and_reschedule(monkeypatch):
    from datetime import datetime, timedelta

    from dlqueue import Schedule

    monkeypatch.setattr(ytcore, "download", lambda url, out, **kw: 0)
    q = DownloadQueue(workers=1)
    now = datetime(2026, 1, 1, 12, 0)
    job = q.add("u", "o", hold=True)
    assert q.schedule_job(job.id, Schedule.once(now + timedelta(hours=1)), now=now) is True
    assert job.status is JobStatus.SCHEDULED
    assert q.cancel_schedule(job.id) is True
    assert job.status is JobStatus.HELD and job.schedule is None
    assert q.schedule_job(job.id, Schedule.daily("02:00", "07:00"), now=now) is True
    assert job.status is JobStatus.SCHEDULED and "next 2026-01-02 02:00" in job.stage
    assert q.hold(job.id) is True  # manual hold clears the schedule
    assert job.status is JobStatus.HELD and job.schedule is None
    q.shutdown()
