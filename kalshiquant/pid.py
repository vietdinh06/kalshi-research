"""One copy of each background program, and `stop` only ever signals that program."""
import os, re, signal, subprocess
from pathlib import Path


def running(path, module):
    """The pid in `path`, only if that process really is `python -m kalshiquant.<module>`."""
    try:
        pid = int(Path(path).read_text())
    except (FileNotFoundError, ValueError):
        return None
    if pid <= 1:
        return None
    cmd = subprocess.run(["/bin/ps", "-ww", "-p", str(pid), "-o", "command="], capture_output=True, text=True, timeout=10).stdout
    return pid if re.search(rf"(^|/)python[\d.]*\s.*-m kalshiquant\.{re.escape(module)}(\s|$)", cmd.strip(), re.I) and not re.search(r"\sstop$", cmd.strip()) else None


def claim(path, module):
    """Record this process as the running copy, or return False if another copy is running."""
    p = running(path, module)
    if p and p != os.getpid():
        return False
    Path(path).parent.mkdir(parents=True, exist_ok=True)  # first run on a fresh copy
    Path(path).unlink(missing_ok=True)
    try:
        with open(path, "x") as f:  # fails if another copy got here first
            f.write(str(os.getpid()))
    except FileExistsError:
        return False
    return True


def release(path):
    try:
        if int(Path(path).read_text()) == os.getpid():
            Path(path).unlink()
    except (FileNotFoundError, ValueError):
        pass


def stop(path, module):
    p = running(path, module)
    if p:
        os.kill(p, signal.SIGTERM)
    return bool(p)
