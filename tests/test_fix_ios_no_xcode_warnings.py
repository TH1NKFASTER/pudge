"""The iPhone app builds without Xcode warnings of its own (Swift; runs only in Xcode on the Mac).

Six warnings stood in the issue list: three APIs deprecated since iOS 15/16 (chapter titles of
an imported audiobook, the paired Mac's certificate) and three delegate conformances that cross
into main-actor code (an error in the Swift 6 language mode). New real warnings got lost among
them. The deprecated calls are gone and those delegates are main-thread (@preconcurrency)
conformances: NetService and UIKit call them on the main thread.
"""

from __future__ import annotations

import re

from source_policy import sources

DEPRECATED = {
    "chapterMetadataGroups(bestMatchingPreferredLanguages:": "loadChapterMetadataGroups",
    "SecTrustGetCertificateAtIndex(": "SecTrustCopyCertificateChain",
    ".stringValue ?? ": "load(.stringValue)",
}
MAIN_THREAD_DELEGATES = ("NetServiceBrowserDelegate", "NetServiceDelegate", "UIEditMenuInteractionDelegate")


def test_no_deprecated_calls_in_the_app() -> None:
    swift = sources("ios/Pudge/**/*.swift")
    found = [
        f"{path}: {old} (use {new})"
        for path, text in swift.items()
        for old, new in DEPRECATED.items()
        if old in text
    ]
    assert found == []


def test_main_thread_delegates_are_marked_as_such() -> None:
    swift = sources("ios/Pudge/**/*.swift")
    for path, text in swift.items():
        for line in text.splitlines():
            if not re.match(r"\s*(?:final\s+)?class\s+\w+\s*:", line):
                continue
            for protocol in MAIN_THREAD_DELEGATES:
                if re.search(rf"\b{protocol}\b", line):
                    assert f"@preconcurrency {protocol}" in line, f"{path}: {line.strip()}"
