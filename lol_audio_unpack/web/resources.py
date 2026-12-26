"""同源启动与离线接入使用同一版本的工作台词表。"""

import argparse
import json
import sys
from functools import cache
from hashlib import sha256
from pathlib import Path

from .protocol import API_MAJOR, API_MINOR, RESOURCE_FORMAT


def _encode(value: dict) -> bytes:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()


@cache
def bundle() -> dict:
    """进程内复用检索和错误说明实际加载的数据。重启时统一更新规则及修订。"""
    from ..lookup.labels import LABELS
    from ..lookup.search import SKILL_TERMS
    from ..messages import catalog
    from .library_search import HERO_WORDS, TERMS

    data = {
        "format": RESOURCE_FORMAT,
        "hero_keywords": HERO_WORDS,
        "search_terms": TERMS,
        "skill_terms": SKILL_TERMS,
        "labels": LABELS,
        "messages": catalog(),
    }
    return {**data, "revision": sha256(_encode(data)).hexdigest()}


@cache
def _server_version() -> str:
    if getattr(sys, "frozen", False):
        from BUILD_CONSTANTS import LAU_SERVER_VERSION

        return LAU_SERVER_VERSION
    import tomllib

    # 保留预览版标签的拼写，不能用安装元数据中规范化的 rc 号代替它。
    project = Path(__file__).resolve().parents[2] / "pyproject.toml"
    return tomllib.loads(project.read_text("utf-8"))["project"]["version"]


def describe() -> dict:
    """只说明实现支持的能力，不扫描客户端、不申请权限或访问用户配置。"""
    from . import picker

    features = [
        "profile",
        "setup",
        "library",
        "favorites",
        "batch",
        "tasks",
        "cancel",
        "history",
        "reports",
        "migration",
        "diagnostics",
        "portraits",
        "cover",
        "skinArt",
        "gameNames",
        "parameters",
        "autoSave",
        "sharing",
        "family",
        "classicChampions",
        "multiSkin",
        "lobby",
        "items",
        "ownership",
        "locate",
        "relations",
        "exportPreview",
        "saveSingle",
        "retry",
    ]
    if picker.available():
        features.extend(("picker", "folder"))
    return {
        "api": {"major": API_MAJOR, "minor": API_MINOR},
        "backend": {"name": "LAU", "version": _server_version()},
        "resources": {"revision": bundle()["revision"], "format": RESOURCE_FORMAT},
        "capabilities": {
            "sources": ["game", "library"],
            "riotCdn": {"versions": True, "manifests": [], "pairs": []},
            "targets": ["champion", "map", "item"],
            "selection": "session",
            "preview": {
                "seek": True,
                "waveform": True,
                "region": True,
                "rate": True,
                "device": True,
            },
            "delivery": {
                "targets": ["task"],
                "formats": ["wem", "wav", "both"],
                "samples": ["pcm16", "pcm24", "pcm32", "float", "auto"],
                "multiple": True,
            },
            "features": features,
        },
    }


def startup(route: str, data: dict) -> dict:
    """启动只接受资源修订，绝不把请求内容解释为文件名。"""
    from ..messages import error

    if route == "describe" and not data:
        return describe()
    if route == "resources" and data.keys() == {"revision"}:
        resources = bundle()
        if data["revision"] != resources["revision"]:
            raise error("resource_revision_changed")
        return resources
    raise error("invalid_workbench_request")


def main() -> None:
    from ..app.portable import check_destination

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output", type=Path, required=True, help="新建的资源 JSON 文件"
    )
    args = parser.parse_args()
    resources = bundle()
    check_destination(args.output)
    with args.output.open("xb") as target:
        target.write(_encode(resources))
    print(resources["revision"], args.output)


if __name__ == "__main__":
    main()
