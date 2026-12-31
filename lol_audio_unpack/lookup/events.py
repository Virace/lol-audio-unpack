"""从 BIN 原始声明查找事件，仅使用播放动作给出的候选。"""

from contextlib import nullcontext
from dataclasses import asdict, dataclass, replace

from league_tools import BNK, EventResult, FormatError, NativeHIRC, PlaybackResult

from ..failures import stop_reason
from ..messages import error, error_fields, known_error_code
from .resources import EVENT_BANK, ChoiceRequired, record_issue


def describe_resolution(resolution: EventResult) -> dict:
    """只公开查询结果，避免把格式库的内部索引写进 CLI 和 API 响应。"""
    return {k: v for k, v in asdict(resolution).items() if not k.startswith("_")}


def action_evidence(playback: PlaybackResult) -> dict:
    """沿用清单的稀疏字段，控制链和嵌套事件由同一次播放查询判定。"""
    evidence = {}
    if playback.nested_events or playback.unresolved_events:
        evidence["nested_events"] = list(playback.nested_events)
    if playback.unresolved_events:
        evidence["unresolved_events"] = sorted(playback.unresolved_events, key=str)
    if playback.control_only:
        evidence["control_only"] = True
    return evidence


def diagnostics(play):
    """未决关系只保留复查所需的库与对象，不复制整张事件图。"""
    details = {"bank": play.bank}
    for field in ("missing_ids", "empty_ids", "unsupported_ids", "ambiguous_banks"):
        if values := getattr(play, field):
            details[field] = list(values)
    missing_banks = {(ref.bank_id, ref.bank_type) for ref in play.missing_banks}
    if missing_banks:
        details["missing_banks"] = sorted(missing_banks)
    return details


@dataclass(frozen=True)
class Declaration:
    category: str
    banks: tuple[str, ...]
    name: str
    hash: int

    def describe(self):
        return {"name": self.name, "hash": self.hash, "category": self.category}


def declarations(units):
    return dict.fromkeys(
        Declaration(unit.category, tuple(unit.bank_path), event.string, event.hash)
        for unit in units
        for event in unit.events
    )


def event_paths(banks):
    return [path for path in banks if EVENT_BANK.fullmatch(path)]


def incomplete(event):
    if event.get("unresolved_events"):
        return True
    if event.get("control_only") or event.get("play_status") in ("complete", "empty"):
        return False
    return event["status"] not in ("complete", "empty")


def split_banks(units):
    """同一皮肤单列的事件库和音频库，先按声明路径找待核对的配对。"""
    solo = [u for u in units if len(u.bank_path) == 1]
    audio = {u.bank_path[0] for u in solo if not u.events}
    for unit in solo:
        path = unit.bank_path[0]
        if unit.events and (match := EVENT_BANK.fullmatch(path)):
            companion = f"{match[1]}_audio{match[2]}.bnk"
            if companion in audio:
                yield path, companion


class EventIndex:
    """同一请求只解析一次相同事件库。每个事件仍按原始库和哈希求值。"""

    def __init__(self, client, units, loaded=None):
        self.client = client
        self.loaded = {} if loaded is None else loaded
        self.graph = None
        self.linked = {}
        self.paths = {p for unit in units for p in unit.bank_path}
        self.split = dict(split_banks(units))
        self.verified = {}
        for unit in units:
            for path in event_paths(unit.bank_path):
                self.linked.setdefault(path, set()).update(unit.bank_path)

    def verify_audio(self, path):
        """仅在本皮肤的独立声明、完整 Sound 引用和 DIDX 三者一致时关联。"""
        if path not in self.verified:
            entry = self.client.unique(self.split[path])
            bank = self.load(path)[1].banks[path]
            sounds = {
                s.source_id
                for s in bank.sounds.values()
                if s.source_id and not s.is_silence
            }
            with entry.open() as stream, BNK(stream) as audio:
                ids = {record.id for record in audio.files}
                if (
                    not sounds
                    or bank.music_tracks
                    or not audio.has_data
                    or sounds != ids
                    or len(ids) != len(audio.files)
                ):
                    raise error("event_bank_media_mismatch", path=path)
            self.verified[path] = self.split[path]
        return self.verified[path]

    def load(self, path):
        if path not in self.loaded:
            entry, *others = self.client.entries(path)
            origin = entry.origin
            if others:
                # 地图与 Common 同路径时只共用经完整比对的事件图，不合并媒体位置。
                data = entry.read()
                if any(data != other.read() for other in others):
                    raise error("event_bank_conflict", path=path)
                origin = {**origin, "identical": [o.origin for o in others]}
                source = nullcontext(data)
            else:
                source = entry.open()
            with source as stream:
                try:
                    graph = NativeHIRC.from_stream(stream, name=path)
                except FormatError as exc:
                    raise error("event_bank_invalid", path=path) from exc
            self.loaded[path] = origin, graph
        return self.loaded[path]

    def resolve(self, declaration):
        paths = event_paths(declaration.banks)
        if not paths:
            raise error("event_bank_missing", event=declaration.name)
        if len(paths) > 1:
            raise error("event_bank_ambiguous", event=declaration.name, paths=paths)
        path = paths[0]
        origin, graph = self.load(path)
        if path in self.split:
            origin = dict(origin, paired_audio=self.verify_audio(path))
        playback = graph.resolve_playback(declaration.hash, bank=path)
        # 仅显式缺库时扩展到同一声明范围。混合动作仍保留单库的原始诊断。
        if playback.play.missing_banks and len(self.linked) > 1:
            combined = self.combined().resolve_playback(declaration.hash, bank=path)
            if playback.play is not playback.resolution:
                combined = replace(combined, resolution=playback.resolution)
            playback = combined

        allowed = {number: set() for number in playback.play.media_ids}
        for source in playback.play.media_sources:
            # 结构引用也有来源，只有播放候选才能获得物理位置。
            if source.media_id not in allowed:
                continue
            owner = source.bank
            paths = declaration.banks if owner == path else self.linked[owner]
            allowed[source.media_id].update(paths)
            if owner in self.split:
                allowed[source.media_id].add(self.verify_audio(owner))
        return origin, playback, allowed

    def combined(self):
        if self.graph is None:
            graph = NativeHIRC()
            for path in self.linked:
                graph.add_bank(self.load(path)[1].banks[path])
            self.graph = graph
        return self.graph

    def needs_media(self, locations):
        """源编号都已在目录里时，浏览原件可推迟逐条事件求值。"""
        for path in self.linked:
            try:
                bank = self.load(path)[1].banks[path]
            except (OSError, EOFError, ValueError) as exc:
                if stop_reason(exc):
                    raise
                # 事件读取失败由 relations 按声明报告，不影响其余事件补查。
                return True
            if any(s.source_id not in locations for s in bank.sounds.values()):
                return True
            if any(
                n not in locations
                for track in bank.music_tracks.values()
                for n in track.file_ids
            ):
                return True
        return False

    def companions(self, resolution, missing, allowed):
        """缺位置时核对同一声明范围中的其他图，仅补动作和全部边一致的分支。"""
        if not missing or resolution.status != "complete":
            return []
        playback = self.combined().resolve_playback(
            resolution.event_id, bank=resolution.bank, missing_media=missing
        )
        evidence = []
        for path, numbers in playback.companions:
            for number in numbers:
                allowed[number].update(self.linked[path])
            evidence.append({"bank": path, "media_ids": list(numbers)})
        return evidence

    def lookup(self, units, name, result):
        matches = [d for d in declarations(units) if d.name == name]
        if not matches:
            raise error("event_not_declared", event=name)
        if len(matches) != 1:
            result["declarations"] = [d.describe() for d in matches]
            raise ChoiceRequired(
                "category",
                "event_category_required",
                event=name,
                available=list(dict.fromkeys(d.category for d in matches)),
            )
        return self.resolve_event(matches[0], result)

    def resolve_event(self, declaration, result, *, require_complete=False):
        """只用这条声明所属组的事件图求值，同名声明由调用方分别保留。"""
        name = declaration.name
        result.update(category=declaration.category, event_hash=declaration.hash)
        origin, playback, allowed = self.resolve(declaration)
        resolution, play = playback.resolution, playback.play
        result["event_bank"] = origin
        result["actions"] = [a.action_type for a in resolution.actions]
        result["resolution"] = describe_resolution(resolution)
        result.update(action_evidence(playback))
        if result.get("unresolved_events"):
            exc = error("play_event_unresolved", event=name)
            if require_complete:
                raise exc
            record_issue(result, exc)
        if play is not resolution:
            result["play_resolution"] = describe_resolution(play)
        if not allowed:
            raise error("event_not_playable", event=name, status=resolution.status)
        if play.status != "complete":
            exc = error("playback_unresolved", event=name, status=play.status)
            if require_complete:
                raise exc
            record_issue(result, exc)
        banks = dict.fromkeys(declaration.banks)
        for paths in allowed.values():
            banks.update(dict.fromkeys(sorted(paths)))
        return banks, allowed, resolution

    def relations(self, units, locations, *, supplement=None):
        """入库时按声明保留关系缺口。未解析的动作不妨碍独立保存原始媒体。"""
        for declaration in declarations(units):
            row = declaration.describe()
            try:
                origin, playback, allowed = self.resolve(declaration)
                resolution, play = playback.resolution, playback.play
                if "paired_audio" in origin:
                    row["paired_audio"] = origin["paired_audio"]
                if play is not resolution:
                    row["play_status"] = play.status
                missing = {
                    n
                    for n, banks in allowed.items()
                    if n in locations
                    and not any(c.location["path"] in banks for c in locations[n])
                }
                evidence = self.companions(resolution, missing, allowed)
                if evidence:
                    row["companions"] = evidence
                absent = sorted(
                    n
                    for n, banks in allowed.items()
                    if not any(
                        c.location["path"] in banks for c in locations.get(n, ())
                    )
                )
                if absent and supplement is not None:
                    absent = supplement(absent, allowed)
                if absent:
                    row["missing_media"] = absent
            except (OSError, EOFError, ValueError) as exc:
                self.client.check_active()
                if stop_reason(exc):
                    raise
                # 只查曲目时不会输出事件错误，但坏片也可能使补查少返回位置。
                if known_error_code(exc) == "unavailable":
                    self.client.retry_media = True
                # 原始声明还会写入固定清单，不能因两次执行的界面语言不同而冲突。
                yield dict(row, status="failed", **error_fields(exc, language="zh")), {}
                continue
            row.update(action_evidence(playback))
            if not row.get("control_only") and (
                play.status not in ("complete", "empty")
                or row.get("missing_media")
                or row.get("unresolved_events")
            ):
                row.update(diagnostics(play))
            row.update(
                status=resolution.status,
                actions=[a.action_type for a in resolution.actions],
            )
            yield row, allowed
