"""A book listened to only on the iPhone showed "Different position on iPhone" on the Mac.

The phone's saves of one listening session were sent after its next session had begun (the
older session's last save carried an older revision): the Mac kept it as a conflict between
the phone and itself. One device plays one book at a time, so its newer save is the place and
an older one arriving late is outdated; candidates are other devices' places only (as the
protocol says). Conflicts kept before this are not offered either. Invented data only.
"""

from __future__ import annotations

import json
import uuid

from test_iphone_audio_repository import archived, checkpoint, service  # noqa: F401


def _save(manifest, device, *, base, position, observed, reason="periodic"):
    return {
        **checkpoint(manifest, device, base=base, position=position, reason=reason),
        "observedAt": observed,
    }


def test_a_newer_session_of_the_same_phone_takes_the_place(service):  # noqa: F811
    phone, manifest = archived(service)
    asset = manifest["assetId"]
    first = _save(manifest, phone, base=0, position=10000, observed=1_000_000)
    assert service.record_checkpoint(phone, first)["status"] == "accepted"
    # The next session began before the phone heard of revision 1.
    later = _save(manifest, phone, base=0, position=30000, observed=2_000_000)
    receipt = service.record_checkpoint(phone, later)
    assert receipt["status"] == "accepted" and receipt["revision"] == 2
    progress = service.progress(asset)
    assert progress["selected"]["positionMs"] == 30000 and progress["conflicts"] == []
    assert service.phone_position_choices(progress) == []


def test_an_older_save_of_the_same_phone_sent_late_is_outdated(service):  # noqa: F811
    phone, manifest = archived(service)
    asset = manifest["assetId"]
    service.record_checkpoint(phone, _save(manifest, phone, base=0, position=30000, observed=2_000_000))
    late = _save(manifest, phone, base=0, position=10000, observed=1_500_000, reason="stop")
    assert service.record_checkpoint(phone, late)["status"] == "outdated"
    progress = service.progress(asset)
    assert progress["selected"]["positionMs"] == 30000 and progress["conflicts"] == []


def test_another_device_still_makes_a_conflict(service):  # noqa: F811
    phone, manifest = archived(service)
    service.record_checkpoint(phone, _save(manifest, phone, base=0, position=30000, observed=2_000_000))
    mac = _save(manifest, "mac", base=0, position=5000, observed=3_000_000, reason="pause")
    assert service.record_checkpoint("mac", mac)["status"] == "conflict"
    assert [item["positionMs"] for item in service.progress(manifest["assetId"])["conflicts"]] == [5000]


def test_a_conflict_kept_before_with_the_phone_itself_is_not_offered(service):  # noqa: F811
    phone, manifest = archived(service)
    asset = manifest["assetId"]
    service.record_checkpoint(phone, _save(manifest, phone, base=0, position=30000, observed=2_000_000))
    own = _save(manifest, phone, base=0, position=10000, observed=1_000_000, reason="stop")
    other = _save(manifest, "mac", base=0, position=5000, observed=1_000_000, reason="pause")
    with service.db.connect() as conn:
        conn.execute(
            "UPDATE iphone_progress SET conflicts=? WHERE asset=?",
            (json.dumps([{**own, "receivedAt": 1}, {**other, "receivedAt": 2}]), asset),
        )
    progress = service.progress(asset)
    assert [item["deviceId"] for item in progress["conflicts"]] == ["mac"]
    # The phone's next save drops its own older candidate from the stored list too.
    service.record_checkpoint(
        phone,
        {
            **_save(manifest, phone, base=1, position=31000, observed=2_100_000),
            "playbackSessionId": str(uuid.uuid4()),
        },
    )
    with service.db.connect() as conn:
        stored = json.loads(
            conn.execute("SELECT conflicts FROM iphone_progress WHERE asset=?", (asset,)).fetchone()[0]
        )
    assert [item["deviceId"] for item in stored] == ["mac"]
