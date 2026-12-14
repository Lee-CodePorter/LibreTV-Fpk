#!/usr/bin/env python3
"""仓库引导与运维工具（首次部署后跑一次即可）。

用法：
    export GITHUB_TOKEN=ghp_xxx
    python3 scripts/bootstrap-repo.py --repo <owner>/<repo> --init          # 设置 Actions 写权限
    python3 scripts/bootstrap-repo.py --repo <owner>/<repo> --dispatch      # 手动触发一次构建
    python3 scripts/bootstrap-repo.py --repo <owner>/<repo> --status        # 查看最近一次运行
    python3 scripts/bootstrap-repo.py --repo <owner>/<repo> --status --wait # 等待运行结束

为什么需要 --init：
新建仓库的 "Workflow permissions" 默认是 read-only，虽然本仓库的工作流已显式声明
`permissions: contents: write`，但把默认值也改成 write 更保险（避免个别策略下被降级）。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request

API = "https://api.github.com"
UA = "libretv-fpk-bootstrap"


def token() -> str:
    tok = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
    if not tok:
        print("[bootstrap] 需要环境变量 GITHUB_TOKEN", file=sys.stderr)
        raise SystemExit(1)
    return tok


def call(method: str, path: str, body: dict | None = None, tok: str | None = None) -> tuple[int, dict | list | None]:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(f"{API}{path}", data=data, method=method)
    req.add_header("Authorization", f"Bearer {tok or token()}")
    req.add_header("Accept", "application/vnd.github+json")
    req.add_header("X-GitHub-Api-Version", "2022-11-28")
    req.add_header("User-Agent", UA)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read()
            return resp.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "ignore")
        return exc.code, {"error": detail}
    except urllib.error.URLError as exc:
        return 0, {"error": str(exc.reason)}


def cmd_init(repo: str) -> int:
    code, data = call("PUT", f"/repos/{repo}/actions/permissions/workflow",
                      {"default_workflow_permissions": "write", "can_approve_pull_request_reviews": False})
    print(f"[bootstrap] 设置 Workflow 权限 → HTTP {code} {'' if code < 300 else data}")
    code, data = call("GET", f"/repos/{repo}/actions/permissions")
    if code < 300 and isinstance(data, dict):
        print(f"[bootstrap] Actions 已启用={data.get('enabled')}，允许={data.get('allowed_actions')}")
    code, data = call("GET", f"/repos/{repo}/actions/workflows")
    if code < 300 and isinstance(data, dict):
        for wf in data.get("workflows", []):
            print(f"[bootstrap] 工作流：{wf.get('name')} [{wf.get('state')}] {wf.get('path')}")
    return 0 if code < 300 else 1


def cmd_dispatch(repo: str, ref: str) -> int:
    code, data = call("POST", f"/repos/{repo}/actions/workflows/build-fpk.yml/dispatches", {"ref": ref})
    print(f"[bootstrap] 触发构建（ref={ref}）→ HTTP {code}" + ("" if code < 300 else f" {data}"))
    return 0 if code < 300 else 1


def cmd_status(repo: str, wait: bool) -> int:
    runs: list[dict] = []
    for _ in range(150 if wait else 1):
        code, data = call("GET", f"/repos/{repo}/actions/runs?per_page=1")
        if code >= 300 or not isinstance(data, dict) or not data.get("workflow_runs"):
            print(f"[bootstrap] 查询运行失败：HTTP {code}")
            return 1
        runs = data["workflow_runs"]
        run = runs[0]
        status, conclusion = run.get("status"), run.get("conclusion")
        print(f"[bootstrap] run #{run.get('run_number')} id={run.get('id')} status={status} conclusion={conclusion}")
        if status == "completed" or not wait:
            code, jobs = call("GET", f"/repos/{repo}/actions/runs/{run.get('id')}/jobs")
            if code < 300 and isinstance(jobs, dict):
                for job in jobs.get("jobs", []):
                    print(f"  job {job.get('name')}: {job.get('conclusion')}（{job.get('html_url')}）")
                    for step in job.get("steps", []):
                        print(f"    - {step.get('number')}. {step.get('name')}: {step.get('conclusion')}")
            print(f"  运行日志：{run.get('html_url')}")
            return 0 if conclusion in (None, "success") else 1
        time.sleep(20)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True, help="owner/repo")
    ap.add_argument("--ref", default="main")
    ap.add_argument("--init", action="store_true", help="设置 Actions 写权限并列出工作流")
    ap.add_argument("--dispatch", action="store_true", help="触发 build-fpk 工作流")
    ap.add_argument("--status", action="store_true", help="查看最近一次运行")
    ap.add_argument("--wait", action="store_true", help="配合 --status 等待运行结束")
    args = ap.parse_args()

    rc = 0
    if args.init:
        rc |= cmd_init(args.repo)
    if args.dispatch:
        rc |= cmd_dispatch(args.repo, args.ref)
    if args.status:
        rc |= cmd_status(args.repo, args.wait)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
