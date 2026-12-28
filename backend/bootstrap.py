"""Shared startup for the provided shell and Windows launchers."""

import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import venv

root = Path(__file__).resolve().parents[1]
frontend = root / "frontend"
env = root / ".venv"
exe = env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def signature(files):
    h = hashlib.sha256()
    for path in sorted(files):
        if path.is_file():
            h.update(str(path.relative_to(root)).encode())
            h.update(path.read_bytes())
    return h.hexdigest()


def ensure(label, files, outputs, command, cwd):
    stamp = env / (".novel-" + label)
    version = signature(files)
    if (
        stamp.exists()
        and stamp.read_text() == version
        and all(p.exists() for p in outputs)
    ):
        return
    print("准备 " + label, flush=True)
    subprocess.run(command, cwd=cwd, check=True)
    stamp.write_text(version)


def main():
    if sys.version_info[:2] != (3, 12):
        raise SystemExit("请使用 Python 3.12")
    if not exe.exists():
        venv.create(env, with_pip=True)
    req = root / "backend/requirements.txt"
    ensure("backend", [req], [exe], [exe, "-m", "pip", "install", "-r", req], root)
    npm = shutil.which("npm")
    if not npm:
        raise SystemExit("请安装 Node.js 22.12+ 和 npm")
    deps = [frontend / "package.json", frontend / "package-lock.json"]
    ensure(
        "packages",
        deps,
        [frontend / "node_modules/vite/package.json"],
        [npm, "ci"],
        frontend,
    )
    sources = deps + [
        frontend / name for name in ["index.html", "vite.config.ts", "tsconfig.json"]
    ]
    for name in ("src", "public"):
        sources.extend((frontend / name).rglob("*"))
    ensure(
        "frontend",
        sources,
        [frontend / "dist/index.html", frontend / "dist/sw.js"],
        [npm, "run", "build"],
        frontend,
    )
    os.chdir(root)
    os.execv(exe, [str(exe), "backend/launch.py"])


if __name__ == "__main__":
    main()
