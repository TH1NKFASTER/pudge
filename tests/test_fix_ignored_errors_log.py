"""An error a handler goes on without leaves a line in the runtime log.

340 handlers of any exception (``except Exception: pass``, a default instead of the value) logged
nothing: a step that failed every time looked like one with nothing to do, and an error shown in
the window (or swallowed by the page) was in no log at all.
"""

from __future__ import annotations

import ast
import logging

import pytest

from pudge import js_bridge, logging_utils, window_process
from pudge.logging_utils import log_failed_call, log_ignored
from pudge.fsutil import atomic_write_json
from source_policy import sources


@pytest.fixture
def lines(monkeypatch):
    """What the runtime log gets; every test starts with no error seen before."""
    seen: list[str] = []

    class Handler(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            seen.append(record.getMessage())

    handler = Handler(logging.INFO)
    logger = logging.getLogger("pudge")
    monkeypatch.setattr(logging_utils, "_repeated", {})
    monkeypatch.setattr(logger, "level", logging.INFO)
    logger.addHandler(handler)
    yield seen
    logger.removeHandler(handler)


def _step(value: object) -> int:
    try:
        return int(value)  # type: ignore[call-overload]
    except Exception:
        log_ignored()
        return 0


def test_one_line_an_hour_with_how_often_it_happened(lines, monkeypatch) -> None:
    now = [100.0]
    monkeypatch.setattr(logging_utils.time, "monotonic", lambda: now[0])
    for _attempt in range(5):
        assert _step("not\na number") == 0
    assert len(lines) == 1
    assert lines[0].startswith("IGNORED at=") and "in=_step" in lines[0] and "repeats=0" in lines[0]
    assert "error=ValueError: invalid literal" in lines[0] and "\n" not in lines[0]
    assert _step(None) == 0  # another error at the same place is news
    assert len(lines) == 2 and "error=TypeError" in lines[1]
    now[0] += logging_utils.REPEATED_ERROR_SECONDS + 1
    _step("x")
    assert len(lines) == 3 and "repeats=4" in lines[2]


def test_the_line_names_the_place_that_failed(lines, tmp_path) -> None:
    try:
        atomic_write_json(tmp_path / "state.json", {"value": object()})
    except Exception:
        log_ignored()
    caught, origin = lines[0].split(" from=")
    assert "at=" in caught and "test_fix_ignored_errors_log.py:" in caught
    assert origin.startswith("fsutil.py:") and "error=TypeError" in origin


def test_it_never_gets_in_the_way(lines, capfd) -> None:
    class Odd(Exception):
        def __str__(self) -> str:
            raise RuntimeError("no text")

    try:
        raise Odd
    except Exception:
        log_ignored()
    log_ignored()  # nothing is being handled
    assert lines == []
    # A process without the runtime log (a worker answering on its output) stays silent.
    logging.getLogger("pudge").handlers[:] = []
    _step("again")
    assert capfd.readouterr() == ("", "")


def test_an_error_the_page_gets_is_in_the_log_too(lines) -> None:
    class Api:
        def get_state(self):
            raise ValueError("no such library")

        def audiobook_stop(self, book: int):
            return {"ok": False, "error": f"book {book} is not playing"}

        def audiobook_state(self):
            return {"ok": True, "error": ""}

    calls = {function.__name__: function for function in js_bridge.bridge_functions(Api())}
    for _attempt in range(3):
        with pytest.raises(ValueError, match="no such library"):
            calls["get_state"]()
        assert calls["audiobook_stop"](7)["ok"] is False
        assert calls["audiobook_state"]()["ok"] is True
    assert len(lines) == 2
    assert lines[0].startswith("FAIL call=page.get_state") and "no such library" in lines[0]
    assert lines[1] == "REFUSED call=page.audiobook_stop repeats=0 error=book 7 is not playing"


def test_a_page_in_the_window_process_too(lines) -> None:
    class Api:
        def get_state(self, offset: int):
            raise ValueError(f"no page {offset}")

    host = window_process.WindowProcessHost(Api(), page_url=lambda: "u", title="t", logger=None)
    host.methods = window_process.page_methods(host.api)
    host._authenticated = True
    with pytest.raises(ValueError, match="no page 3"):
        host._handle_request("call", {"method": "get_state", "args": [3]})
    assert len(lines) == 1 and lines[0].startswith("FAIL call=page.get_state") and "no page 3" in lines[0]


def test_a_refusal_with_another_number_is_the_same_refusal(lines) -> None:
    for seconds in (12, 11, 10):
        logging_utils.log_refused_call("page.search", {"ok": False, "error": f"try again in {seconds} s"})
    logging_utils.log_refused_call("page.search", {"ok": False, "error": "no such title"})
    assert [line.split("error=")[1] for line in lines] == ["try again in 12 s", "no such title"]


def test_no_credentials_in_the_text_of_an_error(lines) -> None:
    try:
        raise RuntimeError(
            "GET https://user:pw1@tracker.invalid/a?passkey=pw2&x=1 failed; Authorization: Bearer pw3"
        )
    except RuntimeError:
        log_ignored()
    logging_utils.log_refused_call("page.x", {"ok": False, "error": "api_key=pw4 is not valid"})
    assert len(lines) == 2 and not [secret for secret in ("pw1", "pw2", "pw3", "pw4") if secret in str(lines)]


def test_two_calls_with_the_same_error_are_two_lines(lines) -> None:
    for name in ("one", "two", "one"):
        try:
            raise KeyError("id")
        except KeyError:
            log_failed_call(name)
    assert [line.split()[1] for line in lines] == ["call=one", "call=two"]


def test_the_window_process_sends_its_lines_to_the_main_process(lines) -> None:
    sent: list[str] = []
    logger = logging.getLogger("pudge")
    forwarded = logging_utils.ForwardedLog(sent.append)
    logger.addHandler(forwarded)
    try:
        _step("x")
        logger.info("EVENT proxy url=%s", "http://name:secret@proxy.invalid:1080")
    finally:
        logger.removeHandler(forwarded)
    assert sent[0].startswith("IGNORED at=") and "secret" not in sent[1]
    broken = logging_utils.ForwardedLog(lambda _text: 1 / 0)
    broken.emit(logging.LogRecord("pudge", logging.INFO, "", 0, "text", (), None))  # not raised


# Handlers that answer for themselves: they are the log, or read an answer that may have no JSON,
# or ask whether an optional module is there.
QUIET = {
    "app_entry.py": {"_set_macos_app_icon"},
    "audio_fingerprints.py": {"numpy_available"},
    "cli.py": {"_log_anilist_progress"},
    "final_sequel_cache.py": {"_log"},
    "iphone_screen_cache.py": {"_log"},
    "light_novels.py": {
        "_log",
        "_jiten_request",
        "_jiten_mutation",
        "_after_chapter_open",
        "jiten_upload_card_media",
    },
    "llm.py": {"_response_error_detail", "_parameter_unsupported", "_complete"},
    "logging_utils.py": {"_log_current_error", "log_refused_call", "emit"},
    "low_ram.py": {"log_state", "_log"},
    "memory_diagnostics.py": None,  # measurements for the log itself
    "notifications.py": {"_install_foreground_notification_delegate", "send_native_notification_direct"},
    "player.py": {"run_mpv"},
    "providers/anilist.py": {"_forbidden_refuses_everything", "_error_messages", "_http_failure"},
    "providers/qbittorrent.py": {"send"},
    "release_parser.py": {""},
    "review_providers.py": {"_error_detail"},
    "subtitle_delay.py": {"_log_result"},
    "subtitles/stt_worker.py": None,  # a worker process: its output is its answer
    "updater.py": {"_log"},
    "web_app.py": {"_study_manga_card_image", "_tts_http_error"},
    "window_process.py": {"_log", "install_app_delegate", ""},
}


def _leaves_a_trace(handler: ast.ExceptHandler) -> bool:
    for node in ast.walk(ast.Module(handler.body, [])):
        if isinstance(node, ast.Raise) or (isinstance(node, ast.Name) and node.id == handler.name):
            return True
        if isinstance(node, ast.Call):
            name = ast.unparse(node.func).casefold()
            if any(word in name for word in ("log", "warn", "record", "print", "fail", "note_", "traceback")):
                return True
    return False


def test_no_handler_of_any_exception_is_silent() -> None:
    silent = []

    def visit(node: ast.AST, function: str, path: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ExceptHandler):
                caught = (
                    {n.id for n in ast.walk(child.type) if isinstance(n, ast.Name)} if child.type else None
                )
                if (caught is None or caught & {"Exception", "BaseException"}) and not _leaves_a_trace(child):
                    allowed = QUIET.get(path, set())
                    if allowed is not None and function not in allowed:
                        silent.append(f"{path}:{child.lineno} in {function or 'the module'}")
            inside = child.name if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) else function
            visit(child, inside, path)

    for path, text in sources("pudge/**/*.py").items():
        relative = path.removeprefix("pudge/")
        if relative.startswith("whisper_mlx/") or relative == "_qr.py":
            continue  # other people's code
        visit(ast.parse(text), "", relative)
    assert not silent, "say what was ignored: log_ignored() (pudge/logging_utils.py)\n" + "\n".join(silent)
