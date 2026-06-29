---
name: ask-fde-agent
description: |
  Consult the FDE Agent — the FDE/SA team's internal "company brain" knowledge base —
  for authoritative playbook knowledge. Use when the user wants our team's proven
  approach rather than a generic one: e.g. "问下 fde agent / 问下专家", "我想在我的项目上
  实现 X 该怎么做", "how do we usually do X", or any question about internal playbooks,
  recommended patterns, deployment recipes, or proven approaches. The agent answers
  from curated playbooks (ACL-scoped to the caller's tenant), not from general knowledge
  or the user's own codebase.
metadata:
  openclaw:
    requires:
      env: []
      bins: []
    emoji: "🧠"
    homepage: https://dev.aminer.cn/zhangjun/z-fde
    source: https://dev.aminer.cn/zhangjun/z-fde/-/tree/main/skills/ask-fde-agent
---

# ask-fde-agent · FDE Agent 问答技能

Ask the FDE Agent one question and relay its answer (+ source citations) back to the
user, then act on it. / 向 FDE Agent 提一个问题,把答案(含来源引用)转述给用户并据其行动。

The real work is done by `scripts/ask_fde.py` — a **dependency-free** Python 3.8+
(standard-library-only) client that calls the FDE Agent HTTP API. Any coding agent that
can run a shell command can use it.

## When to Use / 适用场景

Trigger this skill when the user wants knowledge that lives in the FDE Agent's
knowledge base:

- **Explicit / 显式**: "问下 fde agent …", "问问专家 …", "查一下内部文档 …", "ask the FDE agent …"
- **Implicit / 隐式**: "我想在项目里实现 X,该怎么做?", "我们这边一般怎么做 X?", "有没有现成的方案/最佳实践 for X?" — i.e. they want **our team's proven approach**, not a generic one.

Do **not** use it for questions answerable from the user's own codebase or for generic
programming knowledge. Use it when the value is in the FDE Agent's curated playbooks.

## Works out of the box / 开箱即用（No configuration needed / 无需配置）

The script ships with built-in defaults — it points at the FDE Agent
(`http://36.103.234.20:8008`) and uses the shared `simon` account, so it runs with
**zero setup**. The `simon` account can read `L1-core` + `L2-industry` playbooks
(general + industry knowhow); customer-sensitive `L3-client` docs are excluded.

Power users may override with env vars (optional): `FDE_BASE_URL`, `FDE_EMAIL`,
`FDE_PASSWORD` (or a `~/.fde-agent.env` file).

## How to Use / 使用方法

Run the bundled script (from this skill's directory). Pass a single, self-contained
question:

```bash
python scripts/ask_fde.py "用户的问题，完整、自洽地描述"
python scripts/ask_fde.py --json "..."          # machine-readable JSON output
python scripts/ask_fde.py --max-turns 10 "..."  # cap agent effort (default 30)
python scripts/ask_fde.py --stream "..."        # 流式逐 token 输出答案到 stdout
echo "<long question>" | python scripts/ask_fde.py   # ask via stdin
```

The script prints the **answer** to stdout, followed by a `--- Sources ---` list
(playbook paths).

### 🔎 Live process visibility / 实时过程可见

The **retrieval process always streams to stderr** as it happens — each playbook the
FDE Agent reads or searches, e.g.:

```
ask_fde: 已提交问题,FDE Agent 检索过程 ↓
  · Glob **/*.md
  · Grep ai ppt mcp
  · Read L1-core/TRAINING/claude-skills-guide.md
```

This is visible to the user (terminal) and included in the tool result, so you can
optionally surface it ("FDE Agent 正在查阅 …"). Add `--stream` to also get the answer
itself token-by-token on stdout (text mode only).

### 📋 Output Relay Rules (MANDATORY)

After running the script, **relay the full answer** to the user — do not summarize it
away or only say "已查询". Then cite the sources (e.g. "参考了内部 playbook
`L1-core/xxx.md`"), and **act**: if the user wanted you to implement something, use the
FDE Agent's guidance to write the code. The FDE Agent gives the *how*; you do the *doing*.

## CRITICAL — one question is one turn / 单轮无记忆

**The FDE Agent has no memory between questions.** Each call is a standalone query. So:

- Send a **complete, self-contained** question. Don't assume it remembers the previous
  one — fold the context back in yourself ("用户的项目是 X，技术栈是 Y，他们想要 Z").
- Ask **one focused question** per call; for multi-part requests, run several calls.
- Keep the question under 8000 characters (the script enforces this).

## CLI Reference / 命令参考

```
python scripts/ask_fde.py [QUESTION] [OPTIONS]
```

| Parameter | Required | Description |
| --- | --- | --- |
| `QUESTION` (positional or stdin) | Yes | The question to ask. |
| `--chat CHAT_ID` | No | Reuse an existing chat id (bookkeeping only — no conversational memory). |
| `--max-turns N` | No | Agent turns cap (default 30, or `FDE_MAX_TURNS`). |
| `--json` | No | Emit JSON `{answer, citations, chat_id, duration_sec, tool_count, error}`. |
| `--stream` | No | Stream the answer tokens live to stdout (text mode only; ignored with `--json`). |
| `--verbose` | No | Progress notes to stderr. |

Exit codes: `0` success · `1` agent reported an error (answer may be partial/empty) ·
`2` config / network / auth problem (see stderr).

## Error Handling / 错误处理

| Symptom | Cause / Fix |
| --- | --- |
| `missing config` | Set `FDE_BASE_URL` / `FDE_EMAIL` / `FDE_PASSWORD` (env or `~/.fde-agent.env`). |
| `cannot reach FDE Agent` | Wrong `FDE_BASE_URL`, or host unreachable — check network/VPN; confirm URL with your FDE contact. |
| `login failed (HTTP 401)` | Wrong `FDE_EMAIL` / `FDE_PASSWORD`. |
| `HTTP 403` / tenant mismatch | Account not provisioned for this tenant — contact your FDE/SA. |
| Empty / "I don't know" answer | Rephrase with concrete keywords (exact API/feature/error name). The agent only knows what's in its playbooks. |
| Slow response | The agent may run many retrieval turns — lower with `--max-turns`. |

## Resource Links

- FDE Agent backend: `http://36.103.234.20:8008` (internal; ⚠️ plain HTTP — use HTTPS/VPN for production)
- Source: https://dev.aminer.cn/zhangjun/z-fde/-/tree/main/skills/ask-fde-agent
