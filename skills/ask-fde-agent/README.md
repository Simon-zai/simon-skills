# ask-fde-agent (skill)

A **Claude Code skill** that lets a developer's coding agent consult the
**FDE Agent** — the FDE/SA team's internal "company brain" knowledge base — and
get authoritative playbook knowledge straight into the coding session.

> Example: a developer tells their coding agent *"问下 fde agent，我想在我的项目上
> 实现 AI PPT MCP，我该怎么做？"*. The agent invokes this skill, asks the FDE Agent,
> and uses the answer (with sources) to implement the feature.

The FDE Agent answers from **curated playbooks**, scoped to the caller's
tenant/ACL. It does **not** share the user's codebase or general internet knowledge.

---

## What's inside

```
ask-fde-agent/
├── SKILL.md        # instructions the coding agent reads (the "skill" itself)
├── scripts/
│   └── ask_fde.py  # self-contained client (Python 3.8+ stdlib — no deps)
└── README.md       # this file
```

`scripts/ask_fde.py` has **zero dependencies** — only the Python standard library. It runs
anywhere Python 3.8+ is installed.

---

## Install (for an end user / customer) — one click, no config

The skill works out of the box: it ships with the endpoint and a shared `simon`
account built in. **No credentials to fill in.**

### 1. Copy the skill into Claude Code

```bash
mkdir -p ~/.claude/skills
cp -r ask-fde-agent ~/.claude/skills/
```

(Other coding agents: follow that tool's skill/plugin docs — the only moving parts are
`SKILL.md` + `scripts/ask_fde.py`, and the script is a plain CLI you can run directly.)

### 2. Verify it works

```bash
python3 ~/.claude/skills/ask-fde-agent/scripts/ask_fde.py "知识库里有哪些关于 Claude Code Skill 的内容？"
```

You should see an answer followed by a `--- Sources ---` list. Done — just ask your
coding agent in natural language ("问下 fde agent …") and it will use this skill
automatically.

> The built-in `simon` account reads `L1-core` + `L2-industry` playbooks (general +
> industry knowhow); customer-sensitive `L3-client` docs are not exposed. To point at a
> different endpoint or account, set `FDE_BASE_URL` / `FDE_EMAIL` / `FDE_PASSWORD` env
> vars (optional).

---

## How it works

```
coding agent ──┐
               │  runs ask_fde.py "<question>"
               ▼
        ┌─────────────────────────────┐
        │  ask_fde.py (this skill)    │
        │  1. login → JWT (cached)    │
        │  2. create chat             │
        │  3. POST /messages (SSE)    │
        │  4. print answer + sources  │
        └──────────────┬──────────────┘
                       │ HTTPS + Bearer JWT
                       ▼
              ┌────────────────────┐
              │  FDE Agent backend │  → Claude Agent SDK → fdewiki/ playbooks
              │  (FastAPI + PG)    │     (ACL-scoped to your tenant)
              └────────────────────┘
```

- The access token is cached at `~/.cache/fde-agent/token.json` (mode 0600) and
  auto-refreshed on expiry.
- **Each question is standalone** — the FDE Agent has no memory between calls. Send
  complete, self-contained questions.

---

## CLI reference

```bash
python3 scripts/ask_fde.py "<question>"            # ask; print answer + sources
echo "<question>" | python3 scripts/ask_fde.py     # ask via stdin (long questions)
python3 scripts/ask_fde.py --json "<question>"     # machine-readable JSON output
python3 scripts/ask_fde.py --stream "..."          # stream answer tokens live to stdout
python3 scripts/ask_fde.py --max-turns 10 "..."    # cap agent effort (default 30)
python3 scripts/ask_fde.py --chat <chat_id> "..."  # reuse a chat (bookkeeping only)
python3 scripts/ask_fde.py --verbose "..."         # progress to stderr
```

Exit codes: `0` success · `1` agent reported an error (answer may be partial) ·
`2` config / network / auth problem (see stderr).

---

## Troubleshooting

| Symptom | Fix |
|---|---|
| `missing config` | Set `FDE_BASE_URL` / `FDE_EMAIL` / `FDE_PASSWORD` in `~/.fde-agent.env` or env. |
| `cannot reach FDE Agent` / connection refused | Wrong `FDE_BASE_URL`, or the host isn't reachable — check VPN/network, and confirm the URL with your FDE contact. |
| `login failed (HTTP 401)` | Wrong email/password. |
| `HTTP 403` / tenant mismatch | Account not provisioned for this tenant — contact your FDE/SA. |
| Empty or "I don't know" answer | Rephrase with concrete keywords (exact API/feature/error name). The agent only knows what's in its playbooks. |
| Slow response | The agent may run many retrieval turns. Lower with `--max-turns`. |

---

## For the FDE Agent maintainer (packaging/distribution)

This directory **is** the distributable package — zip it and hand it to customers:

```bash
cd /data2/Simon/z-fde
zip -r ask-fde-agent.zip skills/ask-fde-agent/
```

Before distributing, confirm the backend is reachable from outside (deploy behind a
public/VPN URL with HTTPS). See the repo root `README.md` and `docs/` for deployment.
