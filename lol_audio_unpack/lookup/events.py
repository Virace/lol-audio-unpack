"""从 BIN 原始声明查找事件，仅使用播放动作给出的候选。"""

from dataclasses import asdict, dataclass
from io import BytesIO

from league_tools import BNK, NativeHIRC

from ..messages import error, error_fields
from .resources import EVENT_BANK, ChoiceRequired, record_issue

# Wwise 145 中实测的静音、音量、滤波、效果和参数控制。只认明确的动作码。
CONTROLS_145 = {
    0x0602,
    0x0603,
    0x0703,
    0x0A02,
    0x0A03,
    0x0B02,
    0x0B03,
    0x0C02,
    0x0C03,
    0x0D02,
    0x0D03,
    0x0F02,
    0x1302,
    0x1A02,
}
PLAY_EVENT = 0x2103


def control_action(code, version):
    return (
        code >> 8 == 1
        or code in (0x1204, 0x1901)
        or (version == 145 and code in CONTROLS_145)
    )


def action_evidence(bank, resolution, play):
    """播放分支由格式库遍历。仅当整条同库引用链都可解释时标作纯控制。"""
    if not resolution.actions:
        return {}
    evidence = {}
    events = [resolution.event_id]
    nested = [a.id_ext for a in resolution.actions if a.action_type == PLAY_EVENT]
    if nested:
        linked = {target for _, role, target in play.edges if role == "event"}
        evidence["nested_events"] = sorted(linked)
        # 旧联调库可能只认识直接 Play，不能忽略尚未展开的 PlayEvent。
        unresolved = set(nested).difference(linked) | linked.difference(bank.events)
        if unresolved:
            evidence["unresolved_events"] = sorted(unresolved, key=str)
            return evidence
        if play.status != "empty":
            return evidence
        events.extend(linked)
    if all(
        bank.events[event].event_ids
        and all(
            (action := bank.event_actions.get(key)) is not None
            and (
                control_action(action.action_type, bank.version)
                or action.action_type == PLAY_EVENT
            )
            for key in bank.events[event].event_ids
        )
        for event in events
    ):
        evidence["control_only"] = True
    return evidence


def diagnostics(play):
    """未决关系只保留复查所需的库与对象，不复制整张事件图。"""
    details = {"bank": play.bank}
    for field in ("missing_ids", "empty_ids", "unsupported_ids", "ambiguous_banks"):
        if values := getattr(play, field):
            details[field] = list(values)
    missing_banks = {
        (action.bank_id, action.bank_type)
        for action in play.actions
        if action.action_type >> 8 == 4
        and action.bank_id
        and action.id_ext in play.missing_ids
        and any(
            parent == action.object_id and role == "target" and owner is None
            for (parent, role, _), (_, owner) in zip(
                play.edges, play.edge_banks, strict=True
            )
        )
    }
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
    # 早期清单尚未单列控制动作，保留纯 Stop 的已知含义。
    if (
        event["status"] == "unsupported"
        and event.get("actions")
        and "bank" not in event
    ):
        return not all(code >> 8 == 1 for code in event["actions"])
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
        self.split = dict(split_banks(units))
        self.verified = {}
        for unit in units:
            for path in event_paths(unit.bank_path):
                self.linked.setdefault(path, set()).update(unit.bank_path)

    def verify_audio(self, path, bank):
        """仅在本皮肤的独立声明、完整 Sound 引用和 DIDX 三者一致时关联。"""
        if path not in self.verified:
            entry = self.client.unique(self.split[path])
            sounds = {s.source_id for s in bank.sounds.values() if s.source_id}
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
                with entry.open() as stream:
                    data = stream.read()
                for other in others:
                    with other.open() as stream:
                        if data != stream.read():
                            raise error("event_bank_conflict", path=path)
                origin = {**origin, "identical": [o.origin for o in others]}
                source = BytesIO(data)
            else:
                source = entry.open()
            with source:
                try:
                    graph = NativeHIRC.from_stream(source, name=path)
                except Exception as exc:  # 格式库有多种独立的解析异常。
                    raise error("event_bank_invalid", path=path) from exc
            self.loaded[path] = origin, graph.banks[path]
        return self.loaded[path]

    def resolve(self, declaration):
        paths = event_paths(declaration.banks)
        if not paths:
            raise error("event_bank_missing", event=declaration.name)
        if len(paths) > 1:
            raise error("event_bank_ambiguous", event=declaration.name, paths=paths)
        path = paths[0]
        origin, bank = self.load(path)
        if path in self.split:
            origin = dict(origin, paired_audio=self.verify_audio(path, bank))
        graph = NativeHIRC()
        graph.add_bank(bank)
        resolution = graph.resolve_event(declaration.hash, bank=path)
        kinds = {a.action_type >> 8 for a in resolution.actions}
        mixed = (4 in kinds and len(kinds) > 1) or any(
            a.action_type == PLAY_EVENT for a in resolution.actions
        )
        play = (
            graph.resolve_event(declaration.hash, bank=path, play_only=True)
            if mixed
            else resolution
        )

        # 仅显式 Play 引用无法定位目标库时扩大查询，不能按相同对象 ID 猜来源。
        external = any(
            role == "target" and owner is None
            for (_, role, _), (_, owner) in zip(
                play.edges, play.edge_banks, strict=True
            )
        )
        if external:
            play = self.combined().resolve_event(
                declaration.hash, bank=path, play_only=mixed
            )
            if not mixed:
                resolution = play

        allowed = {number: set() for number in play.media_ids}
        for (_, role, number), (owner, _) in zip(
            play.edges, play.edge_banks, strict=True
        ):
            if role == "media" and number in allowed:
                paths = declaration.banks if owner == path else self.linked[owner]
                allowed[number].update(paths)
                if owner in self.split:
                    allowed[number].add(self.verify_audio(owner, self.load(owner)[1]))
        return origin, resolution, play, allowed

    def combined(self):
        if self.graph is None:
            graph = NativeHIRC()
            for path in self.linked:
                graph.add_bank(self.load(path)[1])
            self.graph = graph
        return self.graph

    def companions(self, resolution, missing, allowed):
        """缺位置时核对同一声明范围中的其他图，仅补动作和全部边一致的分支。"""
        if not missing or resolution.status != "complete":
            return []
        graph = self.combined()
        evidence = []
        for path, bank in graph.banks.items():
            if path == resolution.bank or resolution.event_id not in bank.events:
                continue
            other = graph.resolve_event(resolution.event_id, bank=path)
            if other.status != "complete" or other.edges != resolution.edges:
                continue
            if [a.action_type for a in other.actions] != [
                a.action_type for a in resolution.actions
            ]:
                continue
            numbers = {
                number
                for (_, role, number), (owner, _) in zip(
                    other.edges, other.edge_banks, strict=True
                )
                if role == "media" and owner == path and number in missing
            }
            if numbers:
                for number in numbers:
                    allowed[number].update(self.linked[path])
                evidence.append({"bank": path, "media_ids": sorted(numbers)})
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
        declaration = matches[0]
        result.update(category=declaration.category, event_hash=declaration.hash)
        origin, resolution, play, allowed = self.resolve(declaration)
        result["event_bank"] = origin
        result["actions"] = [a.action_type for a in resolution.actions]
        result["resolution"] = asdict(resolution)
        result.update(action_evidence(self.load(resolution.bank)[1], resolution, play))
        if result.get("unresolved_events"):
            record_issue(result, error("play_event_unresolved", event=name))
        if play is not resolution:
            result["play_resolution"] = asdict(play)
        if not allowed:
            raise error("event_not_playable", event=name, status=resolution.status)
        if play.status != "complete":
            record_issue(
                result, error("playback_unresolved", event=name, status=play.status)
            )
        banks = dict.fromkeys(declaration.banks)
        for paths in allowed.values():
            banks.update(dict.fromkeys(sorted(paths)))
        return banks, allowed, resolution

    def relations(self, units, locations, *, full=True):
        """入库时按声明保留关系缺口。未解析的动作不妨碍独立保存原始媒体。"""
        for declaration in declarations(units):
            row = declaration.describe()
            try:
                origin, resolution, play, allowed = self.resolve(declaration)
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
                if full:
                    absent = sorted(
                        n
                        for n, banks in allowed.items()
                        if not any(
                            c.location["path"] in banks for c in locations.get(n, ())
                        )
                    )
                    if absent:
                        row["missing_media"] = absent
            except (OSError, EOFError, ValueError) as exc:
                # 原始声明还会写入固定清单，不能因两次执行的界面语言不同而冲突。
                yield dict(row, status="failed", **error_fields(exc, language="zh")), {}
                continue
            row.update(action_evidence(self.load(resolution.bank)[1], resolution, play))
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
