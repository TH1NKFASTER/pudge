from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import threading
import time
import zipfile
from pathlib import Path
from typing import Any

import httpx

from . import __version__
from .branding import APP_NAME, APP_SLUG, DATA_DIR, LOG_DIR
from .i18n import err, t


GITHUB_REPOSITORY = "TH1NKFASTER/pudge"
GITHUB_API = f"https://api.github.com/repos/{GITHUB_REPOSITORY}"
GITHUB_RELEASES_URL = f"https://github.com/{GITHUB_REPOSITORY}/releases"


class UpdateError(RuntimeError):
    pass


# A Pudge release archive is a few MB of source. Generous caps stop a hostile
# or broken download (or a zip bomb) from filling the disk before the checks run.
MAX_UPDATE_DOWNLOAD_BYTES = 300 * 1024 * 1024
MAX_UPDATE_EXTRACTED_BYTES = 1024 * 1024 * 1024
MAX_UPDATE_ARCHIVE_ENTRIES = 20000


def _version_key(value: str) -> tuple[int, ...]:
    match = re.search(r"\d+(?:\.\d+)+", str(value or ""))
    return tuple(int(part) for part in match.group(0).split(".")) if match else ()


def _safe_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return {}
    return value if isinstance(value, dict) else {}


class AppUpdater:
    """Safe updater for stable release installs and clean development checkouts."""

    def __init__(
        self,
        *,
        logger: Any = None,
        before_install: Any = None,
        request_quit: Any = None,
        install_not_started: Any = None,
    ) -> None:
        self.logger = logger
        self.installer_pid: int | None = None
        self.before_install = before_install
        self.request_quit = request_quit
        # Called when before_install succeeded but the installer could not be
        # started: the app resumes the background work before_install stopped.
        self.install_not_started = install_not_started
        self.marker_path = DATA_DIR / "install-source.json"
        self.update_root = DATA_DIR / "updates"
        self.log_path = LOG_DIR / f"{APP_SLUG}-update.log"
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._state: dict[str, Any] = {
            "state": "idle",
            "current_version": __version__,
            "release_url": GITHUB_RELEASES_URL,
        }
        self._latest_release_cache: tuple[float, dict[str, Any]] | None = None

    def _log(self, message: str, *args: Any) -> None:
        rendered = message % args if args else message
        try:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            with self.log_path.open("a", encoding="utf-8") as handle:
                handle.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {rendered}\n")
        except OSError:
            pass
        if self.logger:
            try:
                self.logger.info(message, *args)
            except Exception:
                pass

    def _source(self) -> dict[str, Any]:
        marker = _safe_json(self.marker_path)
        source = Path(str(marker.get("source_path") or "")).expanduser()
        if marker.get("channel") == "development" and source.is_dir() and (source / ".git").exists():
            marker["source_path"] = str(source.resolve())
            return marker
        return {"channel": "release"}

    @staticmethod
    def _github_headers() -> dict[str, str]:
        return {
            "Accept": "application/vnd.github+json",
            "User-Agent": APP_SLUG,
            "X-GitHub-Api-Version": "2022-11-28",
        }

    def _get_json(self, url: str) -> dict[str, Any]:
        response = httpx.get(url, headers=self._github_headers(), timeout=15, follow_redirects=True)
        response.raise_for_status()
        value = response.json()
        if not isinstance(value, dict):
            raise UpdateError(err("web.updateInvalidResponse"))
        return value

    def _latest_release(self, *, force: bool = False) -> dict[str, Any]:
        cached = self._latest_release_cache
        if not force and cached and time.monotonic() - cached[0] < 1800:
            return dict(cached[1])
        value = self._get_json(f"{GITHUB_API}/releases/latest")
        tag = str(value.get("tag_name") or "").lstrip("v")
        if not _version_key(tag):
            raise UpdateError(err("web.updateNoVersion"))
        value["version"] = tag
        self._latest_release_cache = (time.monotonic(), dict(value))
        return value

    @staticmethod
    def _git(source: Path, *args: str, timeout: int = 20) -> str:
        completed = subprocess.run(
            ["git", "-C", str(source), *args],
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        if completed.returncode != 0:
            raise UpdateError((completed.stderr or completed.stdout or "git failed").strip())
        return completed.stdout.strip()

    @staticmethod
    def _git_optional(source: Path, *args: str, timeout: int = 20) -> str:
        completed = subprocess.run(
            ["git", "-C", str(source), *args],
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return completed.stdout.strip() if completed.returncode == 0 else ""

    @staticmethod
    def _git_succeeds(source: Path, *args: str, timeout: int = 20) -> bool:
        completed = subprocess.run(
            ["git", "-C", str(source), *args],
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return completed.returncode == 0

    @staticmethod
    def _official_remote(url: str) -> bool:
        normalized = str(url or "").strip().casefold().removesuffix(".git").rstrip("/")
        return normalized in {
            f"https://github.com/{GITHUB_REPOSITORY}".casefold(),
            f"git@github.com:{GITHUB_REPOSITORY}".casefold(),
            f"ssh://git@github.com/{GITHUB_REPOSITORY}".casefold(),
        }

    def _development_status(self, source: dict[str, Any]) -> dict[str, Any]:
        path = Path(str(source["source_path"]))
        # Xcode rewrites the iPhone project (ios/) whenever it opens it; those local changes are
        # not part of the Mac app and never block its update (a merge that touches them still fails).
        dirty = bool(
            self._git(path, "status", "--porcelain", "--untracked-files=normal", "--", ".", ":(exclude)ios")
        )
        branch = self._git_optional(path, "symbolic-ref", "--short", "-q", "HEAD")
        head = self._git(path, "rev-parse", "HEAD")
        installed_revision = str(source.get("source_revision") or "")
        remote_url = self._git_optional(path, "remote", "get-url", "origin")
        blocked = ""
        if not self._official_remote(remote_url):
            blocked = err("web.updateNotOfficialRepo", app=APP_NAME)
        elif dirty:
            blocked = err("web.updateLocalChanges")
        elif not branch:
            blocked = err("web.updateDetachedHead")
        remote_sha = ""
        if branch and not blocked:
            try:
                self._git(path, "fetch", "--quiet", "--no-tags", "origin", branch, timeout=60)
                remote_sha = self._git(path, "rev-parse", "FETCH_HEAD")
            except Exception as exc:
                blocked = blocked or err("web.updateBranchCheckFailed", error=exc)
        available = False
        if remote_sha and not blocked:
            if remote_sha == head:
                available = bool(installed_revision and installed_revision != head)
            elif self._git_succeeds(path, "merge-base", "--is-ancestor", head, remote_sha):
                available = True
            elif self._git_succeeds(path, "merge-base", "--is-ancestor", remote_sha, head):
                available = bool(installed_revision and installed_revision != head)
            else:
                blocked = err("web.updateDiverged")
        return {
            "state": "checked",
            "channel": "development",
            "current_version": __version__,
            "branch": branch,
            "available": available,
            "blocked": bool(blocked),
            "detail": blocked,
            "installed_revision": installed_revision,
            "source_revision": head,
            "remote_revision": remote_sha,
            "release_url": f"https://github.com/{GITHUB_REPOSITORY}/tree/{branch or 'main'}",
        }

    def check(self, *, force: bool = True) -> dict[str, Any]:
        try:
            source = self._source()
            if source.get("channel") == "development":
                result = self._development_status(source)
            else:
                release = self._latest_release(force=force)
                latest = str(release["version"])
                result = {
                    "state": "checked",
                    "channel": "release",
                    "current_version": __version__,
                    "latest_version": latest,
                    "available": _version_key(latest) > _version_key(__version__),
                    "blocked": False,
                    "detail": "",
                    "release_url": str(release.get("html_url") or GITHUB_RELEASES_URL),
                }
        except Exception as exc:
            result = {
                "state": "failed",
                "channel": self._source().get("channel", "release"),
                "current_version": __version__,
                "available": False,
                "blocked": True,
                "detail": str(exc),
                "release_url": GITHUB_RELEASES_URL,
            }
        with self._lock:
            self._state = dict(result)
        return dict(result)

    def state(self) -> dict[str, Any]:
        with self._lock:
            result = dict(self._state)
            thread = self._thread
        result["running"] = bool(thread and thread.is_alive())
        result["log_path"] = str(self.log_path)
        return result

    def start(self) -> dict[str, Any]:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                pass
            else:
                source = self._source()
                self._state = {
                    "state": "preparing",
                    "channel": source.get("channel", "release"),
                    "current_version": __version__,
                    "detail": "",
                    "release_url": GITHUB_RELEASES_URL,
                }
                target = (
                    self._development_worker
                    if source.get("channel") == "development"
                    else self._release_worker
                )
                self._thread = threading.Thread(
                    target=target,
                    args=(source,),
                    name=f"{APP_SLUG}-update",
                    daemon=True,
                )
                self._thread.start()
        return self.state()

    def _set_state(self, state: str, detail: str = "", **values: Any) -> None:
        with self._lock:
            self._state.update({"state": state, "detail": detail, **values})

    def _development_worker(self, source: dict[str, Any]) -> None:
        try:
            self._log("APP development update started")
            status = self._development_status(source)
            if status.get("blocked"):
                raise UpdateError(str(status.get("detail") or err("web.updateBlocked")))
            if not status.get("available"):
                self._set_state("current", t("web.updateDevCurrent"))
                return
            path = Path(str(source["source_path"])).resolve()
            branch = str(status.get("branch") or "")
            remote_revision = str(status.get("remote_revision") or "")
            if not remote_revision:
                raise UpdateError(err("web.updateNoRevision"))
            self._set_state(
                "installing",
                t("web.updateInstallingRevision", revision=remote_revision[:10], branch=branch),
                channel="development",
                available=True,
                branch=branch,
                source_revision=status.get("source_revision"),
                remote_revision=remote_revision,
            )
            self._launch_script(
                path,
                ["git", "-C", str(path), "merge", "--ff-only", remote_revision],
            )
        except Exception as exc:
            self._log("APP update development failed: %s", exc)
            self._set_state("failed", str(exc))

    @staticmethod
    def _asset(release: dict[str, Any], name: str) -> dict[str, Any] | None:
        return next(
            (dict(asset) for asset in release.get("assets") or [] if str(asset.get("name") or "") == name),
            None,
        )

    def _download(self, url: str, target: Path) -> str:
        delays = (1.0, 2.0, 4.0, 8.0, 12.0)
        for attempt in range(len(delays) + 1):
            digest = hashlib.sha256()
            try:
                with httpx.stream(
                    "GET", url, headers=self._github_headers(), timeout=120, follow_redirects=True
                ) as response:
                    response.raise_for_status()
                    try:
                        announced = int(response.headers.get("Content-Length") or 0)
                    except ValueError:
                        announced = 0
                    if announced > MAX_UPDATE_DOWNLOAD_BYTES:
                        raise UpdateError(err("web.updateTooLarge"))
                    received = 0
                    with target.open("wb") as handle:
                        for chunk in response.iter_bytes():
                            received += len(chunk)
                            if received > MAX_UPDATE_DOWNLOAD_BYTES:
                                raise UpdateError(err("web.updateTooLarge"))
                            handle.write(chunk)
                            digest.update(chunk)
                return digest.hexdigest()
            except httpx.TransportError as exc:
                target.unlink(missing_ok=True)
                if attempt >= len(delays):
                    raise
                delay = delays[attempt]
                self._log(
                    "APP update download retry %s/%s in %.0fs after: %s",
                    attempt + 1,
                    len(delays),
                    delay,
                    exc,
                )
                time.sleep(delay)
        raise UpdateError(err("web.updateDownloadFailed"))

    def _expected_digest(self, release: dict[str, Any], asset: dict[str, Any], archive_name: str) -> str:
        digest = str(asset.get("digest") or "")
        if digest.casefold().startswith("sha256:"):
            value = digest.split(":", 1)[1].strip().casefold()
            if re.fullmatch(r"[0-9a-f]{64}", value):
                return value
        checksum_asset = self._asset(release, f"{archive_name}.sha256")
        if checksum_asset:
            response = httpx.get(
                str(checksum_asset.get("browser_download_url") or ""),
                headers=self._github_headers(),
                timeout=20,
                follow_redirects=True,
            )
            response.raise_for_status()
            # An empty checksum file raised IndexError ("list index out of range" in the
            # update status) instead of the message below.
            fields = response.text.split()
            value = fields[0].casefold() if fields else ""
            if re.fullmatch(r"[0-9a-f]{64}", value):
                return value
        raise UpdateError(err("web.updateNoDigest"))

    @staticmethod
    def _extract_archive(archive: Path, destination: Path, version: str) -> Path:
        root = destination.resolve()
        with zipfile.ZipFile(archive) as bundle:
            entries = bundle.infolist()
            if len(entries) > MAX_UPDATE_ARCHIVE_ENTRIES:
                raise UpdateError(err("web.updateTooManyFiles"))
            if sum(max(0, int(entry.file_size)) for entry in entries) > MAX_UPDATE_EXTRACTED_BYTES:
                raise UpdateError(err("web.updateUnexpectedSize"))
            for entry in entries:
                resolved = (root / entry.filename).resolve()
                if resolved != root and root not in resolved.parents:
                    raise UpdateError(err("web.updateUnsafePath"))
            bundle.extractall(root)
        candidates = [path.parent for path in root.glob("*/install.sh") if path.is_file()]
        if len(candidates) != 1:
            raise UpdateError(err("web.updateNoInstaller"))
        project = candidates[0]
        metadata = (project / "pyproject.toml").read_text(encoding="utf-8")
        if not re.search(rf'^version\s*=\s*"{re.escape(version)}"\s*$', metadata, re.MULTILINE):
            raise UpdateError(err("web.updateVersionMismatch"))
        return project

    def _release_worker(self, _source: dict[str, Any]) -> None:
        temporary: Path | None = None
        try:
            release = self._latest_release(force=True)
            version = str(release["version"])
            if _version_key(version) <= _version_key(__version__):
                self._set_state("current", t("web.updateCurrent", app=APP_NAME), latest_version=version)
                return
            archive_name = f"{version}.zip"
            asset = self._asset(release, archive_name)
            if not asset:
                archive_name = f"{APP_SLUG}-macos-v{version}.zip"
                asset = self._asset(release, archive_name)
            if not asset:
                raise UpdateError(err("web.updateMissingAsset", archive=archive_name))
            expected = self._expected_digest(release, asset, archive_name)
            self._log("APP release update v%s started", version)
            self.update_root.mkdir(parents=True, exist_ok=True)
            self.prune_sources()
            temporary = Path(tempfile.mkdtemp(prefix=f"v{version}-", dir=self.update_root))
            archive = temporary / archive_name
            self._set_state(
                "downloading",
                t("web.updateDownloading", app=APP_NAME, version=version),
                latest_version=version,
            )
            actual = self._download(str(asset.get("browser_download_url") or ""), archive)
            if actual != expected:
                raise UpdateError(err("web.updateDigestMismatch"))
            self._log("APP release update v%s SHA-256 verified", version)
            self._set_state(
                "installing", t("web.updateInstalling", app=APP_NAME, version=version), latest_version=version
            )
            project = self._extract_archive(archive, temporary / "release", version)
            self._launch_script(project, [])
        except Exception as exc:
            self._log("APP update release failed: %s", exc)
            self._set_state("failed", str(exc))
            if temporary is not None:
                shutil.rmtree(temporary, ignore_errors=True)

    def prune_sources(self) -> None:
        """Remove releases downloaded more than a week ago."""
        deadline = time.time() - 7 * 86400
        for path in self.update_root.glob("v*-*"):
            if path.is_symlink() or not re.fullmatch(r"v\d+\.\d+\.\d+-.+", path.name):
                continue
            try:
                if path.is_dir() and path.stat().st_mtime < deadline:
                    shutil.rmtree(path, ignore_errors=True)
            except OSError:
                continue

    def _launch_script(self, project: Path, prefix: list[str]) -> None:
        project = project.resolve()
        # In the updater's own folder, never next to a development checkout (a
        # ~/Downloads/run-pudge-update.zsh stayed there for good); the script
        # removes itself when it ends.
        self.update_root.mkdir(parents=True, exist_ok=True)
        script = self.update_root / f"run-{APP_SLUG}-update.zsh"
        app_path = Path.home() / "Applications" / (APP_NAME + ".app")
        rollback_path = self.update_root / "rollback" / (APP_NAME + ".app.before-update")
        source_pid = os.getpid()
        prefix_line = " ".join(shlex.quote(value) for value in prefix)
        commands = [
            "#!/bin/zsh",
            "set -euo pipefail",
            f"mkdir -p {shlex.quote(str(self.log_path.parent))}",
            f"mkdir -p {shlex.quote(str(rollback_path.parent))}",
            f"exec >> {shlex.quote(str(self.log_path))} 2>&1",
            "unset TCL_LIBRARY TK_LIBRARY TCLLIBPATH PYTHONHOME PYTHONPATH PYTHONEXECUTABLE",
        ]
        # Only a downloaded release belongs to the updater. A development
        # checkout and rollback data must never be removed by this exit trap.
        cleanup: list[str] = [f"  /bin/rm -f {shlex.quote(str(script))}"]
        update_root = self.update_root.resolve()
        if project.is_relative_to(update_root):
            relative = project.relative_to(update_root)
            if relative.parts and re.fullmatch(r"v\d+\.\d+\.\d+-.+", relative.parts[0]):
                downloaded = update_root / relative.parts[0]
                cleanup.append(f"  /bin/rm -rf {shlex.quote(str(downloaded))}")
        # The app quits as soon as this script starts. A step that failed under
        # set -e (git merge, the rollback copy) used to end the script there and
        # the app never came back: now the exit trap logs the step and reopens
        # the current version once the old process has gone.
        commands.extend(
            [
                "update_handled=0",
                "update_step='start'",
                "finish_update() {",
                "  local result=$?",
                "  if (( result != 0 && update_handled == 0 )); then",
                f"    echo \"Updater error: step '$update_step' failed (exit $result); reopening {APP_NAME}.\" >&2",
                "    for attempt in {1..300}; do",
                f"      if ! /bin/kill -0 {source_pid} >/dev/null 2>&1; then break; fi",
                "      /bin/sleep 0.1",
                "    done",
                f"    if [[ -d {shlex.quote(str(app_path))} ]]; then /usr/bin/open -n {shlex.quote(str(app_path))} --args --pudge-after-update || true; fi",
                "  fi",
                *cleanup,
                "  return $result",
                "}",
                "trap finish_update EXIT",
            ]
        )
        if prefix_line:
            commands.extend([f"update_step={shlex.quote(prefix_line)}", prefix_line])
        commands.extend(
            [
                f"update_step={shlex.quote('cd ' + str(project))}",
                f"cd {shlex.quote(str(project))}",
                "update_step='copy of the current app for rollback'",
                f"rm -rf {shlex.quote(str(rollback_path))}",
                f"if [[ -d {shlex.quote(str(app_path))} ]]; then /usr/bin/ditto {shlex.quote(str(app_path))} {shlex.quote(str(rollback_path))}; fi",
                "update_step='waiting for the old app to quit'",
                f"echo 'Updater: stopping source Pudge PID {source_pid}'",
                "# Wait for the native quit path to finish cleanup and exit.",
                "for attempt in {1..300}; do",
                f"  if ! /bin/kill -0 {source_pid} >/dev/null 2>&1; then break; fi",
                "  /bin/sleep 0.1",
                "done",
                f"if /bin/kill -0 {source_pid} >/dev/null 2>&1; then",
                f"  echo 'Updater error: source Pudge PID {source_pid} has not exited after graceful cleanup; refusing to replace the running app.' >&2",
                "  update_handled=1",
                f"  if [[ -d {shlex.quote(str(app_path))} ]]; then /usr/bin/open -n {shlex.quote(str(app_path))} --args --pudge-after-update; fi",
                "  exit 1",
                "fi",
                "update_step='install.sh --update'",
                "if ! /bin/zsh ./install.sh --update; then",
                f"  rm -rf {shlex.quote(str(app_path))}",
                f"  if [[ -d {shlex.quote(str(rollback_path))} ]]; then /bin/mv {shlex.quote(str(rollback_path))} {shlex.quote(str(app_path))}; fi",
                "  update_handled=1",
                f"  if [[ -d {shlex.quote(str(app_path))} ]]; then /usr/bin/open -n {shlex.quote(str(app_path))} --args --pudge-after-update; fi",
                "  exit 1",
                "fi",
                "update_step='reopening the updated app'",
                f"rm -rf {shlex.quote(str(rollback_path))}",
                f"/usr/bin/open -n {shlex.quote(str(app_path))} --args --pudge-after-update",
            ]
        )
        script.write_text("\n".join(commands) + "\n", encoding="utf-8")
        os.chmod(script, 0o700)
        if callable(self.before_install):
            self.before_install()
        try:
            installer = subprocess.Popen(
                ["/bin/zsh", str(script)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        except BaseException:
            script.unlink(missing_ok=True)
            if callable(self.install_not_started):
                self.install_not_started()
            raise
        # The quitting app stops its leftover children; the installer is one of
        # them and must survive that cleanup (it was silently killed before).
        self.installer_pid = int(getattr(installer, "pid", 0) or 0) or None
        self._log("APP update installer launched from %s", project)
        self._set_state("restarting", t("web.updateRestarting", app=APP_NAME))
        if callable(self.request_quit):
            self.request_quit()
