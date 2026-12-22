"""工作台发行清单与静态包。只使用核对过的字节，不向服务目录直接解压。"""

import json
import re
import runpy
import stat
import zlib
from dataclasses import dataclass, field
from hashlib import sha256
from html.parser import HTMLParser
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "lol_audio_unpack" / "web"
REPOSITORY = "Virace/lol-audio-unpack-workbench"
MAX_ARCHIVE = 32 * 1024 * 1024
MAX_MANIFEST = 2 * 1024 * 1024
_NUMBER = r"(0|[1-9][0-9]*)"
_VERSION = re.compile(
    rf"{_NUMBER}\.{_NUMBER}\.{_NUMBER}(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
)


class Incompatible(ValueError):
    """可以跳过较新的不兼容版本，但不能绕开损坏的发行包。"""


def require(condition, message: str) -> None:
    if not condition:
        raise ValueError(message)


def version_order(version: str) -> tuple:
    """支持三段版本和预发布标识。数字按整数比，同版正式版排在预发布之后。"""
    match = (
        _VERSION.fullmatch(version)
        if isinstance(version, str) and len(version) <= 100
        else None
    )
    if not match:
        raise ValueError(f"不支持的工作台版本 {version!r}")
    major, minor, patch, pre = match.groups()
    parts = []
    for part in pre.split(".") if pre else ():
        if part.isdigit():
            require(
                len(part) == 1 or not part.startswith("0"), "预发布序号不能有前导零"
            )
            parts.append((0, int(part)))
        else:
            parts.append((1, part))
    return int(major), int(minor), int(patch), not pre, parts


def asset_name(version: str, suffix: str) -> str:
    return f"lol-audio-unpack-workbench-{version}-{suffix}"


def read_bytes(path: Path, limit: int) -> bytes:
    require(path.is_file() and not path.is_symlink(), f"找不到普通文件 {path}")
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    require(0 < len(data) <= limit, f"文件为空或过大 {path}")
    return data


def parse_manifest(data: bytes) -> dict:
    def unique(pairs):
        obj = dict(pairs)
        require(len(obj) == len(pairs), "清单包含重复的键")
        return obj

    result = json.loads(data, object_pairs_hook=unique)
    require(isinstance(result, dict), "清单必须是 JSON 对象")
    return result


def _natural(value) -> bool:
    return type(value) is int and value >= 0


def _check_hash(info: dict) -> None:
    size = info.get("size")
    digest = info.get("sha256")
    require(_natural(size) and size > 0, "缺少文件大小或文件为空")
    require(
        isinstance(digest, str) and re.fullmatch("[a-f0-9]{64}", digest),
        "无效的 SHA-256",
    )


def _static_path(path: str, tree: dict) -> None:
    parts = path.split("/")
    for part in parts:
        # 相同清单会在三个平台使用。即使在 Linux 也拒绝盘符、设备名和尾点别名。
        require(
            re.fullmatch(r"[A-Za-z0-9@_+-][A-Za-z0-9@+_.-]*", part)
            and not part.endswith(".")
            and not re.fullmatch(
                r"CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9]", part.split(".")[0].upper()
            ),
            f"不支持的文件路径 {path!r}",
        )
    for part in parts[:-1]:
        folder = tree.setdefault(part.lower(), (part, {}))
        require(folder and folder[0] == part, f"工作台目录名称冲突 {path}")
        tree = folder[1]
    key = parts[-1].lower()
    require(key not in tree, f"工作台文件名冲突 {path}")
    tree[key] = None
    if len(parts) > 1 and parts[0] == "licenses":
        return
    require(
        len(parts) == 2
        and parts[0] == "dist"
        and (path == "dist/index.html" or parts[1].endswith((".js", ".css", ".svg"))),
        f"工作台不能提供此文件 {path!r}",
    )


def file_table(files: list) -> dict[str, dict]:
    """清单先检查同名、大小写及文件与父目录冲突，实际解包只按表中路径写入。"""
    require(isinstance(files, list) and 0 < len(files) <= 2048, "无效的工作台文件数量")
    table = {}
    tree = {}
    for info in files:
        require(
            isinstance(info, dict) and isinstance(info.get("path"), str),
            "无效的文件声明",
        )
        _check_hash(info)
        path = info["path"]
        _static_path(path, tree)
        table[path] = info
    require(sum(x["size"] for x in files) <= 64 * 1024 * 1024, "工作台解压体积过大")
    return table


def check_compatibility(manifest: dict) -> None:
    """发行清单和本地联调均以当前服务声明为准。"""
    api = manifest.get("api")
    fmt = manifest.get("resource_format")
    require(
        isinstance(api, dict)
        and _natural(api.get("major"))
        and _natural(api.get("min_minor"))
        and _natural(fmt),
        "缺少协议或资源格式",
    )
    protocol = runpy.run_path(str(WEB / "protocol.py"))
    if (
        api["major"] != protocol["API_MAJOR"]
        or api["min_minor"] > protocol["API_MINOR"]
    ):
        raise Incompatible(
            f"需要 API {api['major']}.{api['min_minor']} 或同主版更新协议"
        )
    if fmt != protocol["RESOURCE_FORMAT"]:
        raise Incompatible(f"不支持的资源格式 {fmt}")


def validate_manifest(manifest: dict, *, published: bool = False) -> dict[str, dict]:
    """正式来源还必须能追溯到前端提交。"""
    require(isinstance(manifest, dict), "工作台清单格式错误")
    require(manifest.get("repository") == REPOSITORY, "工作台仓库不符")
    web = manifest.get("web")
    version_order(web)
    require(_natural(manifest.get("schema")), "缺少清单格式版本")
    if manifest["schema"] != 1:
        raise Incompatible(f"不支持的清单格式 {manifest.get('schema')}")
    commit = manifest.get("commit")
    if published or commit is not None or "commit" not in manifest:
        require(
            isinstance(commit, str) and re.fullmatch("[a-f0-9]{40}", commit),
            "缺少工作台源提交",
        )
    check_compatibility(manifest)
    for kind in ("static", "contract"):
        asset = manifest.get(kind)
        require(
            isinstance(asset, dict)
            and asset.get("name") == asset_name(web, kind + ".zip"),
            f"工作台 {kind} 附件名不符",
        )
        _check_hash(asset)
    require(manifest["static"]["size"] <= MAX_ARCHIVE, "工作台压缩包过大")
    table = file_table(manifest["static"].get("files"))
    for key, expected in (
        ("entry", "dist/index.html"),
        ("module", "dist/workbench.js"),
        ("license", "licenses/LICENSE"),
    ):
        require(
            manifest.get(key) == expected and expected in table,
            f"工作台清单缺少 {expected}",
        )
    require("licenses/THIRD-PARTY.txt" in table, "工作台清单缺少依赖许可说明")
    return table


def verify_file(info: dict, data: bytes) -> None:
    name = info.get("path", info.get("name"))
    require(len(data) == info["size"], f"文件大小不符 {name}")
    require(sha256(data).hexdigest() == info["sha256"], f"文件 SHA-256 不符 {name}")


class _Page(HTMLParser):
    def __init__(self, table: dict):
        super().__init__()
        self.table = table
        self.root = None
        self.markup = ""
        self.script = self.style = False

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        if tag == "html":
            require(self.root is None and len(attrs) == len(fields), "首页根标签重复")
            self.root = fields
            self.markup = self.get_starttag_text()
        if tag in {"link", "script"}:
            value = fields.get("href" if tag == "link" else "src") or ""
            path = "dist/" + value.removeprefix("./")
            require(path in self.table, f"首页引用的资源缺失 {value!r}")
            self.script |= (
                tag == "script"
                and fields.get("type") == "module"
                and path.endswith(".js")
            )
            self.style |= (
                tag == "link"
                and fields.get("rel") == "stylesheet"
                and path.endswith(".css")
            )


def check_page(table: dict, files: dict, web: str) -> None:
    page = _Page(table)
    html = files["dist/index.html"].decode()
    page.feed(html)
    page.close()
    require(page.root and page.script and page.style, "首页缺少脚本或样式入口")
    require(page.root.get("data-web") == web, "首页与清单的 Web 版本不符")
    for key, value in (("data-startup", "hextech"), ("data-language", "auto")):
        marker = f'{key}="{value}"'
        require(
            page.root.get(key) == value
            and html.count(marker) == 1
            and marker in page.markup,
            "首页缺少主题或语言注入标记",
        )


def unpack(archive: bytes, manifest: dict) -> dict[str, bytes]:
    """逐个验证普通文件、实际内容和首页引用。ZIP 中的路径不直接交给文件系统。"""
    table = validate_manifest(manifest)
    verify_file(manifest["static"], archive)
    files = {}
    try:
        with ZipFile(BytesIO(archive)) as source:
            for info in source.infolist():
                name = info.orig_filename
                require(
                    name in table and name not in files,
                    f"工作台包中出现未声明或重复的文件 {name!r}",
                )
                require(
                    info.filename == name
                    and not info.is_dir()
                    and stat.S_IFMT(info.external_attr >> 16) in {0, stat.S_IFREG}
                    and not info.external_attr & 0x410
                    and not info.flag_bits & 1
                    and info.compress_type in {ZIP_STORED, ZIP_DEFLATED},
                    f"不支持的工作台包条目 {name!r}",
                )
                require(
                    info.file_size == table[name]["size"], f"ZIP 文件大小不符 {name}"
                )
                data = source.read(info)
                verify_file(table[name], data)
                files[name] = data
    except (BadZipFile, NotImplementedError, zlib.error, EOFError) as exc:
        raise ValueError(f"工作台 ZIP 损坏或不支持 {exc}") from exc
    require(files.keys() == table.keys(), "工作台包缺少清单列出的文件")
    check_page(table, files, manifest["web"])
    return files


@dataclass
class Bundle:
    """原始静态包和解包结果共用一次验证。隔离至内存，避免检查后再打开被替换的 ZIP。"""

    record: dict
    archive: bytes = field(repr=False)
    files: dict[str, bytes] = field(repr=False)

    @property
    def web(self) -> str:
        return self.record["web"]

    @property
    def sha256(self) -> str:
        return self.record["sha256"]

    def extract(self, dist: Path, licenses: Path) -> None:
        """写入两个全新的暂存目录。许可不得放入页面资源目录。"""
        dist.mkdir(parents=True)
        licenses.mkdir(parents=True)
        for name, contents in self.files.items():
            kind, relative = name.split("/", 1)
            target = (dist if kind == "dist" else licenses) / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as output:
                output.write(contents)
