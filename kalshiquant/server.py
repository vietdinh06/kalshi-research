"""Local-only dashboard: python -m kalshiquant.server -> http://127.0.0.1:8765"""
import json
import uvicorn
from fastapi import FastAPI
from fastapi.responses import FileResponse
from .config import ROOT, STATE

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


def read(name):
    p = STATE / f"{name}.json"
    try:
        return json.loads(p.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return None


@app.get("/api/state")
def state():
    p = STATE / "log.jsonl"
    log = [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []
    names = ("phases", "ingest", "results", "sports", "crypto", "crypto_live", "recorder", "opportunities", "paper", "audit")
    return {"log": log[::-1]} | {n: read(n) for n in names}


@app.get("/")
def index():
    return FileResponse(ROOT / "web" / "index.html", headers={
        "Cache-Control": "no-store",
        "Content-Security-Policy": "default-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'"})


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8765, log_level="warning")
