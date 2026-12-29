"""启动时给每个窗口同一份只读预选。窗口回传已接受的标识，服务重启后重新选择。"""

from dataclasses import dataclass, field
from pathlib import Path
from secrets import token_urlsafe

from ..app import paths
from ..lookup.query import audio_locale
from ..messages import error, error_fields
from .manifest_input import (
    ManifestInput,
    invalid,
    local_part,
    manifest_id,
    resolve_source,
)


def _starts_with_game():
    from .profile import startup_settings

    settings = startup_settings("startup_source", "last_source")
    source = settings.get("startup_source", "game")
    if source == "last":
        source = settings.get("last_source", "game")
    return source == "game"


@dataclass(frozen=True, slots=True)
class Preselection:
    game: str | None = None
    locale: str | None = None
    output: str | None = None
    cdn: str | None = None
    game_manifest: str | None = None
    lcu_manifest: str | None = None
    bundle_url: str | None = None
    id: str = field(default_factory=token_urlsafe)

    @classmethod
    def from_args(cls, args):
        """在启动目录解析相对路径。先区分 ID 和 ./ 指定的同名文件，再转成绝对位置。"""
        output = getattr(args, "output", None)
        options = {
            key: getattr(args, key, None)
            for key in ("cdn", "game_manifest", "lcu_manifest", "bundle_url")
        }
        if not (args.path or args.locale or output or any(options.values())):
            return None
        for key in ("game_manifest", "lcu_manifest"):
            value = options[key]
            if value and manifest_id(value) is None:
                options[key] = str(paths.command_path(value))
        return cls(
            game=str(paths.command_path(args.path)) if args.path else None,
            locale=args.locale,
            output=str(paths.command_path(output)) if output else None,
            **options,
        )

    def describe(self, saved):
        """只提供选择器所需的展示值，不在 init 联网或把本机清单路径交给页面。"""
        row = {"id": self.id}
        if self.locale:
            row["locale"] = self.locale
        if self.output:
            row["output"] = self.output
            try:
                paths.check_output_path(paths.local_path(self.output))
            except (OSError, ValueError) as exc:
                # 成品目录尚可另选。保留输入并单独提示，不阻止打开本次来源。
                row["output_error"] = error_fields(exc)
        if self.cdn or self.game_manifest:
            row["kind"] = "cdn"
            if self.cdn:
                row["cdn"] = self.cdn
            for role, value in (
                ("game", self.game_manifest),
                ("lcu", self.lcu_manifest),
            ):
                if value:
                    if name := manifest_id(value):
                        row[f"{role}_manifest"] = name
                    else:
                        row[f"{role}_file"] = (
                            Path(value).name or f"{role.upper()}.manifest"
                        )
            if self.bundle_url is not None:
                from .riot_transport import bundle_base

                try:
                    bundle_base(self.bundle_url)
                except ValueError as exc:
                    row["error"] = error_fields(exc)
                else:
                    row["bundle_url"] = self.bundle_url
        elif self.game or (self.locale and saved and _starts_with_game()):
            row["kind"] = "game"
        elif self.locale:
            row["kind"] = "locale"
        else:
            row["kind"] = "output"
        return row

    def _file(self, role, token):
        value = self.game_manifest if role == "game" else self.lcu_manifest
        if token != self.id or not value or manifest_id(value):
            raise invalid(role.upper())
        return value

    def manifest(self, data, versions):
        """只解析启动时指定的文件。纠正一侧时可保留另一侧，HTTP 不能传入本机文件名。"""
        if data.keys() == {"preselection_id"}:
            if data["preselection_id"] != self.id:
                raise error("expired")
            return resolve_source(
                cdn=self.cdn,
                game_manifest=self.game_manifest,
                lcu_manifest=self.lcu_manifest,
                bundle_url=self.bundle_url,
                versions=versions,
            )
        if "game" not in data or data.keys() - {"game", "lcu", "bundle_url"}:
            raise invalid()
        files = {}
        for role in ("game", "lcu"):
            part = data.get(role)
            if isinstance(part, dict) and "preselection" in part:
                if part.keys() != {"preselection"}:
                    raise invalid(role.upper())
                files[role] = self._file(role, part["preselection"])
        # 先核对所有引用，再读取任一清单。仅 GAME 时沿用原单清单输入格式。
        parts = data.copy()
        for role, path in files.items():
            parts[role] = local_part(path, role.upper())
        if "lcu" not in parts:
            parts.update(parts.pop("game"))
        return ManifestInput.parse(parts)


def inspect_manifest(server, data):
    """手动输入与启动预选共用同一个检测上下文。"""
    initial = "preselection_id" in data
    if initial or any(
        isinstance(part, dict) and "preselection" in part
        for part in (data.get("game"), data.get("lcu"))
    ):
        if not server.setup.preselection:
            raise error("expired")
        data = server.setup.preselection.manifest(data, server.manifest_versions)
    info = server.manifests.inspect(data)
    if initial and (requested := server.setup.preselection.locale):
        # 配音不可用不丢弃已核实的清单及其会话。用户可直接改选，再经 open-manifest 确认。
        try:
            info["locale"] = audio_locale(requested, info["locales"], required=True)
        except ValueError as exc:
            info["locale_error"] = error_fields(exc)
    return info
