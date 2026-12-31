"""只调度本次发布的 macOS ARM64 构建。等待重试由 GitHub 环境计时。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from datetime import datetime

RETRY_SECONDS = 2 * 60 * 60


def api(path: str, payload: dict | None = None) -> dict:
    """只调用当前仓库的 Actions 接口。"""
    command = [
        "gh",
        "api",
        "-H",
        "X-GitHub-Api-Version: 2026-03-10",
        f"repos/{os.environ['GITHUB_REPOSITORY']}/actions/{path}",
    ]
    if payload is not None:
        command.extend(["--method", "POST", "--input", "-"])
    try:
        result = subprocess.run(
            command,
            text=True,
            check=True,
            capture_output=True,
            timeout=30,
            input=json.dumps(payload) if payload is not None else None,
        )
    except subprocess.CalledProcessError as exc:
        if exc.stderr:
            print(exc.stderr.rstrip(), file=sys.stderr)
        raise
    return json.loads(result.stdout.strip() or "{}")


def timestamp(value: str) -> float:
    """将 API 时间转换为 Unix 时间。"""
    return datetime.fromisoformat(value).timestamp()


def check_artifacts(run_id: str, expected: set[str]) -> None:
    """要求本次构建只产生指定的有效归档。"""
    result = api(f"runs/{run_id}/artifacts")
    active = {
        item["name"]
        for item in result["artifacts"]
        if not item["expired"] and timestamp(item["expires_at"]) > time.time()
    }
    if active != expected or result["total_count"] != len(expected):
        raise RuntimeError(
            f"Run {run_id}: expected {sorted(expected)}, found {sorted(active)}"
        )


def unassigned(job: dict) -> bool:
    """检查机器和步骤，不把入队时间误判为已开工。"""
    # 未分到机器时 GitHub 也可能已填写 started_at。
    return (
        not job["runner_id"]
        and not job["runner_name"]
        and not any(step["status"] != "queued" for step in job["steps"])
    )


def queued(job: dict) -> bool:
    """仅未分配机器的排队任务可以取消。"""
    return job["status"] == "queued" and unassigned(job)


def arm_job(path: str) -> dict | None:
    """排除共用工作流中跳过的调度作业。"""
    jobs = api(f"{path}/jobs")["jobs"]
    active = [job for job in jobs if job["conclusion"] != "skipped"]
    if not active:
        return None
    if len(active) != 1 or active[0]["name"] != "macos-arm64":
        raise RuntimeError(f"Expected an ARM-only run at {path}")
    return active[0]


def dispatched_run(path: str) -> dict:
    """刚派发的运行可能暂时不可见。只重读同一编号，不重复派发。"""
    for delay in (1, 2, 4):
        try:
            return api(path)
        except subprocess.CalledProcessError as exc:
            if "(HTTP 404)" not in (exc.stderr or ""):
                raise
            time.sleep(delay)
    return api(path)


def wait_for_arm(run_id: str, queue_seconds: int) -> bool:
    """仅本次主动取消且确认全程未分配机器时返回 False。"""
    path = f"runs/{run_id}"
    waiting_since = time.monotonic()
    cancelled_job = None
    run = dispatched_run(path)
    while True:
        if (
            run["head_sha"] != os.environ["GITHUB_SHA"]
            or run["run_attempt"] != 1
            or run["event"] != "workflow_dispatch"
            or run["path"] != ".github/workflows/macos-arm.yml"
        ):
            raise RuntimeError(
                f"Unexpected workflow, revision or attempt for run {run_id}"
            )
        if run["status"] == "completed":
            if run["conclusion"] == "success" and cancelled_job is None:
                check_artifacts(run_id, {"macos-arm64"})
                return True
            if run["conclusion"] == "cancelled" and cancelled_job is not None:
                final = api(f"jobs/{cancelled_job}")
                if final["conclusion"] == "cancelled" and unassigned(final):
                    return False
            raise RuntimeError(
                f"ARM run {run_id} ended with {run['conclusion']}, inspect before retrying"
            )

        if cancelled_job is not None:
            if time.monotonic() - waiting_since > 120:
                raise RuntimeError(f"Cancellation not confirmed for ARM run {run_id}")
        elif (job := arm_job(path)) is None:
            if time.monotonic() - waiting_since > 120:
                raise RuntimeError(f"No ARM job found in run {run_id}")
        elif (
            queued(job)
            and time.time() >= timestamp(job["created_at"]) + queue_seconds
            # 到点后单独重查，避免取消刚拿到机器的编译。
            and queued(api(f"jobs/{job['id']}"))
        ):
            print(
                f"ARM runner still unavailable after {queue_seconds}s, cancelling run {run_id}",
                flush=True,
            )
            api(f"{path}/cancel", {})
            cancelled_job = job["id"]
            waiting_since = time.monotonic()
        time.sleep(10)
        run = api(path)


def main() -> None:
    """每次仅派发同一版本的一项独立构建，失败不切换平台。"""
    env = os.environ
    if time.time() < int(env.get("RETRY_AT", "0")):
        raise RuntimeError(
            "Set the macos-arm-retry environment wait timer to 120 minutes"
        )
    minutes = int(env["ARM_QUEUE_MINUTES"])
    if not 1 <= minutes <= 60:
        raise RuntimeError("Expected 1-60 minutes")
    result = api(
        "workflows/macos-arm.yml/dispatches",
        {
            "ref": env["GITHUB_REF_NAME"],
            "inputs": {
                "parent_run": env["GITHUB_RUN_ID"],
                "source_sha": env["RELEASE_SHA"],
                "version": env["RELEASE_VERSION"],
            },
        },
    )
    run_id = str(result["workflow_run_id"])
    print(f"ARM build: {result['html_url']}", flush=True)
    if wait_for_arm(run_id, minutes * 60):
        output = f"run_id={run_id}"
    elif env.get("LAST_ATTEMPT") == "true":
        raise RuntimeError("No ARM runner after the initial attempt and three retries")
    else:
        output = f"retry_at={int(time.time()) + RETRY_SECONDS}"
    with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as stream:
        print(output, file=stream)


if __name__ == "__main__":
    main()
