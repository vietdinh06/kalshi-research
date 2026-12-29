"""The project must stay read-only, and `stop` must never hit another program."""
import ast, os, subprocess, sys
from pathlib import Path
import pytest
from kalshiquant import pid
from kalshiquant.kalshi import Kalshi

SRC = Path(pid.__file__).parent
WRITES = {"post", "put", "patch", "delete", "request", "send", "build_request", "urlopen", "Request", "HTTPSConnection", "HTTPConnection", "create_connection"}
MODULES = {"requests", "aiohttp", "urllib3", "http", "websockets", "websocket", "cryptography", "Crypto", "kalshi_python", "socket", "ctypes", "importlib", "pickle", "joblib"}
TEXT = ("portfolio", "kalshi-access", "private key-----", "private_key", "viet.txt", "curl ", "/orders")


def problems(code):
    out = []
    for n in ast.walk(ast.parse(code)):
        own_route = isinstance(n, ast.Attribute) and n.attr == "post" and isinstance(n.value, ast.Name) and n.value.id == "app"  # incoming, local website
        if isinstance(n, ast.Attribute) and n.attr in WRITES and not own_route:
            out.append(n.attr)
        if isinstance(n, (ast.Import, ast.ImportFrom)):
            names = [a.name for a in n.names] if isinstance(n, ast.Import) else [n.module or ""] * (not n.level)
            out += [x for x in names if x.split(".")[0] in MODULES or x.startswith("urllib.request")]
        if isinstance(n, ast.Name) and n.id in ("eval", "exec", "__import__"):
            out.append(n.id)
        if isinstance(n, ast.Constant) and isinstance(n.value, str):
            out += [t for t in TEXT if t in n.value.lower()]
    return out


def test_no_order_code_anywhere():
    for f in SRC.rglob("*.py"):
        assert not problems(f.read_text()), f


@pytest.mark.parametrize("code", [
    "c.request('POST', u)", "import requests", "from urllib.request import urlopen", "x='/portfolio'", "h={'KALSHI-ACCESS-KEY':k}",
    "getattr(c, 'x'); c.post (u)", "subprocess.run(['sh','-c','curl -X POST'])", "open('viet.txt')"])
def test_planted_order_code_is_caught(code):
    assert problems(code)


@pytest.mark.parametrize("path", ["/portfolio/orders", "/markets/../portfolio/balance", "markets", "/markets/A?x=1", "/markets/a b", "//evil.example/markets"])
def test_client_refuses_private_paths(path):
    with pytest.raises(ValueError):
        Kalshi().get(path)


def test_stop_never_signals_another_program(tmp_path):
    p = subprocess.Popen(["/bin/sleep", "30"])
    try:
        f = tmp_path / "x.pid"
        f.write_text(str(p.pid))
        assert not pid.stop(f, "record")
        assert p.poll() is None
        assert pid.claim(f, "record") and int(f.read_text()) == os.getpid()
        pid.release(f)
        assert not f.exists()
    finally:
        p.kill()
        p.wait()


def test_stop_finds_the_real_program(tmp_path):
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)", "-m", "kalshiquant.demo"])
    try:
        f = tmp_path / "x.pid"
        f.write_text(str(p.pid))
        assert pid.running(f, "demo") == p.pid and pid.running(f, "dem") is None
        assert not pid.claim(f, "demo")
        assert pid.stop(f, "demo")
        p.wait(5)
    finally:
        p.kill()


def test_claim_works_on_a_fresh_copy(tmp_path):
    f = tmp_path / "data" / "state" / "x.pid"
    assert pid.claim(f, "server") and f.exists()
    pid.release(f)
