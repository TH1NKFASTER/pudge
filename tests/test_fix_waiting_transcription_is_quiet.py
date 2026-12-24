"""An audiobook waiting to be transcribed (on battery, a video open, other heavy work) says why
once. Its unchanged state was written to the library four times a second for as long as it
waited, a night on battery for example. Invented data only.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from test_v158_audiobook_queue_identity_cleanup import _put_audio, _service


class _Scheduler:
    def __init__(self) -> None:
        self.reasons = ["energy_saving"] * 6 + [None] * 5
        self.leases = [None] * 4

    def background_wait_reason(self, **_kwargs):
        return self.reasons.pop(0) if self.reasons else None

    def acquire_heavy(self, *_args, **_kwargs):
        return self.leases.pop(0) if self.leases else SimpleNamespace(release=lambda: None)


def test_a_waiting_transcription_writes_its_state_once_per_reason(tmp_path: Path, monkeypatch) -> None:
    service = _service(tmp_path)
    book = _put_audio(service, tmp_path / "book.m4b", "Invented Book")
    service.work_scheduler = _Scheduler()
    service.TRANSCRIPTION_WAIT_SECONDS = 0.001
    written, ran = [], []
    real = service._set_transcription_job
    monkeypatch.setattr(
        service,
        "_set_transcription_job",
        lambda number, payload: (
            written.append((payload.get("phase"), payload.get("wait_reason"))) or real(number, payload)
        ),
    )
    monkeypatch.setattr(service, "_transcribe_worker", lambda number, *_a, **_k: ran.append(number))
    import threading

    service._transcription_events[book] = threading.Event()
    service._transcription_queue = [book]
    service._transcription_dispatch_loop()

    assert ran == [book]
    assert written == [("waiting_for_policy", "energy_saving"), ("waiting_for_worker", "heavy_work")]
    assert service._transcription_jobs[book]["wait_reason"] == "heavy_work"


def test_a_cancelled_one_stops_waiting(tmp_path: Path, monkeypatch) -> None:
    import threading

    service = _service(tmp_path)
    book = _put_audio(service, tmp_path / "book.m4b", "Invented Book")
    service.work_scheduler = _Scheduler()
    service.TRANSCRIPTION_WAIT_SECONDS = 30.0
    done, cancel = threading.Event(), threading.Event()
    service._transcription_events[book], service._transcription_cancel_events[book] = done, cancel
    service._transcription_queue = [book]
    ran: list[int] = []
    monkeypatch.setattr(service, "_transcribe_worker", lambda number, *_a, **_k: ran.append(number))
    worker = threading.Thread(target=service._transcription_dispatch_loop, daemon=True)
    worker.start()
    service.cancel_transcription(book)
    worker.join(5)
    assert not worker.is_alive() and done.is_set() and ran == []
