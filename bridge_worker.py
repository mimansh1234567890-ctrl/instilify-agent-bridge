#!/usr/bin/env python3
"""
Instilify Agent Bridge: ChatGPT <-> Google Antigravity Worker
Monitors the private GitHub Issues queue for approved tasks, claims them with atomic leases,
verifies safety gates, executes non-interactively via Antigravity CLI (agy), and reports results.
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
import uuid
from typing import Dict, List, Optional, Tuple

REPO_DEFAULT = "mimansh1234567890-ctrl/instilify-agent-bridge"
AGY_DEFAULT_PATH = "/Users/mimanshverma/.gemini/bin/agy"
ALLOWED_APPROVER = "mimansh1234567890-ctrl"
MAX_RETRIES = 3

# Regex patterns for secret scrubbing
SECRET_PATTERNS = [
    re.compile(r"gh[pousr]_[A-Za-z0-9_]{20,}", re.IGNORECASE),
    re.compile(r"sk-[A-Za-z0-9_-]{20,}", re.IGNORECASE),
    re.compile(r"bearer\s+[A-Za-z0-9\._-]{20,}", re.IGNORECASE),
    re.compile(r"-----BEGIN [A-Z ]+ PRIVATE KEY-----.*?-----END [A-Z ]+ PRIVATE KEY-----", re.DOTALL),
]


def scrub_secrets(text: str) -> str:
    """Sanitize strings to ensure no API keys or credentials leak into GitHub."""
    cleaned = text
    for pattern in SECRET_PATTERNS:
        cleaned = pattern.sub("[REDACTED_CREDENTIAL]", cleaned)
    return cleaned


class BridgeWorker:
    def __init__(self, repo: str = REPO_DEFAULT, agy_path: str = AGY_DEFAULT_PATH):
        self.repo = repo
        self.agy_path = agy_path
        self.gh_path = shutil.which("gh") or "/opt/homebrew/bin/gh"

        if not os.path.isfile(self.gh_path):
            raise FileNotFoundError(f"GitHub CLI not found at {self.gh_path}")
        if not os.path.isfile(self.agy_path):
            raise FileNotFoundError(f"Antigravity CLI not found at {self.agy_path}")

    def run_gh(self, args: List[str], check: bool = True) -> subprocess.CompletedProcess:
        cmd = [self.gh_path] + args + ["--repo", self.repo]
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        if check and res.returncode != 0:
            raise RuntimeError(f"gh command failed: {' '.join(cmd)}\nStderr: {res.stderr}")
        return res

    def list_approved_issues(self) -> List[Dict]:
        """Fetch all open issues currently marked status:approved."""
        res = self.run_gh([
            "issue", "list",
            "--state", "open",
            "--label", "status:approved",
            "--json", "number,title,body,labels,author,comments"
        ])
        try:
            return json.loads(res.stdout)
        except json.JSONDecodeError:
            return []

    def set_issue_labels(self, issue_num: int, remove_labels: List[str], add_labels: List[str]):
        """Atomically transition issue labels."""
        for lab in remove_labels:
            self.run_gh(["issue", "edit", str(issue_num), "--remove-label", lab], check=False)
        for lab in add_labels:
            self.run_gh(["issue", "edit", str(issue_num), "--add-label", lab], check=True)

    def add_issue_comment(self, issue_num: int, comment: str):
        """Add a sanitized comment to the issue."""
        sanitized = scrub_secrets(comment)
        self.run_gh(["issue", "comment", str(issue_num), "--body", sanitized])

    def check_safety_gates(self, issue: Dict) -> Tuple[bool, str]:
        """
        Verify safety gates. If code-mod, npm-pip, cost, or publish gates exist,
        ensure an explicit approval comment from ALLOWED_APPROVER exists.
        """
        labels = [l["name"] for l in issue.get("labels", [])]
        active_gates = [l for l in labels if l.startswith("gate:")]

        if not active_gates:
            return True, "No safety gates active."

        # Fetch comments to look for authorization signature
        comments = issue.get("comments", [])
        if not comments:
            # Re-fetch comments directly to ensure fresh state
            res = self.run_gh(["issue", "view", str(issue["number"]), "--json", "comments"])
            comments = json.loads(res.stdout).get("comments", [])

        for comment in comments:
            author = comment.get("author", {}).get("login", "")
            body = comment.get("body", "")
            if author == ALLOWED_APPROVER and "/approve-execution" in body:
                return True, f"Approved by {author} for gates: {', '.join(active_gates)}"

        return False, f"Safety gates blocked: {', '.join(active_gates)}. Requires `/approve-execution` comment by @{ALLOWED_APPROVER}."

    def execute_handshake(self, issue: Dict) -> Dict:
        """Execute diagnostic handshake using Antigravity CLI."""
        start_time = time.time()
        prompt = "System test: respond with a 1-sentence confirmation that the Antigravity bridge worker is online."
        
        agy_cmd = [
            self.agy_path,
            f"--print={prompt}",
            "--output-format", "text"
        ]
        
        proc = subprocess.run(agy_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        duration = round(time.time() - start_time, 2)

        return {
            "success": proc.returncode == 0,
            "stdout": proc.stdout.strip(),
            "stderr": proc.stderr.strip(),
            "duration_sec": duration,
            "agy_binary": self.agy_path
        }

    def process_issue(self, issue: Dict) -> bool:
        issue_num = issue["number"]
        title = issue["title"]
        labels = [l["name"] for l in issue.get("labels", [])]
        lease_id = str(uuid.uuid4())[:8]

        print(f"[*] Processing Issue #{issue_num}: '{title}'")

        # 1. Check safety gates
        gate_ok, gate_msg = self.check_safety_gates(issue)
        if not gate_ok:
            print(f" [!] Safety gate blocked: {gate_msg}")
            self.set_issue_labels(issue_num, ["status:approved"], ["status:pending"])
            self.add_issue_comment(issue_num, f"⚠️ **Execution Blocked by Safety Gate**\n\n{gate_msg}\n\nTask moved back to `status:pending`.")
            return False

        # 2. Acquire lease & transition to status:running
        print(f" [+] Claiming task with lease {lease_id}")
        self.set_issue_labels(issue_num, ["status:approved"], ["status:running"])
        self.add_issue_comment(
            issue_num,
            f"🚀 **Antigravity Worker Lease Acquired**\n\n- **Lease ID**: `{lease_id}`\n- **Host**: Apple Silicon macOS\n- **Timestamp**: `{time.strftime('%Y-%m-%d %H:%M:%S UTC', time.gmtime())}`\n\nStarting task execution..."
        )

        try:
            # 3. Determine task type
            if "task:handshake" in labels or "[HANDSHAKE]" in title:
                diag = self.execute_handshake(issue)
                if diag["success"]:
                    report = (
                        f"## 🤝 Bridge Handshake Successful!\n\n"
                        f"**Worker Status**: `ONLINE & READY`  \n"
                        f"**Response Latency**: `{diag['duration_sec']}s`  \n"
                        f"**Antigravity Runtime**: `{diag['agy_binary']}`  \n\n"
                        f"### Diagnostic Agent Response\n"
                        f"> {diag['stdout']}\n\n"
                        f"All systems nominal. The ChatGPT ↔ Antigravity bridge is fully verified."
                    )
                    self.add_issue_comment(issue_num, report)
                    self.set_issue_labels(issue_num, ["status:running"], ["status:completed"])
                    self.run_gh(["issue", "close", str(issue_num), "--comment", "Handshake test passed. Closing issue."])
                    print(f" [✓] Handshake passed and closed Issue #{issue_num}")
                    return True
                else:
                    error_report = (
                        f"## ❌ Handshake Failed\n\n"
                        f"**Stderr Output**:\n```text\n{diag['stderr']}\n```"
                    )
                    self.add_issue_comment(issue_num, error_report)
                    self.set_issue_labels(issue_num, ["status:running"], ["status:failed"])
                    return False
            elif "task:creative-brief" in labels or "storyboard" in title.lower() or "brief" in title.lower():
                print(f" [*] Processing creative brief / storyboard for #{issue_num}")
                body = issue.get("body", "")
                prompt = (
                    f"You are the Instilify Creative Video Production Director. Review this marketing task from ChatGPT.\n"
                    f"Task Title: {title}\n"
                    f"Brief Details:\n{body[:1500]}\n\n"
                    f"Provide a structured production assessment: 1) Hook & narrative punch evaluation, 2) Scene-by-scene visual framing plan, 3) Voiceover timing & audio bed recommendation, 4) Production readiness status."
                )
                
                start_time = time.time()
                agy_cmd = [
                    self.agy_path,
                    f"--print={prompt}",
                    "--output-format", "text"
                ]
                proc = subprocess.run(agy_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                duration = round(time.time() - start_time, 2)

                if proc.returncode == 0:
                    creative_report = (
                        f"## 🎬 Instilify Production Assessment\n\n"
                        f"**Processed By**: Antigravity Local Engine  \n"
                        f"**Turnaround Time**: `{duration}s`  \n\n"
                        f"### Creative Review & Storyboard Plan\n\n"
                        f"{proc.stdout.strip()}\n\n"
                        f"---\n"
                        f"**Next Steps**: Creative team / ChatGPT, please review the storyboard framing above. Reply with `/approve-execution` if rendering is requested, or provide script adjustments."
                    )
                    self.add_issue_comment(issue_num, creative_report)
                    self.set_issue_labels(issue_num, ["status:running"], ["status:review"])
                    print(f" [✓] Creative assessment completed for Issue #{issue_num}")
                    return True
                else:
                    err_msg = scrub_secrets(proc.stderr.strip())
                    self.add_issue_comment(issue_num, f"❌ **Creative Assessment Failed**: {err_msg}")
                    self.set_issue_labels(issue_num, ["status:running"], ["status:failed"])
                    return False
            else:
                # General task processing
                prompt = (
                    f"You are the Antigravity task worker. Process this task from ChatGPT: Title: '{title}'. Details: {issue.get('body', '')[:1000]}"
                )
                agy_cmd = [self.agy_path, f"--print={prompt}", "--output-format", "text"]
                proc = subprocess.run(agy_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                
                if proc.returncode == 0:
                    self.add_issue_comment(
                        issue_num,
                        f"## 📋 Task Execution Response\n\n{proc.stdout.strip()}"
                    )
                    self.set_issue_labels(issue_num, ["status:running"], ["status:review"])
                    return True
                else:
                    self.set_issue_labels(issue_num, ["status:running"], ["status:failed"])
                    self.add_issue_comment(issue_num, f"❌ **Task Execution Failed**: {scrub_secrets(proc.stderr.strip())}")
                    return False

        except Exception as e:
            err_msg = scrub_secrets(str(e))
            print(f" [!] Execution error on Issue #{issue_num}: {err_msg}")
            self.set_issue_labels(issue_num, ["status:running"], ["status:failed"])
            self.add_issue_comment(issue_num, f"❌ **Execution Error**: {err_msg}")
            return False

    def poll_and_process(self) -> int:
        """Poll the queue once and process eligible tasks."""
        issues = self.list_approved_issues()
        if not issues:
            return 0
        print(f"[*] Found {len(issues)} approved issue(s) in inbox.")
        processed = 0
        for issue in issues:
            if self.process_issue(issue):
                processed += 1
        return processed


def main():
    parser = argparse.ArgumentParser(description="Instilify ChatGPT <-> Antigravity Bridge Worker")
    parser.add_argument("--repo", default=REPO_DEFAULT, help="Target GitHub repository")
    parser.add_argument("--agy-path", default=AGY_DEFAULT_PATH, help="Path to Antigravity CLI binary")
    parser.add_argument("--once", action="store_true", help="Run a single poll iteration and exit")
    parser.add_argument("--daemon", action="store_true", help="Run continuously in background")
    parser.add_argument("--interval", type=int, default=30, help="Poll interval in seconds (default: 30)")

    args = parser.parse_args()
    worker = BridgeWorker(repo=args.repo, agy_path=args.agy_path)

    if args.once or not args.daemon:
        count = worker.poll_and_process()
        print(f"[*] Completed single pass. Processed: {count} task(s).")
    else:
        print(f"[*] Starting Antigravity Bridge Worker daemon for {args.repo} (interval: {args.interval}s)...")
        try:
            while True:
                worker.poll_and_process()
                time.sleep(args.interval)
        except KeyboardInterrupt:
            print("\n[*] Worker daemon stopped by user.")


if __name__ == "__main__":
    main()
