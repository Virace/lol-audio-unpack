"""隔离基准的源码、依赖和用户配置，记录解释器实际加载的后端。"""

import json
import os
import subprocess
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

from evidence import digest


@dataclass(frozen=True)
class Build:
    name: str
    python: Path
    source: Path
    package: Path | None = None

    @property
    def old(self):
        return self.name == "v3"

    def environment(self, folder):
        paths = [self.source]
        if self.package:
            paths.insert(0, self.package)
        return dict(
            os.environ,
            PYTHONPATH=os.pathsep.join(map(str, paths)),
            PYTHONHASHSEED="0",
            PYTHONUTF8="1",
            PYTHONDONTWRITEBYTECODE="1",
            LAU_CONFIG_DIR=str(folder / "config"),
        )

    def inspect(self, folder):
        # 在同一解释器和搜索路径检查实际导入，版本号无法区分两种 2.1 wheel。
        code = """
import json, sys, importlib.metadata as m
import lol_audio_unpack, league_tools
from league_tools import WAD
module=sys.modules.get("league_tools._native")
print(json.dumps(dict(python=sys.version,source=lol_audio_unpack.__file__,
    league=league_tools.__file__,native=module.__file__ if module else None,
    versions={n:m.version(n) for n in ("league-tools","pyvgmstream")})))
"""
        data = json.loads(
            subprocess.check_output(
                [self.python, "-B", "-c", code],
                env=self.environment(folder),
                cwd=folder,
            )
        )
        if Path(data["source"]).resolve().parents[1] != self.source:
            raise RuntimeError(f"应用来源不符 {data}")
        src = self.source / "lol_audio_unpack"
        data["source_sha256"] = digest(
            {
                p.relative_to(src).as_posix(): sha256(p.read_bytes()).hexdigest()
                for p in src.rglob("*.py")
            }
        )
        if data["native"]:
            data["native_sha256"] = sha256(
                Path(data["native"]).read_bytes()
            ).hexdigest()
        if self.package:
            package = self.package / "league_tools"
            if Path(data["league"]).resolve().parent != package:
                raise RuntimeError(f"依赖来源不符 {data}")
            if any(package.glob("_native.*")) and not data["native"]:
                raise RuntimeError(f"原生扩展未加载 {data}")
        return data
