"""Automatic background gallery sync engine (Watchdog + isolated gallery-data branch / GitHub API)."""

from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

import requests
from watchdog.events import FileSystemEventHandler
from watchdog.observers import Observer

from config import (
    AppConfig,
    SYNC_REPO_DIR,
    load_metadata_store,
    save_metadata_store,
)
from image_utils import (
    generate_thumbnail,
    inspect_image_file,
    is_image_file,
)

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)


def _run_git(args: list[str], cwd: Path, timeout: int = 120) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        creationflags=CREATE_NO_WINDOW,
        env=env,
    )


class _FolderEventHandler(FileSystemEventHandler):
    def __init__(self, on_change: Callable[[], None]) -> None:
        super().__init__()
        self._on_change = on_change

    def on_any_event(self, event) -> None:
        if event.is_directory:
            return
        src = Path(getattr(event, "src_path", ""))
        dst = Path(getattr(event, "dest_path", "")) if hasattr(event, "dest_path") else None
        if src.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".avif"} or (
            dst and dst.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".avif"}
        ):
            self._on_change()


class GallerySyncEngine:
    """
    Watches D:\\PrivateApp\\Hutao\\HutaoImages and automatically publishes new/removed images
    + WebP thumbnails + manifest.json to the `gallery-data` branch on GitHub.
    Zero manual git push needed!
    """

    def __init__(
        self,
        config: AppConfig,
        on_status: Optional[Callable[[str, str], None]] = None,
    ) -> None:
        self.config = config
        self.on_status = on_status or (lambda _state, _msg: None)

        self._lock = threading.Lock()
        self._metadata: dict = load_metadata_store()
        self._debounce_timer: Optional[threading.Timer] = None
        self._syncing = False
        self._pending_resync = False
        self._observer: Optional[Observer] = None
        self._stop_event = threading.Event()
        self._last_count = 0

    def record_image_metadata(self, filename: str, info: dict) -> None:
        with self._lock:
            self._metadata[filename] = {
                "width": info.get("width", 0),
                "height": info.get("height", 0),
                "size": info.get("size", 0),
                "sha256": info.get("sha256", ""),
                "dominant_color": info.get("dominant_color", "#22141a"),
                "source_url": info.get("source_url", ""),
                "added_at": info.get(
                    "added_at",
                    datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
                ),
            }
            save_metadata_store(self._metadata)

    def start_watching(self) -> None:
        self.stop_watching()
        folder = self.config.ensure_dirs()
        handler = _FolderEventHandler(self._on_folder_event)
        obs = Observer()
        obs.schedule(handler, str(folder), recursive=False)
        obs.daemon = True
        obs.start()
        self._observer = obs

    def stop_watching(self) -> None:
        if self._debounce_timer is not None:
            self._debounce_timer.cancel()
            self._debounce_timer = None
        if self._observer is not None:
            try:
                self._observer.stop()
                self._observer.join(timeout=2.0)
            except Exception:
                pass
            self._observer = None

    def update_config(self, config: AppConfig) -> None:
        old_dir = self.config.images_dir
        self.config = config
        if old_dir != config.images_dir:
            self.start_watching()

    def _on_folder_event(self) -> None:
        if self.config.auto_sync:
            self.schedule_sync(delay=1.6)

    def schedule_sync(self, delay: float = 1.2) -> None:
        with self._lock:
            if self._debounce_timer is not None:
                self._debounce_timer.cancel()
            if self._syncing:
                self._pending_resync = True
                return
            t = threading.Timer(delay, self._run_sync_thread)
            t.daemon = True
            self._debounce_timer = t
            t.start()

    def sync_now_async(self, manual: bool = False) -> None:
        if manual:
            worker = threading.Thread(target=lambda: self.sync_once(notify_noop=True), daemon=True)
            worker.start()
        else:
            self.schedule_sync(delay=0.1)

    def _run_sync_thread(self) -> None:
        worker = threading.Thread(target=self.sync_once, daemon=True)
        worker.start()

    def sync_once(self, notify_noop: bool = False) -> tuple[bool, str]:
        with self._lock:
            if self._syncing:
                self._pending_resync = True
                return True, "Đang đồng bộ..."
            self._syncing = True
            self._pending_resync = False

        try:
            self.on_status("syncing", "Đang đồng bộ ảnh lên Web...")
            if self.config.github_token.strip():
                ok, changed, msg = self._sync_via_github_api()
            else:
                ok, changed, msg = self._sync_via_isolated_git()

            if not ok:
                self.on_status("error", msg)
            elif changed or notify_noop:
                self.on_status("ok", msg)
            else:
                self.on_status("idle", msg)
            return ok, msg
        except Exception as exc:
            msg = f"Lỗi đồng bộ: {exc}"
            self.on_status("error", msg)
            return False, msg
        finally:
            resync = False
            with self._lock:
                self._syncing = False
                if self._pending_resync:
                    self._pending_resync = False
                    resync = True
            if resync:
                self.schedule_sync(delay=1.0)

    def _scan_local_images(self) -> list[tuple[Path, dict]]:
        folder = self.config.ensure_dirs()
        files = sorted(
            [p for p in folder.iterdir() if is_image_file(p)],
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        results: list[tuple[Path, dict]] = []
        meta_dirty = False

        for p in files:
            stat = p.stat()
            cached = self._metadata.get(p.name)
            if cached and cached.get("size") == stat.st_size and cached.get("sha256"):
                info = dict(cached)
            else:
                inspected = inspect_image_file(p)
                added_at = (
                    cached.get("added_at")
                    if cached and cached.get("added_at")
                    else datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc)
                    .astimezone()
                    .isoformat(timespec="seconds")
                )
                info = {
                    **inspected,
                    "source_url": cached.get("source_url", "") if cached else "",
                    "added_at": added_at,
                }
                self._metadata[p.name] = info
                meta_dirty = True
            results.append((p, info))

        if meta_dirty:
            with self._lock:
                save_metadata_store(self._metadata)

        self._last_count = len(results)
        return results

    def _build_manifest_dict(self, entries: list[dict]) -> dict:
        entries_sorted = sorted(
            entries,
            key=lambda e: e.get("added_at", ""),
            reverse=True,
        )
        return {
            "version": 1,
            "updated_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
            "repo": self.config.github_repo,
            "branch": self.config.gallery_branch,
            "count": len(entries_sorted),
            "images": entries_sorted,
        }

    # --- Mode A: Zero-Config Isolated Background Git Sync (Only touches orphan `gallery-data` branch) ---

    def _ensure_sync_repo(self) -> None:
        branch = self.config.gallery_branch
        remote = self.config.remote_url
        SYNC_REPO_DIR.mkdir(parents=True, exist_ok=True)
        git_dir = SYNC_REPO_DIR / ".git"

        if not git_dir.exists():
            _run_git(["init", "-b", branch], SYNC_REPO_DIR)
            _run_git(["remote", "add", "origin", remote], SYNC_REPO_DIR)
            _run_git(["config", "user.name", "quanganh296"], SYNC_REPO_DIR)
            _run_git(["config", "user.email", "qn50606@gmail.com"], SYNC_REPO_DIR)
            _run_git(["config", "core.autocrlf", "false"], SYNC_REPO_DIR)

            fetch = _run_git(["fetch", "--depth=1", "origin", branch], SYNC_REPO_DIR)
            if fetch.returncode == 0:
                _run_git(["checkout", "-B", branch, f"origin/{branch}"], SYNC_REPO_DIR)
        else:
            # Ensure remote URL matches current config
            _run_git(["remote", "set-url", "origin", remote], SYNC_REPO_DIR)

    def _sync_via_isolated_git(self) -> tuple[bool, bool, str]:
        self._ensure_sync_repo()
        branch = self.config.gallery_branch

        images_dir = SYNC_REPO_DIR / "images"
        thumbs_dir = SYNC_REPO_DIR / "thumbs"
        images_dir.mkdir(parents=True, exist_ok=True)
        thumbs_dir.mkdir(parents=True, exist_ok=True)

        local_items = self._scan_local_images()
        local_names = {p.name for p, _ in local_items}

        # Read existing manifest if present (to preserve remote-only images if sync_deletions is off)
        manifest_path = SYNC_REPO_DIR / "manifest.json"
        existing_manifest_map: dict[str, dict] = {}
        if manifest_path.exists():
            try:
                old_m = json.loads(manifest_path.read_text(encoding="utf-8"))
                for item in old_m.get("images", []):
                    if item.get("filename"):
                        existing_manifest_map[item["filename"]] = item
            except Exception:
                pass

        # Mirror local files into sync repo
        manifest_entries: list[dict] = []
        for src_path, info in local_items:
            dst_img = images_dir / src_path.name
            if (not dst_img.exists()) or (dst_img.stat().st_size != src_path.stat().st_size):
                shutil.copy2(src_path, dst_img)

            thumb_name = f"{src_path.stem}_{info['sha256'][:6]}.webp"
            dst_thumb = thumbs_dir / thumb_name
            if not dst_thumb.exists():
                ok_thumb = generate_thumbnail(src_path, dst_thumb)
                thumb_rel = f"thumbs/{thumb_name}" if ok_thumb else f"images/{src_path.name}"
            else:
                thumb_rel = f"thumbs/{thumb_name}"

            manifest_entries.append(
                {
                    "id": info["sha256"][:16],
                    "filename": src_path.name,
                    "path": f"images/{src_path.name}",
                    "thumb": thumb_rel,
                    "width": info.get("width", 0),
                    "height": info.get("height", 0),
                    "size": info.get("size", 0),
                    "sha256": info["sha256"],
                    "added_at": info.get("added_at", ""),
                    "source_url": info.get("source_url", ""),
                    "dominant_color": info.get("dominant_color", "#22141a"),
                }
            )

        # Clean up deleted files if enabled
        valid_thumbs = {Path(e["thumb"]).name for e in manifest_entries if e["thumb"].startswith("thumbs/")}
        if self.config.sync_deletions:
            for existing_img in list(images_dir.iterdir()):
                if existing_img.is_file() and existing_img.name not in local_names:
                    existing_img.unlink(missing_ok=True)
            for existing_th in list(thumbs_dir.iterdir()):
                if existing_th.is_file() and existing_th.name not in valid_thumbs:
                    existing_th.unlink(missing_ok=True)
        else:
            for fname, item in existing_manifest_map.items():
                if fname not in local_names and (images_dir / fname).exists():
                    manifest_entries.append(item)

        manifest_data = self._build_manifest_dict(manifest_entries)

        # Check if anything actually changed (ignoring updated_at timestamp!)
        old_images_list = []
        if manifest_path.exists():
            try:
                old_images_list = json.loads(manifest_path.read_text(encoding="utf-8")).get("images", [])
            except Exception:
                old_images_list = []

        status_before = _run_git(["status", "--porcelain"], SYNC_REPO_DIR).stdout.strip()
        if old_images_list == manifest_data["images"] and not status_before:
            # Ensure remote branch exists at least once
            ls_rem = _run_git(["ls-remote", "--heads", "origin", branch], SYNC_REPO_DIR)
            if ls_rem.returncode == 0 and branch in ls_rem.stdout:
                return True, False, f"Đã đồng bộ ({len(manifest_entries)} ảnh)"

        manifest_path.write_text(
            json.dumps(manifest_data, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

        _run_git(["add", "-A"], SYNC_REPO_DIR)
        status = _run_git(["status", "--porcelain"], SYNC_REPO_DIR).stdout.strip()
        if status:
            commit = _run_git(
                ["commit", "-m", f"Auto-sync Hu Tao gallery ({len(manifest_entries)} images)"],
                SYNC_REPO_DIR,
            )
            if commit.returncode != 0 and "nothing to commit" not in (commit.stdout + commit.stderr):
                return False, False, f"Lỗi commit đồng bộ: {commit.stderr.strip()[:120]}"

        push = _run_git(["push", "origin", f"HEAD:refs/heads/{branch}"], SYNC_REPO_DIR)
        if push.returncode != 0:
            # Retry after fetching remote in case updated from another device
            _run_git(["fetch", "--depth=1", "origin", branch], SYNC_REPO_DIR)
            _run_git(["rebase", "-X", "theirs", f"origin/{branch}"], SYNC_REPO_DIR)
            push2 = _run_git(["push", "origin", f"HEAD:refs/heads/{branch}"], SYNC_REPO_DIR)
            if push2.returncode != 0:
                err = (push2.stderr or push2.stdout).strip().splitlines()
                short_err = err[-1] if err else "Không thể kết nối GitHub"
                return False, False, f"Lỗi đẩy lên Web: {short_err[:120]}"

        return True, True, f"Đã đồng bộ lên Web ({len(manifest_entries)} ảnh)"

    # --- Mode B: Pure GitHub REST API Sync (Zero git CLI — used when GitHub Token is set) ---

    def _sync_via_github_api(self) -> tuple[bool, bool, str]:
        repo = self.config.github_repo.strip()
        branch = self.config.gallery_branch.strip()
        token = self.config.github_token.strip()
        api_base = f"https://api.github.com/repos/{repo}"
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }

        local_items = self._scan_local_images()

        # Check current branch ref & existing tree blobs so we only upload NEW files
        parent_sha: Optional[str] = None
        existing_tree_blobs: dict[str, str] = {}
        ref_res = requests.get(f"{api_base}/git/refs/heads/{branch}", headers=headers, timeout=20)
        if ref_res.status_code == 200:
            parent_sha = ref_res.json()["object"]["sha"]
            commit_res = requests.get(f"{api_base}/git/commits/{parent_sha}", headers=headers, timeout=20)
            if commit_res.status_code == 200:
                base_tree_sha = commit_res.json()["tree"]["sha"]
                tree_res = requests.get(
                    f"{api_base}/git/trees/{base_tree_sha}?recursive=1",
                    headers=headers,
                    timeout=20,
                )
                if tree_res.status_code == 200:
                    for node in tree_res.json().get("tree", []):
                        if node.get("type") == "blob":
                            existing_tree_blobs[node["path"]] = node["sha"]

        def upload_blob(raw_bytes: bytes) -> str:
            b64 = base64.b64encode(raw_bytes).decode("ascii")
            r = requests.post(
                f"{api_base}/git/blobs",
                headers=headers,
                json={"content": b64, "encoding": "base64"},
                timeout=45,
            )
            r.raise_for_status()
            return r.json()["sha"]

        thumbs_cache = SYNC_REPO_DIR / "_api_thumbs"
        thumbs_cache.mkdir(parents=True, exist_ok=True)

        tree_entries: list[dict] = []
        manifest_entries: list[dict] = []

        for src_path, info in local_items:
            img_rel = f"images/{src_path.name}"
            if img_rel in existing_tree_blobs:
                img_sha = existing_tree_blobs[img_rel]
            else:
                img_sha = upload_blob(src_path.read_bytes())
            tree_entries.append(
                {"path": img_rel, "mode": "100644", "type": "blob", "sha": img_sha}
            )

            thumb_name = f"{src_path.stem}_{info['sha256'][:6]}.webp"
            thumb_rel = f"thumbs/{thumb_name}"
            if thumb_rel in existing_tree_blobs:
                thumb_sha = existing_tree_blobs[thumb_rel]
                tree_entries.append(
                    {"path": thumb_rel, "mode": "100644", "type": "blob", "sha": thumb_sha}
                )
            else:
                local_thumb = thumbs_cache / thumb_name
                if generate_thumbnail(src_path, local_thumb):
                    thumb_sha = upload_blob(local_thumb.read_bytes())
                    tree_entries.append(
                        {"path": thumb_rel, "mode": "100644", "type": "blob", "sha": thumb_sha}
                    )
                else:
                    thumb_rel = img_rel

            manifest_entries.append(
                {
                    "id": info["sha256"][:16],
                    "filename": src_path.name,
                    "path": img_rel,
                    "thumb": thumb_rel,
                    "width": info.get("width", 0),
                    "height": info.get("height", 0),
                    "size": info.get("size", 0),
                    "sha256": info["sha256"],
                    "added_at": info.get("added_at", ""),
                    "source_url": info.get("source_url", ""),
                    "dominant_color": info.get("dominant_color", "#22141a"),
                }
            )

        manifest_bytes = json.dumps(
            self._build_manifest_dict(manifest_entries),
            indent=2,
            ensure_ascii=False,
        ).encode("utf-8")
        manifest_sha = upload_blob(manifest_bytes)
        tree_entries.append(
            {"path": "manifest.json", "mode": "100644", "type": "blob", "sha": manifest_sha}
        )

        # Create tree & commit
        new_tree_res = requests.post(
            f"{api_base}/git/trees",
            headers=headers,
            json={"tree": tree_entries},
            timeout=30,
        )
        new_tree_res.raise_for_status()
        new_tree_sha = new_tree_res.json()["sha"]

        commit_payload: dict = {
            "message": f"API auto-sync Hu Tao gallery ({len(manifest_entries)} images)",
            "tree": new_tree_sha,
        }
        if parent_sha:
            commit_payload["parents"] = [parent_sha]

        new_commit_res = requests.post(
            f"{api_base}/git/commits",
            headers=headers,
            json=commit_payload,
            timeout=30,
        )
        new_commit_res.raise_for_status()
        new_commit_sha = new_commit_res.json()["sha"]

        if parent_sha:
            upd = requests.patch(
                f"{api_base}/git/refs/heads/{branch}",
                headers=headers,
                json={"sha": new_commit_sha, "force": False},
                timeout=20,
            )
            upd.raise_for_status()
        else:
            crt = requests.post(
                f"{api_base}/git/refs",
                headers=headers,
                json={"ref": f"refs/heads/{branch}", "sha": new_commit_sha},
                timeout=20,
            )
            crt.raise_for_status()

        return True, True, f"Đã đồng bộ qua GitHub API ({len(manifest_entries)} ảnh)"
