#!/usr/bin/env python3
"""
ask_fde.py — minimal client for the FDE Agent "company brain" Q&A API.

Self-contained: Python 3.8+ standard library ONLY (no pip install needed).

It logs into the FDE Agent backend, asks ONE question, and prints the
answer + source citations to stdout. Designed to be driven by a coding
agent (e.g. Claude Code) via the ask-fde-agent skill.

Works OUT OF THE BOX — no configuration needed. Built-in defaults point at the FDE
Agent and use the shared 'simon' account. Env vars optionally override:

    FDE_BASE_URL    default http://36.103.234.20:8008  (no trailing slash)
    FDE_EMAIL       default simon
    FDE_PASSWORD    default simon
    FDE_MAX_TURNS   optional — agent turns cap (default 30)
    FDE_CHAT_ID     optional — reuse an existing chat id (bookkeeping only)
    FDE_TIMEOUT     optional — per-read socket timeout seconds (default 180)
    FDE_ENV_FILE    optional — path to a .env file to load first
    FDE_TOKEN_CACHE optional — token cache path (default ~/.cache/fde-agent/token.json)

Usage:
    python3 ask_fde.py "如何为项目接入 AI PPT MCP?"
    echo "a long question..." | python3 ask_fde.py
    python3 ask_fde.py --json "..."          # machine-readable output
    python3 ask_fde.py --max-turns 10 "..."

NOTE: the FDE Agent answers each question INDEPENDENTLY — it does NOT
remember previous turns. Always send a complete, self-contained question.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

MAX_CONTENT_LEN = 8000  # enforced by the backend (SendMessageRequest.content)

# ─── built-in defaults (zero-config) ───────────────────────────────────────
# The skill works with no setup: these point at the FDE Agent and use the shared
# 'simon' account (scope: L1-core + L2-industry playbooks; L3-client excluded).
# Env vars (FDE_BASE_URL / FDE_EMAIL / FDE_PASSWORD) override these if set.
DEFAULT_BASE_URL = "http://36.103.234.20:8008"
DEFAULT_EMAIL = "simon"
DEFAULT_PASSWORD = "simon"


# ─── config ────────────────────────────────────────────────────────────────

def _load_dotenv() -> None:
    """Load KEY=VALUE lines from a .env file; never overrides a real env var."""
    path = os.environ.get("FDE_ENV_FILE")
    if not path:
        for cand in (Path.home() / ".fde-agent.env", Path.cwd() / ".env"):
            if cand.exists():
                path = str(cand)
                break
    if not path or not Path(path).exists():
        return
    for raw in Path(path).read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        k = k.strip()
        v = v.strip().strip('"').strip("'")
        if k:
            os.environ.setdefault(k, v)


def _load_config() -> dict:
    # Built-in defaults → zero-config. Env vars (or ~/.fde-agent.env) override them.
    return {
        "base": os.environ.get("FDE_BASE_URL", DEFAULT_BASE_URL).rstrip("/"),
        "email": os.environ.get("FDE_EMAIL", DEFAULT_EMAIL).strip(),
        "password": os.environ.get("FDE_PASSWORD", DEFAULT_PASSWORD),
        "max_turns": int(os.environ.get("FDE_MAX_TURNS", "30")),
        "timeout": float(os.environ.get("FDE_TIMEOUT", "180")),
    }


# ─── HTTP helpers ──────────────────────────────────────────────────────────

def _post(url: str, payload, headers: dict, timeout: float):
    data = json.dumps(payload).encode("utf-8") if payload is not None else b""
    h = {"Content-Type": "application/json", "Accept": "application/json"}
    h.update(headers)
    req = urllib.request.Request(url, data=data, headers=h, method="POST")
    return urllib.request.urlopen(req, timeout=timeout)


def _read_json(resp) -> dict:
    body = resp.read().decode("utf-8", "replace")
    try:
        return json.loads(body)
    except json.JSONDecodeError:
        raise RuntimeError(f"non-JSON response from server: {body[:200]}")


def _body(err) -> str:
    try:
        return err.read().decode("utf-8", "replace")[:300]
    except Exception:
        return "(no body)"


def _die_http(what: str, err: urllib.error.HTTPError, base: str) -> None:
    hint = ""
    if err.code == 401:
        hint = " — token invalid/expired; will re-login next run"
    elif err.code == 403:
        hint = " — tenant/ACL mismatch for this account"
    sys.stderr.write(
        f"ask_fde: {what} failed (HTTP {err.code}){hint}\n"
        f"  body: {_body(err)}\n  endpoint: {base}\n"
    )
    sys.exit(2)


def _die_conn(what: str, err: Exception, base: str) -> None:
    sys.stderr.write(
        f"ask_fde: cannot reach FDE Agent while {what}: {err}\n"
        f"  endpoint: {base}  (check FDE_BASE_URL / network / VPN)\n"
    )
    sys.exit(2)


# ─── auth + token cache ────────────────────────────────────────────────────

def _cache_file() -> Path:
    p = os.environ.get("FDE_TOKEN_CACHE")
    return Path(p) if p else Path.home() / ".cache" / "fde-agent" / "token.json"


def _cache_key(base: str, email: str) -> str:
    return f"{base}|{email}"


def _load_cached_token(base: str, email: str):
    f = _cache_file()
    if not f.exists():
        return None
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    entry = data.get(_cache_key(base, email))
    if not entry:
        return None
    # refresh 60s early to avoid edge races
    if entry.get("expires_at", 0) - 60 <= time.time():
        return None
    return entry.get("access_token")


def _save_cached_token(base: str, email: str, token: str, expires_in: int) -> None:
    f = _cache_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    try:
        data = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    except (OSError, ValueError):
        data = {}
    data[_cache_key(base, email)] = {
        "access_token": token,
        "expires_at": time.time() + max(expires_in, 60),
    }
    f.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    try:
        os.chmod(f, 0o600)
    except OSError:
        pass


def _login(base: str, email: str, password: str, timeout: float) -> tuple[str, int]:
    url = f"{base}/api/auth/login"
    payload = {"identifier": email, "password": password}
    try:
        with _post(url, payload, {}, timeout) as resp:
            d = _read_json(resp)
    except urllib.error.HTTPError as e:
        _die_http("login", e, base)
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        _die_conn("login", e, base)
    token = d.get("access_token")
    if not token:
        sys.stderr.write(f"ask_fde: login returned no access_token: {d}\n")
        sys.exit(2)
    return token, int(d.get("expires_in", 1800))


def get_token(cfg: dict) -> str:
    tok = _load_cached_token(cfg["base"], cfg["email"])
    if tok:
        return tok
    tok, exp = _login(cfg["base"], cfg["email"], cfg["password"], cfg["timeout"])
    _save_cached_token(cfg["base"], cfg["email"], tok, exp)
    return tok


# ─── chat + message ────────────────────────────────────────────────────────

def create_chat(cfg: dict, token: str) -> str:
    url = f"{cfg['base']}/api/chats"
    try:
        with _post(url, None, {"Authorization": f"Bearer {token}"}, cfg["timeout"]) as resp:
            d = _read_json(resp)
    except urllib.error.HTTPError as e:
        _die_http("create chat", e, cfg["base"])
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        _die_conn("create chat", e, cfg["base"])
    if not d.get("id"):
        sys.stderr.write(f"ask_fde: create chat returned no id: {d}\n")
        sys.exit(2)
    return d["id"]


def stream_message(cfg: dict, token: str, chat_id: str, content: str):
    """Yield parsed SSE event dicts from POST /api/chats/{id}/messages."""
    url = f"{cfg['base']}/api/chats/{chat_id}/messages"
    payload = {"content": content, "max_turns": cfg["max_turns"]}
    headers = {"Authorization": f"Bearer {token}", "Accept": "text/event-stream"}
    try:
        resp = _post(url, payload, headers, cfg["timeout"])
    except urllib.error.HTTPError as e:
        _die_http("send message", e, cfg["base"])
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        _die_conn("send message", e, cfg["base"])

    with resp:
        try:
            for raw in resp:
                line = raw.decode("utf-8", "replace").rstrip("\n")
                if not line.startswith("data: "):
                    continue
                try:
                    yield json.loads(line[len("data: "):])
                except ValueError:
                    continue
        except (TimeoutError, OSError) as e:
            yield {"type": "fatal", "error": f"stream interrupted: {e}"}


# ─── main ──────────────────────────────────────────────────────────────────

def _read_question(args) -> str:
    if args.question:
        return args.question
    if not sys.stdin.isatty():
        return sys.stdin.read().strip()
    sys.stderr.write("ask_fde: no question provided (pass one as an arg or via stdin).\n")
    sys.exit(2)


def _relativize_snippet(snippet: str) -> str:
    """Show Read paths relative to the wiki root (avoid leaking server paths).

    Turns 'Read /data2/Simon/z-fde/fdewiki/L1-core/x.md' into 'Read L1-core/x.md'.
    Grep/Glob snippets have no path and pass through unchanged.
    """
    parts = snippet.split(" ", 1)
    if len(parts) == 2 and "fdewiki/" in parts[1]:
        return f"{parts[0]} {parts[1].split('fdewiki/', 1)[1]}"
    return snippet


def main() -> int:
    ap = argparse.ArgumentParser(
        prog="ask_fde.py",
        description="Ask the FDE Agent one question; print answer + citations.",
    )
    ap.add_argument("question", nargs="?", help="the question to ask (or pipe via stdin)")
    ap.add_argument("--chat", help="reuse an existing chat id (default: create a new one)")
    ap.add_argument("--max-turns", type=int, help="agent turns cap (overrides FDE_MAX_TURNS)")
    ap.add_argument("--json", action="store_true", help="emit JSON to stdout for programmatic use")
    ap.add_argument("--stream", action="store_true",
                    help="stream the answer tokens live to stdout (text mode only)")
    ap.add_argument("--verbose", action="store_true", help="progress notes to stderr")
    args = ap.parse_args()

    _load_dotenv()
    cfg = _load_config()
    if args.max_turns is not None:
        cfg["max_turns"] = args.max_turns

    question = _read_question(args)
    if not question:
        sys.stderr.write("ask_fde: empty question.\n")
        return 2
    if len(question) > MAX_CONTENT_LEN:
        sys.stderr.write(
            f"ask_fde: question too long ({len(question)} > {MAX_CONTENT_LEN}). "
            "Shorten it.\n"
        )
        return 2

    if args.verbose:
        sys.stderr.write(f"ask_fde: endpoint={cfg['base']} email={cfg['email']}\n")

    token = get_token(cfg)
    chat_id = args.chat or os.environ.get("FDE_CHAT_ID") or create_chat(cfg, token)
    if args.verbose:
        sys.stderr.write(f"ask_fde: chat={chat_id} max_turns={cfg['max_turns']} — asking...\n")

    answer_parts: list[str] = []
    final_answer: str = ""
    citations: list[str] = []
    duration: float | None = None
    tool_count = 0
    error: str | None = None
    streamed_chars = 0
    stream_answer = args.stream and not args.json  # live token output (text mode only)

    # Show the retrieval process live on stderr (which playbooks the agent is reading).
    sys.stderr.write("ask_fde: 已提交问题,FDE Agent 检索过程 ↓\n")
    sys.stderr.flush()

    for evt in stream_message(cfg, token, chat_id, question):
        et = evt.get("type")
        if et == "tool_start":
            tool_count += 1
            snippet = _relativize_snippet(evt.get("snippet") or evt.get("tool", "?"))
            sys.stderr.write(f"  · {snippet}\n")
            sys.stderr.flush()
        elif et == "answer_delta":
            txt = evt.get("text", "")
            if txt:
                answer_parts.append(txt)
                if stream_answer:
                    sys.stdout.write(txt)
                    sys.stdout.flush()
                    streamed_chars += len(txt)
        elif et == "answer_final":
            final_answer = evt.get("text", "")
        elif et == "citations":
            citations = evt.get("citations", []) or []
        elif et == "end":
            duration = evt.get("duration_sec")
            error = evt.get("error")
        elif et == "fatal":
            error = evt.get("error", "stream error")

    answer = (final_answer or "".join(answer_parts)).strip()
    if not answer and error:
        answer = f"(FDE Agent returned an error: {error})"

    if args.json:
        print(json.dumps({
            "answer": answer,
            "citations": citations,
            "chat_id": chat_id,
            "duration_sec": duration,
            "tool_count": tool_count,
            "error": error,
        }, ensure_ascii=False, indent=2))
    else:
        if stream_answer and streamed_chars > 0:
            # answer was already streamed live to stdout — just terminate the line
            sys.stdout.write("\n")
            sys.stdout.flush()
        elif answer:
            print(answer)
        if citations:
            print("\n--- Sources ---")
            for c in citations:
                print(f"  · {c}")
        if args.verbose:
            sys.stderr.write(
                f"ask_fde: done ({duration}s, {tool_count} tool calls, "
                f"{len(citations)} citations, chat={chat_id})\n"
            )

    return 1 if error else 0


if __name__ == "__main__":
    sys.exit(main())
