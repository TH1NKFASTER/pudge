"""The Mac's Jiten / jpdb key goes to the paired phone for study without the Mac.

The study options say which keys the Mac has (a fingerprint, never the key); a paired phone
asks for one over its paired, pinned connection (``study/key``) and keeps it in its Keychain:
by itself once per launch when it has none, again when the Mac's key changed, and with "Use
the Mac's key" in Settings. A key typed or removed on the phone stays so. The key is never
logged. Invented keys only.
"""

from __future__ import annotations

import logging
import re
from types import SimpleNamespace

import pytest
from source_policy import source
from test_iphone_media import _api, service  # noqa: F401 - service is a fixture

from pudge.iphone_media import MediaError
from pudge.review_providers import credential_account_key


def _with_keys(jiten: str = "", jpdb: str = "", logger=None):
    return _api(
        light_novels=SimpleNamespace(
            settings=lambda: SimpleNamespace(
                study_backend="jiten", review_mode="native", jiten_api_key=jiten, jpdb_api_token=jpdb
            )
        ),
        study_decks=lambda backend: [],
        study_deck_preference=lambda backend: {"deck_id": ""},
        logger=logger,
    )


def test_the_options_say_which_keys_the_mac_has(service):  # noqa: F811
    service.api = _with_keys(jiten="sample-jiten-key")
    keys = service.media.study_options()["macKeys"]
    assert keys == {"jiten": credential_account_key("jiten", "sample-jiten-key"), "jpdb": ""}
    assert "sample-jiten-key" not in str(keys)


def test_a_paired_phone_gets_the_key_and_it_is_never_logged(service, caplog):  # noqa: F811
    logger = logging.getLogger("pudge-test-study-key")
    service.api = _with_keys(jiten="  sample-jiten-key ", logger=logger)
    with caplog.at_level(logging.INFO, logger="pudge-test-study-key"):
        answer = service.media.handle(
            "POST", "/api/v2/media/study/key", {}, lambda: {"provider": "jiten"}, device="device-1234567890"
        )
    assert answer == {
        "provider": "jiten",
        "key": "sample-jiten-key",
        "fingerprint": credential_account_key("jiten", "sample-jiten-key"),
    }
    assert "iphone_study_key_sent provider=jiten" in caplog.text and "sample-jiten-key" not in caplog.text
    with pytest.raises(MediaError, match="no jpdb key"):
        service.media.handle("POST", "/api/v2/media/study/key", {}, lambda: {"provider": "jpdb"})
    with pytest.raises(MediaError):
        service.media.handle("POST", "/api/v2/media/study/key", {}, lambda: {"provider": "other"})


def _flat(path: str, start: str, end: str | None = None) -> str:
    text = source(path)
    at = text.index(start)
    return re.sub(r"\s+", " ", text[at : text.index(end, at)] if end else text[at:])


def test_the_phone_copies_the_macs_keys_once_per_launch_and_again_when_changed():
    model = _flat(
        "ios/Pudge/App/PudgeModel.swift", "Task { await media.resumeInterruptedDownloads() }", "await sync()"
    )
    assert "Task { await media.syncMacKeys() }" in model
    media = _flat(
        "ios/Pudge/Features/Media/MediaModel.swift",
        "func copyMacKey(",
        "/// Jiten / jpdb asked by this device itself",
    )
    assert (
        'connection().media("study/key", post: Request(provider: provider.rawValue), as: Answer.self)'
        in media
    )
    assert "try KeychainStore.save(provider.keychainKey, key)" in media
    assert "if directKey(provider) == nil || (copied != nil && copied != macPrint) {" in media
    assert "!UserDefaults.standard.bool(forKey: Self.macKeyOptOutKey(provider))" in media
    assert 'AppLog.write("study", "\\(provider.title) key copied from the Mac")' in media
    saved = _flat("ios/Pudge/Features/Media/MediaModel.swift", "func saveDirectKey(", "func macHasKey(")
    assert "UserDefaults.standard.set(value.isEmpty, forKey: Self.macKeyOptOutKey(provider))" in saved
    settings = _flat("ios/Pudge/UI/SettingsScreen.swift", "struct DirectKeyRow: View {")
    assert 'Button("Use the Mac\'s key") { Task { await copy() } }' in settings
