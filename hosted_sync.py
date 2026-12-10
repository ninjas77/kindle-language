"""One-shot Kindle MTP -> hosted account sync, and local browser pairing."""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import plistlib
import sqlite3
import subprocess
import tempfile
import time
import re
import shutil
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
DATA = Path.home() / "Library/Application Support/Kindle Language/hosted-sync"
SESSION = DATA / "hosted_sync_session.json"
STATE = DATA / "hosted_sync_state.json"
MTP = Path("/Applications/OpenMTP.app/Contents/Resources/bin/mtp-cli")
ORIGIN = "https://ninjas77.github.io"
SUPABASE = "https://jelulwheelpuwxpdkduo.supabase.co"
PUBLISHABLE = os.environ.get("KINDLE_SUPABASE_PUBLISHABLE_KEY", "")
LABEL = "com.kindlelanguage.hostedsync"


def save_private(path: Path, data: dict) -> None:
    DATA.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".sync-", dir=DATA)
    try:
        with os.fdopen(fd, "w") as stream:
            json.dump(data, stream)
        os.chmod(name, 0o600)
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def read_json(path: Path) -> dict:
    return json.loads(path.read_text()) if path.exists() else {}


def api(method: str, path: str, payload: object | None = None, token: str = "") -> object:
    headers = {"apikey": PUBLISHABLE, "Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = Request(SUPABASE + path, data=json.dumps(payload).encode() if payload is not None else None,
                  headers=headers, method=method)
    try:
        with urlopen(req, timeout=30) as response:
            body = response.read()
            return json.loads(body) if body else {}
    except HTTPError as exc:
        raise RuntimeError(f"Supabase HTTP {exc.code}: {exc.read(300).decode(errors='replace')}") from exc


def refresh_session() -> dict:
    session = read_json(SESSION)
    if not session:
        raise RuntimeError("Pair this Mac from the signed-in website first.")
    fresh = api("POST", "/auth/v1/token?grant_type=refresh_token",
                {"refresh_token": session["refresh_token"]})
    updated = {"access_token": fresh["access_token"], "refresh_token": fresh["refresh_token"],
               "user_id": fresh["user"]["id"]}
    if updated["user_id"] != session["user_id"]:
        raise RuntimeError("Account changed during token refresh.")
    save_private(SESSION, updated)
    return updated


def mounted_vocab() -> Path | None:
    volumes = Path("/Volumes")
    for root in volumes.iterdir() if volumes.exists() else []:
        if not root.is_dir() or root.is_symlink():
            continue
        for rel in ("system/vocabulary/vocab.db", "documents/system/vocabulary/vocab.db"):
            path = root / rel
            if path.is_file():
                return path
    return None


def read_vocab() -> bytes | None:
    mounted = mounted_vocab()
    if mounted:
        return mounted.read_bytes()
    if not MTP.exists():
        return None
    with tempfile.TemporaryDirectory() as folder:
        try:
            result = subprocess.run([str(MTP), "-b"], input="cd system/vocabulary\nget vocab.db\nexit\n",
                                    text=True, capture_output=True, cwd=folder, timeout=35)
        except subprocess.TimeoutExpired:
            return None
        candidate = Path(folder) / "vocab.db"
        if not candidate.is_file():
            if "no mtp device found" not in result.stderr.lower():
                print("Kindle MTP not ready; close OpenMTP if it is using the USB connection.")
            return None
        return candidate.read_bytes()


def kindle_time(value: object) -> str | None:
    from datetime import datetime, timezone
    try:
        number = float(value)
        return datetime.fromtimestamp(number / 1000 if number > 1e11 else number, timezone.utc).isoformat() if number else None
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def parse_vocab(payload: bytes) -> list[dict]:
    if not payload.startswith(b"SQLite format 3\0"):
        raise ValueError("Kindle vocabulary is not a SQLite database")
    with tempfile.NamedTemporaryFile(suffix=".db") as temp:
        temp.write(payload)
        temp.flush()
        con = sqlite3.connect(f"file:{temp.name}?mode=ro", uri=True)
        con.row_factory = sqlite3.Row
        try:
            tables = {r[0].upper() for r in con.execute("select name from sqlite_master where type='table'")}
            if not {"WORDS", "LOOKUPS"} <= tables:
                raise ValueError("Kindle vocabulary tables are missing")
            book = "BOOK_INFO" in tables
            sql = ("select w.id,w.word,w.stem,w.lang,w.category,l.usage,l.timestamp,"
                   + ("b.title" if book else "null") + " as book from WORDS w "
                   "left join LOOKUPS l on l.rowid=(select l2.rowid from LOOKUPS l2 where l2.word_key=w.id "
                   "order by l2.timestamp desc,l2.rowid desc limit 1) "
                   + ("left join BOOK_INFO b on b.id=l.book_key" if book else ""))
            rows = con.execute(sql).fetchall()
        finally:
            con.close()
    return [dict(kindle_id=str(r["id"]), word=(r["word"] or r["stem"] or "").strip(),
                 stem=r["stem"] or "", lang="es" if str(r["lang"] or "").startswith("es") else "en",
                 context=r["usage"] or "", book=r["book"] or "", kindle_mastered=r["category"] == 100,
                 looked_up_at=kindle_time(r["timestamp"])) for r in rows if (r["word"] or r["stem"] or "").strip()]


def known_kindle_ids(token: str) -> set[str]:
    result = set()
    for table in ("words", "deleted_kindle_words"):
        for offset in range(0, 100000, 1000):
            rows = api("GET", f"/rest/v1/{table}?select=kindle_id&limit=1000&offset={offset}", token=token)
            result.update(row["kindle_id"] for row in rows if row["kindle_id"])
            if len(rows) < 1000:
                break
    return result


def dictionary_meaning(item: dict) -> str:
    for term in dict.fromkeys(filter(None, (item["stem"], item["word"]))):
        url = "https://en.wiktionary.org/api/rest_v1/page/definition/" + quote(term, safe="")
        try:
            with urlopen(Request(url, headers={"User-Agent": "KindleLanguage/1.0 (personal vocabulary sync)"}), timeout=12) as response:
                entries = json.load(response).get(item["lang"], [])
            definition = next((d.get("definition", "") for e in entries for d in e.get("definitions", []) if d.get("definition")), "")
            if definition:
                clean = re.sub(r"<style\b[^>]*>.*?</style>", "", definition, flags=re.I | re.S)
                clean = html.unescape(re.sub(r"<[^>]+>", "", clean)).strip()
                return clean.split(" .mw-parser-output")[0][:300]
        except (HTTPError, ValueError, TimeoutError, OSError):
            continue
    return ""


def sync_once() -> None:
    payload = read_vocab()
    if payload is None:
        return
    digest = hashlib.sha256(payload).hexdigest()
    state = read_json(STATE)
    account = read_json(SESSION)
    if state.get("digest") == digest and state.get("user_id") == account.get("user_id"):
        return
    items = parse_vocab(payload)
    session = refresh_session()
    known = known_kindle_ids(session["access_token"])
    for item in items:
        if item["kindle_id"] not in known:
            item["meaning"] = dictionary_meaning(item)
    for start in range(0, len(items), 100):
        api("POST", "/rest/v1/rpc/import_kindle_batch", {"items": items[start:start + 100]}, session["access_token"])
    save_private(STATE, {"digest": digest, "count": len(items), "user_id": session["user_id"]})
    print(f"Synced {len(items)} Kindle words to the hosted account.")


def pair() -> None:
    if not PUBLISHABLE:
        raise RuntimeError("Set KINDLE_SUPABASE_PUBLISHABLE_KEY before pairing")

    paired = False

    class Handler(BaseHTTPRequestHandler):
        def end_headers(self):
            if self.headers.get("Origin") == ORIGIN:
                self.send_header("Access-Control-Allow-Origin", ORIGIN)
                self.send_header("Access-Control-Allow-Private-Network", "true")
                self.send_header("Access-Control-Allow-Headers", "Content-Type")
                self.send_header("Access-Control-Allow-Methods", "POST, OPTIONS")
            super().end_headers()

        def do_OPTIONS(self):
            self.send_response(204 if self.headers.get("Origin") == ORIGIN else 403)
            self.end_headers()

        def do_POST(self):
            nonlocal paired
            if self.path != "/pair" or self.headers.get("Origin") != ORIGIN:
                self.send_error(403)
                return
            try:
                length = int(self.headers.get("Content-Length", 0))
                if length > 10000:
                    raise ValueError("Pairing request too large")
                tokens = json.loads(self.rfile.read(length))
                account = api("GET", "/auth/v1/user", token=tokens["access_token"])
                user_id = account["id"]
                save_private(SESSION, {"access_token": tokens["access_token"],
                                       "refresh_token": tokens["refresh_token"], "user_id": user_id})
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"paired":true}')
                paired = True
            except (KeyError, ValueError, RuntimeError) as exc:
                self.send_response(400)
                self.end_headers()
                self.wfile.write(json.dumps({"error": str(exc)}).encode())

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 8765), Handler)
    server.timeout = 2
    print("Pairing is ready. Click 'Connect this Mac' in the signed-in website within two minutes.", flush=True)
    deadline = time.monotonic() + 120
    while not paired and time.monotonic() < deadline:
        server.handle_request()
    server.server_close()
    if not paired:
        raise RuntimeError("Pairing timed out")
    print("This Mac is paired to your account.")


def pair_file() -> None:
    if not PUBLISHABLE:
        raise RuntimeError("Set KINDLE_SUPABASE_PUBLISHABLE_KEY before pairing")
    candidates = sorted(Path.home().joinpath("Downloads").glob("kindle-language-pair*.json"),
                        key=lambda p: p.stat().st_mtime, reverse=True)
    if not candidates:
        raise RuntimeError("Download the pairing file from the signed-in website first")
    path = candidates[0]
    if time.time() - path.stat().st_mtime > 300:
        raise RuntimeError("Pairing file is more than five minutes old; download it again")
    tokens = json.loads(path.read_text())
    account = api("GET", "/auth/v1/user", token=tokens["access_token"])
    save_private(SESSION, {"access_token": tokens["access_token"],
                           "refresh_token": tokens["refresh_token"], "user_id": account["id"]})
    path.unlink()
    print("This Mac is paired to your account. The temporary pairing file was removed.")


def install() -> None:
    if not PUBLISHABLE:
        raise RuntimeError("Set KINDLE_SUPABASE_PUBLISHABLE_KEY before installing")
    agent_dir = Path.home() / "Library/LaunchAgents"
    agent_dir.mkdir(parents=True, exist_ok=True)
    path = agent_dir / f"{LABEL}.plist"
    DATA.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(DATA, 0o700)
    for name in ("hosted_sync_session.json", "hosted_sync_state.json"):
        old = ROOT / "data" / name
        target = DATA / name
        if old.exists() and not target.exists():
            shutil.copy2(old, target)
            os.chmod(target, 0o600)
            old.unlink()
    installed_script = DATA / "hosted_sync.py"
    if (ROOT / "hosted_sync.py").resolve() != installed_script.resolve():
        shutil.copy2(ROOT / "hosted_sync.py", installed_script)
    config = {"Label": LABEL, "ProgramArguments": ["/usr/bin/python3", str(installed_script), "once"],
              "EnvironmentVariables": {"KINDLE_SUPABASE_PUBLISHABLE_KEY": PUBLISHABLE},
              "StartInterval": 60, "RunAtLoad": True,
              "StandardOutPath": str(DATA / "hosted_sync.log"), "StandardErrorPath": str(DATA / "hosted_sync.log")}
    subprocess.run(["launchctl", "bootout", f"gui/{os.getuid()}", str(path)], capture_output=True)
    path.write_bytes(plistlib.dumps(config))
    subprocess.run(["launchctl", "bootstrap", f"gui/{os.getuid()}", str(path)], check=True)
    print(f"Installed {path}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["once", "pair", "pair-file", "install"])
    args = parser.parse_args()
    {"once": sync_once, "pair": pair, "pair-file": pair_file, "install": install}[args.action]()
