import { useEffect, useMemo, useRef, useState } from 'react';
import { api } from '../shared/http';
import { closeDialog, DialogFooter, problem, showDialog } from '../shared/dialog';
import { HiddenSkins, SkinOption } from './SkinRows';
import {
  prepareSkins,
  selectedSkins,
  skinRows,
  type Family,
  type Sharing,
  type Side,
  type Skin,
  type SkinSelection,
} from './skin-model';

type Scope = { champion: string; client: string; locale: string };
type Model = {
  scope: Scope;
  skins: Skin[];
  numbers: number[];
  signal: AbortSignal;
  entry?: { special?: string };
  sharing?: Sharing | null;
};
type Apply = (selection: SkinSelection) => void;
type Selection = { selected: SkinSelection; signal: AbortSignal };
type FamilyOptions = Selection & { scope: Scope; classic: string };
type MusicOptions = Selection & { ordinary: Side; classic?: Side };
type PickerOptions = {
  signal: AbortSignal;
  batch: boolean;
  classic: boolean;
  music: boolean;
  apply: Apply;
};
type Load = () => Family | Promise<Family>;
type Prepared = ReturnType<typeof prepareSkins>;

export function chooseSkin(model: Model, apply: (numbers: number[]) => void, batch = false) {
  const alias = model.scope.champion;
  const selected: SkinSelection = new Map([[alias, model.numbers]]);
  return choose(
    {
      signal: model.signal,
      batch,
      classic: false,
      music: false,
      apply: (result) => {
        const numbers = result.get(alias);
        if (numbers) apply(numbers);
      },
    },
    selected,
    async () => {
      // 资料不完整仍允许按原始名单选择，未核实的音频不标记为共用。
      model.sharing ??= await api('skin-sharing', model.scope, model.signal).catch(() => null);
      return { ordinary: { alias, skins: model.skins, sharing: model.sharing, special: model.entry?.special } };
    },
  );
}

export function chooseFamily({ scope, classic, selected, signal }: FamilyOptions, apply: Apply, batch = false) {
  return choose({ signal, batch, classic: true, music: false, apply }, selected, () =>
    api('skin-family', { ...scope, classic }, signal),
  );
}

// 只展示命中的皮肤，不为音乐列表再次查询整套语音、音效和共享关系。
export function chooseMusic({ ordinary, classic, selected, signal }: MusicOptions, apply: Apply) {
  return choose({ signal, batch: true, classic: false, music: true, apply }, selected, () => ({
    ordinary,
    classic,
  }));
}

async function choose(options: PickerOptions, selected: SkinSelection, load: Load) {
  const request = Promise.resolve()
    .then(load)
    .then((family) => prepareSkins(family, selected, options.music));
  const dialog = showDialog(
    options.music ? '选择有音乐的皮肤' : '选择皮肤',
    <SkinPicker {...options} request={request} />,
  );
  dialog.querySelector<HTMLInputElement>('#skin-search')?.focus();
  // 调用方等待加载完成。只由仍挂载的选择器显示错误，关闭或切源后不影响新弹窗。
  await request.catch(() => undefined);
}

function SkinPicker({
  signal,
  batch,
  classic,
  music,
  apply,
  request,
}: PickerOptions & { request: Promise<Prepared> }) {
  const [data, setData] = useState<Prepared>();
  const [failed, setFailed] = useState(false);
  const [query, setQuery] = useState('');
  const [mode, setMode] = useState('');
  const [only, setOnly] = useState(false);
  const [collapse, setCollapse] = useState(true);
  const [expanded, setExpanded] = useState(new Map<number, boolean>());
  const [picks, setPicks] = useState(new Set<number>());
  const filter = useRef<HTMLInputElement>(null);
  const list = useRef<HTMLDivElement>(null);

  useEffect(() => {
    let active = true;
    request.then(
      (result) => {
        if (!active || signal.aborted) return;
        setData(result);
        setOnly(result.independent);
        setPicks(result.initial);
        setExpanded(result.expanded);
      },
      (error) => {
        if (!active || signal.aborted) return;
        setFailed(true);
        problem(error);
      },
    );
    return () => {
      active = false;
    };
  }, [request, signal]);

  const rows = useMemo(
    () => (data ? skinRows(data.groups, mode, query.trim().toLowerCase(), only, collapse, expanded) : []),
    [data, mode, query, only, collapse, expanded],
  );
  const visible = new Set(rows.flatMap((row) => row.items.map((s) => s.id)));
  const all = visible.size > 0 && [...visible].every((id) => picks.has(id));
  const hidden =
    data?.groups
      .map((group) => group.variants.filter((s) => picks.has(s.id) && !visible.has(s.id)))
      .filter((items) => items.length) ?? [];
  const picked = data?.groups.filter((group) => group.variants.some((s) => picks.has(s.id))).length;
  const shown = rows.filter((row) => !row.modeRow).length;
  const status = data
    ? `显示 ${shown} / ${data.groups.length} 款 · 已选 ${picked}`
    : failed
      ? '无法核对两种模式的皮肤'
      : classic
        ? '正在核对两种模式的声音…'
        : '正在查找独立音频…';

  function commit(ids: Set<number>) {
    if (!data || signal.aborted || !ids.size) return;
    closeDialog();
    // 音乐列表不包含其他类型的款式。原样应用时保留其他类型下的选择。
    if (music && ids === picks && ids.size === data.initial.size && [...ids].every((id) => data.initial.has(id)))
      return;
    apply(selectedSkins(data.family, ids, batch && classic));
  }

  function toggle(ids: Iterable<number>, checked: boolean) {
    setPicks((previous) => {
      const next = new Set(previous);
      for (const id of ids) {
        if (checked) next.add(id);
        else next.delete(id);
      }
      return next;
    });
  }

  function resetRows() {
    setExpanded(new Map());
    if (list.current) list.current.scrollTop = 0;
  }

  return (
    <>
      <input
        className="input"
        type="search"
        placeholder="皮肤名、序号或完整 ID"
        id="skin-search"
        ref={filter}
        value={query}
        onChange={(event) => {
          setQuery(event.currentTarget.value);
          resetRows();
        }}
      />
      <div className="line wrap" hidden={music}>
        {classic && (
          <select
            id="skin-mode"
            className="input"
            aria-label="筛选模式"
            disabled={!data}
            value={mode}
            onChange={(event) => {
              setMode(event.currentTarget.value);
              resetRows();
            }}
          >
            {data && (
              <>
                <option value="">全部模式</option>
                <option value={data.family.ordinary.alias}>普通模式</option>
                <option value={data.family.classic?.alias}>经典模式</option>
              </>
            )}
          </select>
        )}
        <label className="line">
          <input
            id="independent-only"
            type="checkbox"
            disabled={!data?.independent}
            checked={only}
            onChange={(event) => {
              setOnly(event.currentTarget.checked);
              resetRows();
            }}
          />
          仅显示原皮和有独立音频的皮肤
        </label>
        <label className="line" hidden={only || !data?.shared} id="shared-option">
          <input
            id="collapse-skins"
            type="checkbox"
            checked={collapse}
            onChange={(event) => {
              setCollapse(event.currentTarget.checked);
              resetRows();
            }}
          />
          收起重复款式
        </label>
      </div>
      <div className="line space">
        <span className="muted" id="skin-count">
          {status}
        </span>
        <div className="line">
          <button
            className="btn btn-sec btn-sm"
            id="skin-all"
            disabled={!visible.size}
            onClick={() => toggle(visible, !all)}
          >
            {all ? '取消当前' : '全选当前'}
          </button>
          <button className="btn btn-ghost btn-sm" id="skin-none" onClick={() => setPicks(new Set())}>
            清空
          </button>
        </div>
      </div>
      <HiddenSkins
        items={hidden}
        classic={!!data?.family.classic}
        remove={(id) => toggle([id], false)}
        focusFilter={() => filter.current?.focus({ preventScroll: true })}
      />
      <div id="skin-list" ref={list}>
        {data &&
          (!rows.length
            ? '无匹配皮肤'
            : rows.map((row, index) => (
                <SkinOption
                  key={(row.modeRow ? 'mode-' : 'skin-') + row.id}
                  row={row}
                  index={index}
                  initial={data.initial}
                  picks={picks}
                  music={music}
                  toggle={toggle}
                  commit={commit}
                  fold={(id, open) => setExpanded((previous) => new Map(previous).set(id, open))}
                />
              )))}
      </div>
      <DialogFooter>
        <small>
          {data && !music && !data.independent
            ? '独立音频未核实，已列出所有款式'
            : batch
              ? '点名称只选该款，多选后应用'
              : '点名称查看声音，勾选多款合并浏览'}
        </small>
        <button className="btn btn-primary" id="skin-apply" disabled={!picks.size} onClick={() => commit(picks)}>
          应用选择
        </button>
      </DialogFooter>
    </>
  );
}
