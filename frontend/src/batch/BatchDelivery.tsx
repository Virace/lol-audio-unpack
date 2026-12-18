import { Icon } from '../shared/Icon';
import { directories } from '../shared/paths';
import { useLayoutEffect, useRef } from 'react';
import { batchFormats as formats, batchSamples as samples } from '../delivery/formats';
import { Segments } from '../shared/Segments';
import {
  actions,
  filters,
  lobbyLabels,
  modes,
  onlyLobby,
  scopeHint,
  type BatchState,
  type Patch,
} from './batch-model';
import type { BatchRange } from './batch-range';

type Props = {
  state: BatchState;
  range: BatchRange;
  patch: Patch;
  library: string;
  busy: boolean;
  browse: () => void;
  reset: () => void;
  start: () => void;
};

function options<T extends string>(labels: Record<T, string>) {
  return Object.entries(labels) as [T, string][];
}
const modeChoices = options(modes);
const filterChoices = options(filters);
const formatChoices = options(formats);

function outputHint(state: BatchState) {
  if (!state.saveAs) return '默认按语言、英雄或地图和皮肤整理，不带版本号。';
  return (
    (state.organized ? '本次按原目录结构保存' : '本次直接保存文件') +
    (state.includeVersion ? '，另加游戏版本目录。' : '。')
  );
}

function FormatFields({ state, patch }: Pick<Props, 'state' | 'patch'>) {
  const field = useRef<HTMLDivElement>(null);
  const before = useRef<number | null>(null);
  function changeFormat(format: BatchState['format']) {
    if (state.format === format) return;
    before.current = field.current?.getBoundingClientRect().height ?? null;
    patch({ format });
  }
  useLayoutEffect(() => {
    const node = field.current;
    const from = before.current;
    before.current = null;
    if (!node || from == null || matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    const height = node.getBoundingClientRect().height;
    const animation = node.animate(
      [
        { height: from + 'px', opacity: 0.5, overflow: 'clip' },
        { height: height + 'px', opacity: 1, overflow: 'clip' },
      ],
      { duration: 180, easing: 'cubic-bezier(.2,.75,.2,1)' },
    );
    return () => animation.cancel();
  }, [state.format]);
  return (
    <>
      <b>导出格式</b>
      <div className="seg" role="group" aria-label="导出格式">
        <Segments options={formatChoices} value={state.format} onChange={changeFormat} batchKey="format" />
      </div>
      <div id="batch-format-fields" ref={field}>
        <div className="batch-sample" id="batch-sample" hidden={state.format === 'wem'}>
          <label htmlFor="batch-sample-format">WAV 采样格式</label>
          <select
            className="input"
            data-field="sample_format"
            id="batch-sample-format"
            value={state.sample_format}
            onChange={(event) =>
              patch({ sample_format: event.currentTarget.value as BatchState['sample_format'] })
            }
          >
            {Object.entries(samples).map(([id, name]) => (
              <option key={id} value={id}>
                {name}
              </option>
            ))}
          </select>
        </div>
        <div id="batch-hardlink" hidden={state.format === 'wav'}>
          <label className="batch-option">
            <input
              type="checkbox"
              data-field="hardlink"
              checked={state.hardlink}
              onChange={(event) => patch({ hardlink: event.currentTarget.checked })}
            />
            原件使用硬链接
          </label>
          <div className="batch-hint">
            同一盘上共用一份数据，节省空间。删除导出文件不影响原件，原地修改会改动原件。WAV 单独保存。
          </div>
        </div>
      </div>
    </>
  );
}

function ExportOptions({ state, range, patch, reset, browse }: Props) {
  const grouped = !state.saveAs || state.organized;
  return (
    <>
      <div className="batch-fields batch-delivery">
        <div className="hero-row">
          <label htmlFor="batch-output">
            <b id="batch-path-label">{state.saveAs ? '本次另存到' : '默认导出目录'}</b>
          </label>
          <button className="btn btn-ghost btn-xs" data-b="default-output" onClick={reset}>
            恢复默认目录
          </button>
        </div>
        <div className="batch-path">
          <input
            className="input mono"
            data-field="output"
            id="batch-output"
            placeholder="输入或粘贴完整的本机目录"
            value={state.output}
            onChange={(event) => patch({ output: event.currentTarget.value, saveAs: true })}
          />
          {directories.desktop && (
            <button className="btn btn-sec btn-sm" data-b="output" aria-label="另存到其他目录" onClick={browse}>
              浏览…
            </button>
          )}
        </div>
        <div className="batch-line" id="batch-save-as" hidden={!state.saveAs}>
          <label className="batch-option">
            <input
              type="checkbox"
              data-field="organized"
              checked={state.organized}
              onChange={(event) => patch({ organized: event.currentTarget.checked })}
            />
            保留目录结构
          </label>
          <label className="batch-option">
            <input
              type="checkbox"
              data-field="includeVersion"
              checked={state.includeVersion}
              onChange={(event) => patch({ includeVersion: event.currentTarget.checked })}
            />
            加入游戏版本号
          </label>
        </div>
        <div className="batch-hint" id="batch-output-hint">
          {outputHint(state)}
        </div>
        <div className="batch-hint">原件同时保留在媒体库。只需原件时，选择「批量入库」。</div>
      </div>
      <details
        className="batch-advanced"
        open={state.advanced}
        onToggle={(event) => {
          if (event.currentTarget.open !== state.advanced) patch({ advanced: event.currentTarget.open });
        }}
      >
        <summary>
          高级设置 · {formats[state.format]}
          {state.hardlink && state.format !== 'wav' && ' · 硬链接'}
        </summary>
        <div className="batch-fields">
          <FormatFields state={state} patch={patch} />
          <div className="batch-line batch-grouping">
            <label className="batch-option">
              <input
                type="checkbox"
                data-field="group_type"
                disabled={!grouped}
                checked={grouped && state.group_type}
                onChange={(event) => patch({ group_type: event.currentTarget.checked })}
              />
              按类型分目录
            </label>
            <label className="batch-option">
              <input
                type="checkbox"
                data-field="group_event"
                disabled={!grouped}
                checked={grouped && state.group_event}
                onChange={(event) => patch({ group_event: event.currentTarget.checked })}
              />
              按事件分目录
            </label>
          </div>
          <label className="batch-option" hidden={!!range.selected.length && !range.hasHero}>
            <input
              type="checkbox"
              data-field="separate"
              disabled={!grouped || state.group_event}
              checked={grouped && (state.separate || state.group_event)}
              onChange={(event) => patch({ separate: event.currentTarget.checked })}
            />
            按来源分别导出，保留重复原件
          </label>
          <div id="batch-group-note" className="batch-hint">
            {grouped
              ? '格式与分组设置自动保存。按事件分目录会保留各来源的文件。'
              : '直接保存时不创建类型或事件目录。'}
          </div>
        </div>
      </details>
    </>
  );
}

function ContentFilters({ state, range, patch }: Props) {
  const audit = state.action === 'audit';
  const heroOptions = !range.selected.length || range.hasHero;
  const lobbyLabel = lobbyLabels[state.filter];
  return (
    <div className="batch-fields">
      <div className="hero-row">
        <b id="batch-scope">{audit ? '检查范围' : '音频内容'}</b>
        <span id="batch-count">已选 {range.selected.length} 个对象</span>
      </div>
      <div className="batch-contents seg" role="group" aria-label="音频内容" hidden={audit}>
        <Segments
          options={filterChoices}
          value={state.filter}
          onChange={(filter) => patch({ filter })}
          batchKey="filter"
        />
      </div>
      <div id="batch-filter-options" hidden={audit}>
        <label className="batch-option" id="batch-lobby" hidden={!heroOptions || !lobbyLabel}>
          <input
            type="checkbox"
            data-field="lobby"
            checked={state.lobby}
            onChange={(event) => patch({ lobby: event.currentTarget.checked })}
          />
          <span>{heroOptions && lobbyLabel ? '包含' + lobbyLabel : ''}</span>
        </label>
        <div id="batch-lobby-info" className="batch-hint" hidden={!onlyLobby(state)}>
          只处理{lobbyLabels.all}，按所选模式获取，不分皮肤。
        </div>
        <div id="batch-unique" hidden={!heroOptions}>
          <label className="batch-option">
            <input
              type="checkbox"
              data-field="unique_only"
              checked={state.unique_only}
              onChange={(event) => patch({ unique_only: event.currentTarget.checked })}
            />
            仅取独有音频
          </label>
          <div className="batch-hint">{scopeHint(state.unique_only, onlyLobby(state), range.includesMap)}</div>
        </div>
      </div>
    </div>
  );
}

export function BatchDelivery(props: Props) {
  const { state, range, patch, busy, library, start } = props;
  const isExport = state.action === 'export';
  const disabled = busy || !range.selected.length || range.waiting || (isExport && !state.output.trim());
  return (
    <div id="batch-options">
      <div className="batch-actions seg" role="group" aria-label="任务类型">
        <Segments
          options={modeChoices}
          value={state.action}
          onChange={(action) => patch({ action })}
          batchKey="action"
        />
      </div>
      <ContentFilters {...props} />
      <div id="batch-action-options">
        {isExport ? (
          <ExportOptions {...props} />
        ) : state.action === 'archive' ? (
          <div className="batch-fields batch-delivery">
            <b>本地媒体库</b>
            <div className="batch-hint mono">{library}</div>
            <div className="batch-hint">
              保留所选原件和版本信息，便于离线试听。相同内容只存一份，不另外生成导出文件。
            </div>
          </div>
        ) : (
          <div className="batch-hint">检查范围包含没有关联音频的事件，不能按音频类型筛选。检查不保存文件。</div>
        )}
        <button
          id="batch-go"
          className="btn btn-primary"
          data-b="start"
          disabled={disabled}
          title={busy ? '请等待当前任务结束，可先调整下次选择' : ''}
          onClick={start}
        >
          {isExport ? '批量导出 · ' + formats[state.format] : actions[state.action]} <Icon name="forward" />
        </button>
      </div>
    </div>
  );
}
