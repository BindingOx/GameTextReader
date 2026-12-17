"""Reapply local customizations after GameTextReader upstream updates."""
import argparse
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import zipfile

REPO = "MertenNor/GameTextReader"
PATCH_BEGIN = "# >>> GameReader tray patch >>>"
PATCH_END = "# <<< GameReader tray patch <<<"
PRESERVED_FILES = {
    os.path.normpath("gametextreader/tray.py"),
    os.path.normpath("gametextreader/patcher.py"),
    os.path.normpath("tools/build_exe.py"),
}
SKIP_TOP_LEVEL = {".git", "Layouts", "__pycache__", ".venv", "venv", "GameTextReader.exe"}


def is_frozen():
    return bool(getattr(sys, "frozen", False))


def get_project_root():
    if is_frozen():
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(path):
    with io.open(path, "r", encoding="utf-8") as f:
        return f.read()


def _write(path, text):
    with io.open(path, "w", encoding="utf-8") as f:
        f.write(text)


def _insert_after_line(text, needle, block, marker=PATCH_BEGIN):
    if marker in text:
        return text, False
    idx = text.find(needle)
    if idx < 0:
        raise RuntimeError(f"Patch anchor not found: {needle!r}")
    end = text.find("\n", idx)
    if end < 0:
        end = len(text)
    else:
        end += 1
    return text[:end] + block + text[end:], True


def _patch_game_text_reader(path):
    text = _read(path)
    changed = False
    imp = "from ..windows.common import set_window_icon, add_info_icon"
    if "from ..tray import TraySupportMixin" not in text:
        text, did = _insert_after_line(
            text, imp,
            "from ..tray import TraySupportMixin\n")
        changed = changed or did
        if not did:
            raise RuntimeError("Tray import block could not be applied")

    if "class GameTextReader(TraySupportMixin):" not in text:
        new_text, count = re.subn(
            r"(?m)^class GameTextReader(\([^)]*\))?:",
            "class GameTextReader(TraySupportMixin):",
            text, count=1)
        if count == 0:
            raise RuntimeError("GameTextReader class declaration not found")
        text = new_text
        changed = True

    protocol = 'root.protocol("WM_DELETE_WINDOW", self.on_window_close)'
    if "self._init_tray(root)" not in text:
        block = (
            f"        {PATCH_BEGIN} (init)\n"
            "        self._init_tray(root)\n"
            f"        {PATCH_END}\n"
        )
        text, did = _insert_after_line(text, protocol, block)
        changed = changed or did
        if not did:
            raise RuntimeError("Tray init block could not be applied")

    if "self._stop_tray()" not in text:
        cleanup_idx = text.find("    def cleanup(self):")
        if cleanup_idx < 0:
            raise RuntimeError("cleanup method not found")
        try_idx = text.find("        try:", cleanup_idx)
        if try_idx < 0:
            raise RuntimeError("cleanup try block not found")
        line_end = text.find("\n", try_idx) + 1
        block = (
            f"            {PATCH_BEGIN} (cleanup)\n"
            "            self._stop_tray()\n"
            f"            {PATCH_END}\n"
        )
        text = text[:line_end] + block + text[line_end:]
        changed = True

    if changed:
        _write(path, text)
    return changed


def _patch_update_checker(path):
    text = _read(path)
    changed = False
    imp = "from .window_geometry import apply_window_geometry"
    if "from .patcher import start_auto_update" not in text:
        text, did = _insert_after_line(
            text, imp,
            "from .patcher import start_auto_update\n")
        changed = changed or did
        if not did:
            raise RuntimeError("Patcher import block could not be applied")

    if "start_auto_update(root" not in text:
        close_button = '    ttk.Button(button_frame, text="Close", command=close_popup).pack(side=\'right\', padx=5)'
        block = (
            f"    {PATCH_BEGIN} (update button)\n"
            "    if not is_news_update:\n"
            "        def _start_update():\n"
            "            popup.destroy()\n"
            "            start_auto_update(root, remote_version, download_url)\n"
            '        ttk.Button(button_frame, text="Update & restart", command=_start_update).pack(side="right", padx=5)\n'
            f"    {PATCH_END}\n"
        )
        text, did = _insert_after_line(text, close_button, block)
        if not did:
            raise RuntimeError("Update popup button anchor not found")
        changed = True

    if changed:
        _write(path, text)
    return changed


def apply_patches(project_root):
    changed = []
    gtr = os.path.join(project_root, "gametextreader", "core", "game_text_reader.py")
    uc = os.path.join(project_root, "gametextreader", "update_checker.py")
    if not os.path.exists(gtr) or not os.path.exists(uc):
        raise RuntimeError("GameTextReader source tree not found at " + project_root)
    if _patch_game_text_reader(gtr):
        changed.append(gtr)
    if _patch_update_checker(uc):
        changed.append(uc)
    return changed


def _download_latest_source(temp_dir):
    import requests
    api = "https://api.github.com/repos/%s/releases/latest" % REPO
    headers = {"User-Agent": "GameTextReader-Patcher", "Accept": "application/vnd.github+json"}
    resp = requests.get(api, timeout=20, headers=headers)
    resp.raise_for_status()
    release = resp.json()
    zip_url = release.get("zipball_url")
    tag = release.get("tag_name", "main")
    if not zip_url:
        zip_url = "https://api.github.com/repos/%s/zipball/main" % REPO
    data = requests.get(zip_url, timeout=120, headers=headers)
    data.raise_for_status()
    archive = os.path.join(temp_dir, "update.zip")
    with open(archive, "wb") as f:
        f.write(data.content)
    extract_dir = os.path.join(temp_dir, "src")
    with zipfile.ZipFile(archive) as zf:
        zf.extractall(extract_dir)
    for name in os.listdir(extract_dir):
        root = os.path.join(extract_dir, name)
        if os.path.isdir(root) and os.path.exists(os.path.join(root, "main.py")):
            return root, tag
    raise RuntimeError("Downloaded archive does not contain main.py")


def _copy_upstream(src_root, dest_root):
    for entry in os.listdir(src_root):
        if entry in SKIP_TOP_LEVEL:
            continue
        src = os.path.join(src_root, entry)
        if os.path.isdir(src):
            for dirpath, dirnames, filenames in os.walk(src):
                dirnames[:] = [d for d in dirnames if d not in ("__pycache__", ".git")]
                rel_dir = os.path.relpath(dirpath, src_root)
                for filename in filenames:
                    rel = os.path.normpath(os.path.join(rel_dir, filename))
                    if rel in PRESERVED_FILES:
                        continue
                    target = os.path.join(dest_root, rel)
                    os.makedirs(os.path.dirname(target), exist_ok=True)
                    shutil.copy2(os.path.join(dirpath, filename), target)
        else:
            target = os.path.join(dest_root, entry)
            shutil.copy2(src, target)


def download_and_apply_update(project_root):
    with tempfile.TemporaryDirectory(prefix="gtr_update_") as tmp:
        src_root, tag = _download_latest_source(tmp)
        for rel in PRESERVED_FILES:
            source = os.path.join(project_root, rel)
            if os.path.exists(source):
                target = os.path.join(src_root, rel)
                os.makedirs(os.path.dirname(target), exist_ok=True)
                shutil.copy2(source, target)
        apply_patches(src_root)
        _copy_upstream(src_root, project_root)
    for dirpath, dirnames, filenames in os.walk(project_root):
        dirnames[:] = [d for d in dirnames if d not in (".git", ".venv", "venv", "Layouts", "dist", "build", "tools")]
        if "__pycache__" in dirnames:
            shutil.rmtree(os.path.join(dirpath, "__pycache__"), ignore_errors=True)
            dirnames.remove("__pycache__")
    return tag


def _find_python(project_root):
    venv_python = os.path.join(project_root, ".venv", "Scripts", "python.exe")
    if os.path.exists(venv_python):
        return venv_python
    venv_python = os.path.join(project_root, ".venv", "bin", "python")
    if os.path.exists(venv_python):
        return venv_python
    for name in ("python", "python3", "py"):
        path = shutil.which(name)
        if path:
            return path
    return None


def _show_error(message):
    try:
        import tkinter as tk
        from tkinter import messagebox
        r = tk.Tk()
        r.withdraw()
        messagebox.showerror("GameTextReader Update", message)
        r.destroy()
    except Exception:
        print(message)


def _native_error(message):
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(
                None, message, "GameTextReader Update", 0x10)
            return
        except Exception:
            pass
    print(message, file=sys.stderr)


def _restart_from_source(root, project_root):
    exe = sys.executable
    args = [exe, os.path.join(project_root, "main.py")]
    subprocess.Popen(args, cwd=project_root)
    root.destroy()


def _start_frozen_rebuild(project_root):
    python = _find_python(project_root)
    if not python:
        raise RuntimeError("Python was not found, so the EXE cannot be rebuilt.")
    script = os.path.join(project_root, "gametextreader", "patcher.py")
    exe = sys.executable
    creation = 0
    if os.name == "nt":
        creation = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    log_path = os.path.join(project_root, "patcher_rebuild.log")
    log_file = open(log_path, "w", encoding="utf-8")
    subprocess.Popen(
        [python, script, "--rebuild", "--root", project_root, "--exe", exe,
         "--parent-pid", str(os.getpid())],
        cwd=project_root, creationflags=creation,
        stdout=log_file, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)


def start_auto_update(root, remote_version=None, download_url=None):
    project_root = get_project_root()

    def worker():
        try:
            tag = download_and_apply_update(project_root)
            if is_frozen():
                _start_frozen_rebuild(project_root)
            def finish():
                if is_frozen():
                    root.destroy()
                else:
                    _restart_from_source(root, project_root)
            root.after(0, finish)
        except Exception as e:
            msg = f"Could not apply update: {e}"
            root.after(0, lambda m=msg: _show_error(m))

    threading.Thread(target=worker, daemon=True, name="GameTextReaderPatcher").start()


def _wait_for_process_exit(pid, timeout=60.0):
    if os.name == "nt":
        import ctypes
        SYNCHRONIZE = 0x00100000
        handle = ctypes.windll.kernel32.OpenProcess(SYNCHRONIZE, False, pid)
        if not handle:
            return
        try:
            ctypes.windll.kernel32.WaitForSingleObject(handle, int(timeout * 1000))
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)
        return
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            os.kill(pid, 0)
        except OSError:
            return
        time.sleep(0.5)


def rebuild_exe(project_root, exe_path, parent_pid=None):
    if parent_pid:
        _wait_for_process_exit(parent_pid)
    build_script = os.path.join(project_root, "tools", "build_exe.py")
    if not os.path.exists(build_script):
        raise RuntimeError("Build script not found: " + build_script)
    python = sys.executable
    subprocess.run([python, build_script], cwd=project_root, check=True)
    new_exe = os.path.join(project_root, "dist", "GameTextReader.exe")
    if not os.path.exists(new_exe):
        raise RuntimeError("Build did not produce " + new_exe)
    target = exe_path or os.path.join(project_root, "GameTextReader.exe")
    for _ in range(20):
        try:
            shutil.copy2(new_exe, target)
            break
        except PermissionError:
            time.sleep(0.5)
    else:
        raise RuntimeError("Could not replace " + target)
    subprocess.Popen([target], cwd=project_root)


def main():
    parser = argparse.ArgumentParser(description="GameTextReader update patcher")
    parser.add_argument("action", nargs="?", default="update", choices=["update", "patch"])
    parser.add_argument("--root", default=None)
    parser.add_argument("--rebuild", action="store_true")
    parser.add_argument("--exe", default=None)
    parser.add_argument("--parent-pid", type=int, default=None)
    args = parser.parse_args()
    root = args.root or get_project_root()
    try:
        if args.rebuild:
            rebuild_exe(root, args.exe, args.parent_pid)
        elif args.action == "patch":
            changed = apply_patches(root)
            print("Patched: " + (", ".join(changed) if changed else "already up to date"))
        else:
            tag = download_and_apply_update(root)
            print(f"Updated to {tag} and reapplied local patches.")
    except Exception as e:
        message = f"Patcher error: {e}"
        if args.rebuild:
            _native_error(message)
        else:
            print(message, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
