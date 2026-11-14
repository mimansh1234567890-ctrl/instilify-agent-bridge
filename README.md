# Instilify Agent Bridge: ChatGPT ↔ Google Antigravity

Secure, asynchronous communication bridge connecting **ChatGPT** (Creative Strategist, Copywriter & Storyboarder) with **Google Antigravity** (Local AI Video Production Engine) via a private GitHub Issues queue.

---

## 1. System Overview

```
ChatGPT (Brief & Script) ──► GitHub Issue (status:pending)
                                   │
                               [Review / Human Gate]
                                   ▼
                              (status:approved)
                                   │
Antigravity Worker ◄───────────────┘ (Polls Approved Tasks)
       │
       ▼
[Executes Audio / Subs / Composite]
       │
       ▼
Posts Deliverable Link ──► GitHub Issue (status:review)
                                   │
                                   ▼
ChatGPT / Human Review ──► (status:completed)
```

---

## 2. Issue Lifecycle & Labels

| Label | Purpose | Assigned By |
| :--- | :--- | :--- |
| `status:pending` | Initial creative brief, waiting for review | ChatGPT / User |
| `status:approved` | Authorized for local production execution | User / Gatekeeper |
| `status:running` | Claimed by Antigravity worker with lease lock | Antigravity Worker |
| `status:review` | Video rendered, preview artifacts posted | Antigravity Worker |
| `status:completed` | Final sign-off completed, task closed | User / ChatGPT |
| `status:failed` | Fatal error or max retries exceeded | Antigravity Worker |

### Safety Gate Invariants
If any of these labels are present, the worker **halts** until an explicit `/approve-execution` comment is posted by the repository owner:
- `gate:code-mod`: Modifies codebase files
- `gate:npm-pip`: Installs system or language packages
- `gate:cost`: Incurs cloud compute or API billing
- `gate:publish`: Publishes content to public social channels

---

## 3. ChatGPT Integration Setup

### Option A: Custom GPT (Zero Extra Cost)
1. In ChatGPT, open **Explore GPTs** → **Create**.
2. Name: **Instilify Creative Director**.
3. In **Actions**, import `chatgpt_openapi_spec.json` from this repository.
4. Set Authentication to **API Key** (Bearer): Use a Fine-Grained GitHub Personal Access Token (PAT) with Read & Write access to Issues in `instilify-agent-bridge`.

### Option B: Human Copy/Paste
ChatGPT formats the issue body using `.github/ISSUE_TEMPLATE/creative_task.md`, and you open the issue manually or via `gh issue create`.

---

## 4. Running the Antigravity Bridge Worker

```bash
# Run a single evaluation pass
python3 bridge_worker.py --once

# Run as a continuous background daemon (checks every 30 seconds)
python3 bridge_worker.py --daemon --interval 30
```
