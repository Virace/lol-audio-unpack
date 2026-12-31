"""终端结果只写一次。进度由主线程和下载线程共用独立的 stderr 输出。"""

import json
import os
import re
import shlex
import sys
from threading import Lock
from time import monotonic

from .cli_parser import cli_hints
from .cli_summary import problem_summary, summarize

CODES = {"ok": 0, "failed": 1, "partial": 3, "cancelled": 130}


def terminal():
    return bool(
        not os.environ.get("CI")
        and sys.stdin.isatty()
        and sys.stderr.isatty()
        and sys.stdout.isatty()
    )


class Progress:
    def __init__(self, explicit, text):
        self.explicit = explicit
        self.text = text
        self.start = monotonic()
        self.last = self.start
        self.width = 0
        self.lock = Lock()

    def __call__(self, event):
        with self.lock:
            if self.explicit:
                print(
                    json.dumps(event, ensure_ascii=False, default=str),
                    file=sys.stderr,
                    flush=True,
                )
                return
            now = monotonic()
            if now - self.start < 0.35 or now - self.last < 0.08:
                return
            self.last = now
            parts = [self.text("处理中", "Working"), event.get("target") or ""]
            if "network_bytes" in event:
                parts.append(f"{event['network_bytes']:,} B")
            elif event.get("total"):
                parts.append(
                    f"{event.get('completed', event.get('index', 0))}/{event['total']}"
                )
            line = " ".join(parts)
            print("\r" + line.ljust(self.width), end="", file=sys.stderr, flush=True)
            self.width = len(line)

    def finish(self):
        with self.lock:
            if self.width:
                print(
                    "\r" + " " * self.width + "\r", end="", file=sys.stderr, flush=True
                )
                self.width = 0


def _command(tokens):
    tokens = list(map(str, tokens))
    if os.name != "nt":
        return shlex.join(tokens)
    # Windows 指南和终端使用 PowerShell。含括号的游戏目录也必须能直接粘贴。
    return " ".join(
        token
        if re.fullmatch(r"[\w./:\\-]+", token)
        else "'" + token.replace("'", "''") + "'"
        for token in tokens
    )


def _error_lines(row, text):
    if row.get("error"):
        yield text("错误  ", "Error  ") + row["error"]
    if row.get("hint"):
        yield row["hint"]
    params = row.get("error_params", {})
    for option in params.get("available", ()):
        if str(option) not in row.get("error", ""):
            yield "  " + str(option)
    if params.get("legacy_command"):
        yield "  " + _command(params["legacy_command"])


def _roster(result, text):
    for key, value in result.get("config", {}).items():
        origin = result.get("origins", {}).get(key)
        if value is None:
            value = text("未设置", "unset")
        elif isinstance(value, bool):
            value = str(value).lower()
        yield f"{key} = {value}" + (f"  ({origin})" if origin else "")
    for pair in result.get("pairs", ()):
        game = pair["game"]
        name = (
            "pbe"
            if pair["channel"] == "pbe"
            else ".".join(game["version"].split(".")[:2])
        )
        yield f"{name}  GAME {game['version']}  LCU {pair['lcu']['version']}"
    yield from result.get("locales", ())
    for item in result.get("maps", ()):
        yield f"{item['number']}  {item['name']}"
    for hero in result.get("champions", ()):
        yield f"{hero.get('id', '')}  {hero['alias']}  {hero.get('name', '')}  {hero.get('title', '')}".rstrip()
    for skin in result.get("skins", ()):
        yield f"--skin {skin['skin']}  {skin.get('name', '')}  (ID {skin['id']})"


def _query(result, text):
    if hint := result.get("search", {}).get("hint"):
        yield hint
    for event in result.get("events", ()):
        owners = ", ".join(map(str, event.get("skins", ())))
        suffix = f"  [{owners}]" if owners else ""
        yield f"{event['name']}  {event.get('category', '')}{suffix}".rstrip()
    if not result.get("selected") and not result.get("error_code"):
        for item in result.get("candidates", ()):
            locations = item["locations"]
            if not locations:
                yield f"{item['id']}  " + text("无可用位置", "No available location")
            for loc in locations:
                yield f"{item['id']}  {loc.get('title', '')}  {loc['source']}".rstrip()
    if selected := result.get("selected"):
        yield f"{result['request']['select']}  {selected['source']}"
        if pcm := result.get("pcm"):
            yield (
                f"{pcm.get('format', 'PCM')}  {pcm['rate']} Hz  {pcm['channels']} "
                + text("声道", "channels")
            )
        for k in ("wav", "wem"):
            if k in result:
                label = "ogg" if k == "wem" and selected.get("lobby") else k
                yield f"{label}  {result[k]}"


def _changes(row, text):
    for key, names in row.get("target_changes", {}).items():
        if names:
            yield key + "  " + ", ".join(names)
    for item in row.get("changes", ()):
        if (
            item["content"] == "same"
            and item.get("relations_changed") is False
            and not item.get("skins_changed")
        ):
            continue
        parts = [str(item["id"]), item["content"], item["source"]]
        for field, label in (
            ("relations_changed", text("事件", "events")),
            ("skins_changed", text("皮肤", "skins")),
        ):
            if field in item and item[field] is not False:
                parts.append(
                    label
                    + (
                        text("有变化", " changed")
                        if item[field]
                        else text("未核实", " unverified")
                    )
                )
        if item.get("error"):
            parts.append(item["error"])
        yield "  ".join(parts)
    for event in row.get("event_changes", ()):
        yield f"{event['change']}  {event['category']}  {event['name']}"


def _update(result, text):
    if "version" not in result:
        return
    yield f"Lol Audio Unpack {result['version']}  {result.get('channel') or ''}".rstrip()
    if result.get("result") == "available":
        if result.get("downgrade"):
            yield text(
                "这是较低的稳定版本。退回前请备份配置和媒体库，并检查兼容性。",
                "This stable version is older. Check compatibility and back up your settings and library before downgrading.",
            )
        release, asset = result["release"], result["asset"]
        yield str(release["version"])
        yield asset["download_url"]
    elif result.get("result") == "no_match":
        yield text("此渠道暂无匹配版本。", "No matching release on this channel.")
    elif result.get("result") == "up_to_date":
        yield text("已是最新版本。", "Up to date.")


def _stats(result, text):
    totals = result.get("totals", {})
    if totals:
        states = ", ".join(
            f"{name} {n}" for name, n in totals.get("statuses", {}).items()
        )
        yield (
            text("目标", "Targets")
            + f"  {totals['planned']}  {states}  "
            + text("未开始", "Not started")
            + f" {totals['unstarted']}"
        )
    row = totals or result
    if "positions" in row:
        yield text("音频位置", "Media locations") + f"  {row['positions']}"
    if row.get("multiple_sources"):
        yield (
            text("同号多来源", "IDs with multiple sources")
            + f"  {row['multiple_sources']}"
        )
    if batch := row.get("batch"):
        yield (
            text("文件", "Files")
            + f"  {batch['completed']}/{batch['total']}  "
            + text("新写", "Written")
            + f" {batch['written']}  "
            + text("复用", "Reused")
            + f" {batch['reused']}  "
            + text("失败", "Failed")
            + f" {batch['unavailable']}"
        )
        if batch.get("merged"):
            yield text("已合并重复项", "Duplicates merged") + f"  {batch['merged']}"
        if batch.get("unstarted"):
            yield text("未开始文件", "Files not started") + f"  {batch['unstarted']}"
    if result.get("baseline_complete") is False:
        yield text(
            "仅保存了可用原件，未建立完整比较基线。",
            "Only available originals were saved. No complete baseline was published.",
        )
    for key, label in (
        ("content_counts", text("内容", "Content")),
        ("event_counts", text("事件", "Events")),
        ("relation_counts", text("关系变化", "Link changes")),
        ("relations", text("关联", "Relations")),
    ):
        if counts := row.get(key):
            yield label + "  " + ", ".join(f"{k} {v}" for k, v in counts.items())
    if (
        path := result.get("output")
        or result.get("export")
        or result.get("version_dir")
        or result["request"].get("export")
    ):
        yield text("输出", "Output") + f"  {path}"
    if "total_ms" in result:
        yield text("耗时", "Time") + f"  {result['total_ms']:.1f} ms"


def _next_step(result, text):
    request = result["request"]
    if not request.get("champion") or result.get("status") != "ok":
        return
    name = request["champion"]
    args = []
    if request.get("offline"):
        args += ["--library", request["client"]]
        if request.get("snapshot"):
            args += ["--snapshot", request["snapshot"]]
    elif result.get("source", {}).get("kind") == "game":
        args += ["--game", request["client"]]
    elif result.get("source", {}).get("kind") == "cdn":
        for key in ("cdn", "game_manifest", "lcu_manifest", "bundle_url"):
            if request.get(key):
                args += ["--" + key.replace("_", "-"), request[key]]
    else:
        return
    if request.get("locale"):
        args += ["--locale", request["locale"]]
    if request.get("category"):
        args += ["--category", request["category"]]
    elif request.get("lobby") and request.get("skin_ids"):
        args += ["--category", "Lobby"]
    for number in request.get("skin_ids", ()):
        args += ["--skin", number]
    if result.get("events"):
        tokens = [
            "lau",
            "list",
            "media",
            name,
            *args,
            "--event",
            result["events"][0]["name"],
        ]
    elif result.get("candidates") and not result.get("selected"):
        item = result["candidates"][0]
        if len(item["locations"]) != 1:
            return
        if request.get("event"):
            args += ["--event", request["event"]]
        tokens = ["lau", "--champion", name, *args, "--select", item["id"], "--pcm"]
    else:
        return
    yield text("下一步示例  ", "Next example  ") + _command(tokens)


def human_lines(result, text, interactive):
    if not interactive:
        yield from result.get("source", {}).get("limitations", ())
    yield from result.get("limitations", ())
    yield from _error_lines(result, text)
    if result["request"].get("command") == "update":
        yield from _update(result, text)
    else:
        yield from _roster(result, text)
        yield from _query(result, text)
        yield from _changes(result, text)
        for row in result.get("targets", ()):
            yield f"{row['target']}  {row['status']}  {row.get('positions', 0)}"
            yield from _changes(row, text)
        exceptions = result.get("exceptions") or problem_summary(result)
        for item in exceptions["examples"]:
            if item.get("error_code") == "media_source_required" and result.get(
                "candidates"
            ):
                continue
            if item.get("error") and item["error"] != result.get("error"):
                yield f"{item.get('target') or ''}  {item['error']}".strip()
                if legacy := item.get("error_params", {}).get("legacy_command"):
                    yield "  " + _command(legacy)
            elif item.get("name"):
                yield f"{item.get('target') or ''}  {item['error_code']}  {item['name']}".strip()
        if "media_source_required" in exceptions["reasons"] and not result.get(
            "choice"
        ):
            yield text(
                "单选同号音频时，用 --location 指定完整 source。",
                "For one of several locations with the same ID, pass the full source to --location.",
            )
        if exceptions["total"] > len(exceptions["examples"]):
            yield (
                text("异常", "Issues")
                + "  "
                + ", ".join(f"{k} {v}" for k, v in exceptions["reasons"].items())
            )
        if any(k in result for k in ("batch", "totals", "relations", "content_counts")):
            yield from _stats(result, text)
        if interactive:
            yield from _next_step(result, text)
    if result["status"] in ("cancelled", "partial"):
        yield {
            "cancelled": text("已取消。", "Cancelled."),
            "partial": text("部分完成。", "Partially completed."),
        }[result["status"]]


def emit(result, opts, text, interactive):
    if not result["request"].get("command", "").startswith("config "):
        cli_hints(result, text, unified=True)
    for row in result.get("targets", ()):
        cli_hints(row, text, unified=True)
    if "summary" in opts and "total_ms" in result:
        result = summarize(result)
    if "json" in opts:
        print(json.dumps(result, ensure_ascii=False, default=str))
    else:
        lines = list(human_lines(result, text, interactive))
        print(
            "\n".join(lines) or text("没有匹配结果。", "No matching results."),
            file=sys.stderr if result["status"] == "failed" else sys.stdout,
        )
    return CODES[result["status"]]
