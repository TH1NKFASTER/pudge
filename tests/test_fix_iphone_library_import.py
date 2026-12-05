"""EPUB and CBZ files added from the iPhone go into the Mac's library.

The phone picks a file in Files and sends it in chunks (as a book's archive): the Mac checks
its size and SHA-256 and adds it as a file dropped on its window is: an EPUB as a light
novel (a title already in the library with other contents is kept beside it: the phone
cannot answer the window's question), a CBZ as a manga volume kept in Pudge's manga imports
folder. A cut upload goes on from what arrived. Invented files only.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import ssl
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest

from pudge.database import Database


def _service(tmp_path: Path):
    from pudge.iphone_service import IPhoneService

    return IPhoneService(Database(tmp_path / "db.sqlite"), tmp_path / "mobile")


def _plan(service, device: str, data: bytes, name: str = "Sample Volume 1.epub") -> dict:
    return service.begin_library_import(
        device, {"fileName": name, "sizeBytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
    )


def test_a_file_sent_in_chunks_is_checked_and_imported(tmp_path, monkeypatch) -> None:
    service = _service(tmp_path)
    device = str(uuid.uuid4())
    data = b"PK\x03\x04" + b"x" * 5000
    seen: list[tuple[str, bytes]] = []

    def imported(path: Path) -> dict:
        seen.append((path.name, path.read_bytes()))
        return {"imports": [{"kind": "light_novel", "title": "Sample", "status": "new"}], "failed": []}

    monkeypatch.setattr(service.media, "import_library_file", imported)
    plan = _plan(service, device, data)
    assert plan["offset"] == 0
    assert service.library_import_chunk(device, plan["importId"], 0, data[:3000]) == {"offset": 3000}
    # Cut here: asking again goes on from what arrived.
    assert _plan(service, device, data)["offset"] == 3000
    assert service.library_import_chunk(device, plan["importId"], 0, data[:3000]) == {"offset": 3000}
    assert service.library_import_chunk(device, plan["importId"], 3000, data[3000:]) == {"offset": len(data)}
    result = service.commit_library_import(device, plan["importId"])
    assert result["imports"][0]["title"] == "Sample"
    assert seen == [("Sample Volume 1.epub", data)]  # the file's own name and bytes
    assert not list((service.root / "staging").glob("import-*"))


def test_wrong_files_devices_and_bytes_are_refused(tmp_path, monkeypatch) -> None:
    service = _service(tmp_path)
    device, other = str(uuid.uuid4()), str(uuid.uuid4())
    data = b"0123456789"
    with pytest.raises(ValueError, match="Only EPUB and CBZ"):
        _plan(service, device, data, name="notes.pdf")
    plan = _plan(service, device, data, name="Sample Manga 01.cbz")
    with pytest.raises(KeyError):  # unknown to that device (not "access revoked")
        service.library_import_chunk(other, plan["importId"], 0, data)
    with pytest.raises(ValueError, match="outside"):
        service.library_import_chunk(device, plan["importId"], 0, data + b"!")
    service.library_import_chunk(device, plan["importId"], 0, b"0123456780")  # not the announced bytes
    monkeypatch.setattr(service.media, "import_library_file", lambda path: pytest.fail("imported"))
    with pytest.raises(ValueError, match="SHA-256"):
        service.commit_library_import(device, plan["importId"])


class _Api:
    def __init__(self, tmp_path: Path, conflict: bool = False) -> None:
        self.manga = SimpleNamespace(imports_dir=tmp_path / "manga-imports")
        self.dropped: list[Path] = []
        self.resolved: list[tuple[str, str]] = []
        self.conflict = conflict
        self.logger = None

    def import_dropped_paths(self, values):
        path = Path(values[0])
        self.dropped.append(path)
        if self.conflict:
            return {"imports": [], "failed": [], "ln_conflicts": [{"token": "t1", "name": path.name}]}
        kind = "manga" if path.suffix == ".cbz" else "light_novel"
        return {
            "imports": [{"kind": kind, "title": path.stem, "status": "new"}],
            "failed": [],
            "ln_conflicts": [],
        }

    def light_novel_resolve_import_conflict(self, token, choice):
        self.resolved.append((token, choice))
        return {"ok": True, "book": {"id": 7, "title": "Sample (2)"}}


def test_a_cbz_is_kept_in_the_manga_imports_folder(tmp_path) -> None:
    service = _service(tmp_path)
    service.api = api = _Api(tmp_path)
    upload = tmp_path / "up" / "Sample Manga 01.cbz"
    upload.parent.mkdir()
    upload.write_bytes(b"volume one")
    result = service.media.import_library_file(upload)
    kept = api.manga.imports_dir / "Sample Manga 01.cbz"
    assert api.dropped == [kept] and kept.read_bytes() == b"volume one" and not upload.exists()
    assert result["imports"] == [{"kind": "manga", "title": "Sample Manga 01", "status": "new"}]
    # The same volume again reuses the copy; another volume of that name gets its own.
    upload.write_bytes(b"volume one")
    service.media.import_library_file(upload)
    upload.write_bytes(b"another volume")
    service.media.import_library_file(upload)
    assert api.dropped[1:] == [kept, api.manga.imports_dir / "Sample Manga 01 (2).cbz"]


def test_a_light_novel_title_already_in_the_library_is_kept_beside_it(tmp_path) -> None:
    service = _service(tmp_path)
    service.api = api = _Api(tmp_path, conflict=True)
    upload = tmp_path / "Sample.epub"
    upload.write_bytes(b"epub")
    result = service.media.import_library_file(upload)
    assert api.resolved == [("t1", "keep_both")]
    assert result["imports"] == [{"kind": "light_novel", "title": "Sample (2)", "status": "kept_both"}]


def test_the_phone_sends_a_file_over_https(tmp_path, monkeypatch) -> None:
    from pudge.iphone_http import start_iphone_server

    service = _service(tmp_path)
    data = b"PK\x03\x04 sample epub bytes"
    got: list[bytes] = []
    monkeypatch.setattr(
        service.media,
        "import_library_file",
        lambda path: (
            got.append(path.read_bytes())
            or {"imports": [{"kind": "light_novel", "title": "Sample", "status": "new"}], "failed": []}
        ),
    )
    server, thread, _pin = start_iphone_server(service, host="127.0.0.1", port=0)
    try:
        context = ssl.create_default_context(cafile=str(service.root / "tls-cert.pem"))
        context.check_hostname = False
        connection = http.client.HTTPSConnection("127.0.0.1", server.server_port, context=context)
        invite = service.invite(f"https://127.0.0.1:{server.server_port}", _pin)
        device = str(uuid.uuid4())
        pairing = {
            "invitation": invite["invitation"],
            "deviceId": device,
            "attemptId": str(uuid.uuid4()),
            "name": "Phone",
        }
        connection.request("POST", "/api/v2/pair", json.dumps(pairing), {"Content-Type": "application/json"})
        connection.getresponse().read()
        service.approve_pairing(device)
        connection.request("POST", "/api/v2/pair", json.dumps(pairing), {"Content-Type": "application/json"})
        token = json.loads(connection.getresponse().read())["token"]
        headers = {"Authorization": "Bearer " + token, "Content-Type": "application/json"}

        def call(method: str, route: str, body: bytes, kind: str = "application/json") -> dict:
            connection.request(method, route, body, {**headers, "Content-Type": kind})
            response = connection.getresponse()
            payload = json.loads(response.read())
            assert response.status == 200, payload
            return payload

        announce = {
            "fileName": "Sample.epub",
            "sizeBytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        }
        plan = call("POST", "/api/v2/imports", json.dumps(announce).encode())
        receipt = call(
            "PUT", f"/api/v2/imports/{plan['importId']}?offset=0", data, "application/octet-stream"
        )
        assert receipt == {"offset": len(data)}
        result = call("POST", "/api/v2/imports/commit", json.dumps({"importId": plan["importId"]}).encode())
        assert result["imports"][0]["title"] == "Sample" and got == [data]
        connection.close()
    finally:
        server.shutdown()
        assert server.wait_for_requests(timeout=5)
        server.server_close()
        thread.join(5)


def test_the_phone_offers_epub_and_cbz_and_sends_them_resumably() -> None:
    import re

    from source_policy import source

    def flat(path: str, start: str, end: str) -> str:
        text = source(path)
        at = text.index(start)
        return re.sub(r"\s+", " ", text[at : text.index(end, at)])

    screens = flat(
        "ios/Pudge/UI/ReadScreen.swift", "struct NovelsScreen: View {", "struct LibraryUploadNote: View {"
    )
    assert (
        ".fileImporter(isPresented: $adding, allowedContentTypes: [.epub], allowsMultipleSelection: true)"
        in screens
    )
    assert (
        ".fileImporter(isPresented: $adding, allowedContentTypes: MangaScreen.archiveTypes, allowsMultipleSelection: true)"
        in screens
    )
    assert screens.count("case .success(let urls): Task { await media.addToMacLibrary(urls) }") == 2
    assert (
        'static let archiveTypes: [UTType] = [UTType(filenameExtension: "cbz"), .zip].compactMap { $0 }'
        in screens
    )
    send = flat(
        "ios/Pudge/Features/Media/MediaModel.swift",
        "private func sendToMacLibrary(",
        "/// Episodes whose reviews",
    )
    assert 'mac.post("/api/v2/imports", value: LibraryImportRequest(' in send
    assert (
        'mac.request("/api/v2/imports/\\(plan.importId)?offset=\\(offset)", method: "PUT", data: chunk)'
        in send
    )
    assert "guard receipt.offset == offset + Int64(chunk.count)" in send
    assert (
        'mac.post("/api/v2/imports/commit", value: ["importId": plan.importId], as: LibraryImportResult.self)'
        in send
    )
    assert "NSFileCoordinator().coordinate(readingItemAt: url" in send  # iCloud files are fetched first
