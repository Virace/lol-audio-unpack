import { Icon } from '../shared/Icon';
import { memo, useLayoutEffect, useRef, type MouseEvent } from 'react';
import { types } from '../find/catalog';
import { ExportButton } from '../tasks/ExportButton';
import { overlayScroll, revealChange, type SoundHighlight } from '../shared/interaction';
import { followPlayback } from '../player/player';
import { versionLabel } from '../settings/preferences';
import type { Row, Track } from '../shared/track-types';

export type Menu = (
  event: MouseEvent<HTMLDivElement>,
  row: Row,
  checked: boolean,
  toggle: (checked?: boolean) => void,
) => void;

type RowActions = {
  play: (row: Row, play: boolean) => void;
  toggle: (t: Track) => void;
  check: (row: Row, checked: boolean) => void;
  menu: Menu;
};

export type Table = {
  rows: Row[];
  selected: Set<string>;
  starred: Set<string>;
  selectedTotal: number;
  selectedHere: number;
  enabled: number;
  current?: string;
  playing: boolean;
  recent: boolean;
  loading: boolean;
  selecting: boolean;
  message: string;
  count: string;
  page: number;
  pages: number;
  empty: 'missing' | 'filtered' | 'starred' | 'library' | 'error';
  directory: string;
  reveal?: { index: number; highlight?: SoundHighlight };
  actions: RowActions & {
    reset: () => void;
    clear: () => void;
    selectPage: (checked: boolean) => void;
    selectResults: () => void;
    refresh: () => void;
    deliver: () => void;
    turnPage: (delta: number) => void;
  };
};

function rowLabels(t: Track) {
  const skins = t.scope.skin_ids;
  const owner = t.owner || t.object || t.scope.champion || '未知对象';
  const skinLabel =
    skins && skins.length > 4 ? skins.slice(0, 3).join('、') + ' 等 ' + skins.length + ' 款' : skins?.join('、');
  const source = skins && skins.length > 1 ? owner + ' · ' + skinLabel : owner;
  const title =
    t.event && t.title?.startsWith(t.event + ' · ')
      ? t.title.slice(t.event.length + 3)
      : t.title || t.event || types[t.type] || '音频';
  const event = t.event || t.preferred || (t.lobby ? '大厅' : '未关联事件');
  const original = t.preferred === event ? t.category : t.preferred;
  const caption = title === types[t.type] ? '' : title;
  const name = [event, caption].filter(Boolean).join(' · ');
  const includesId = name === String(t.id) || name.endsWith(' · ' + t.id);
  const description = [source, name, includesId ? undefined : t.id].filter(Boolean).join(' · ');
  return { source, name, original, description };
}

type Item = {
  row: Row;
  checked: boolean;
  favorite: boolean;
  current: boolean;
  playing: boolean;
  recent: boolean;
  version: string;
  actions: RowActions;
};

const LibraryRow = memo(function LibraryRow({
  row,
  checked,
  favorite,
  current,
  playing,
  recent,
  version,
  actions,
}: Item) {
  const ref = useRef<HTMLDivElement>(null);
  const { t, index } = row;
  const { source, name, original, description } = rowLabels(t);
  const action = favorite ? '取消收藏' : '加入收藏';
  useLayoutEffect(() => {
    if (current) return followPlayback(ref.current!, t.key);
  }, [current, t.key]);
  return (
    <div
      className={current ? 'favorite-row current' : 'favorite-row'}
      ref={ref}
      onContextMenu={(event) => {
        if (!t.issue) actions.menu(event, row, checked, (next = !checked) => actions.check(row, next));
      }}
    >
      <input
        type="checkbox"
        data-choose={index}
        aria-label={'勾选 ' + description}
        checked={checked}
        disabled={!!t.issue}
        onChange={(e) => actions.check(row, e.target.checked)}
      />
      <button
        className="favorite-play"
        data-play={index}
        aria-label={(playing ? '暂停 ' : '试听 ') + description}
        disabled={!!t.issue}
        onClick={() => actions.play(row, true)}
      >
        <span aria-hidden="true" className="favorite-icon">
          <Icon name={playing ? 'pause' : 'play'} size={14} />
        </span>
        <span className="saved-sound">
          <span className="event-kind">{types[t.type] || '音频'}</span>
          <small>ID {t.id}</small>
        </span>
        <span className="saved-event">
          <b>{name}</b>
          {original && <small title={original}>{original}</small>}
        </span>
        <span className="saved-source" title={t.context || source}>
          {source}
          <small>{version}</small>
          {recent && (
            <small>
              {t.saved_at ? new Date(t.saved_at).toLocaleString('zh-CN', { hour12: false }) : '旧记录 · 时间未知'}
            </small>
          )}
          {!t.scope.library && <small>尚未入库</small>}
        </span>
      </button>
      <button
        data-forget={index}
        aria-pressed={favorite}
        data-tip={action}
        aria-label={action + ' ' + description}
        onClick={() => actions.toggle(t)}
      >
        <Icon name="heart" filled={favorite} />
      </button>
    </div>
  );
});

function Empty({ empty, actions }: Table) {
  if (empty === 'error') return null;
  if (empty === 'starred') return <p className="empty">点声音列表或播放器上的爱心，收藏想留用的声音。</p>;
  if (empty === 'library')
    return (
      <div className="empty">
        <b>这里还没有保存的声音</b>
        <p>
          收藏或导出后，可以在这里找回原件。
          <br />
          想保留整套声音，在批量处理中选择“保存到媒体库”。
        </p>
      </div>
    );
  return (
    <p className="empty">
      {empty === 'missing' ? '当前范围尚未保存这个对象的声音' : '没有匹配的声音'}{' '}
      <button className="btn btn-sec btn-xs" data-reset="" onClick={actions.reset}>
        清除筛选
      </button>
    </p>
  );
}

function SelectionTools({
  actions,
  enabled,
  selectedHere,
  selectedTotal,
  loading,
  selecting,
  pages,
  count,
}: Table) {
  const all = useRef<HTMLInputElement>(null);
  const checked = !!selectedHere && selectedHere === enabled;
  const hidden = selectedTotal - selectedHere;
  useLayoutEffect(() => {
    all.current!.indeterminate = selectedHere > 0 && !checked;
  }, [selectedHere, checked]);
  return (
    <div className="favorite-tools line">
      <label className="line">
        <input
          id="favorite-all"
          type="checkbox"
          ref={all}
          disabled={loading || !enabled}
          checked={checked}
          onChange={(e) => actions.selectPage(e.target.checked)}
        />
        <span id="library-all-label">{pages > 1 ? '全选本页' : '全选结果'}</span>
      </label>
      <button
        id="library-select-all"
        className="btn btn-ghost btn-xs"
        hidden={loading || pages <= 1}
        disabled={selecting}
        onClick={actions.selectResults}
      >
        {selecting ? '正在选择…' : '选择全部结果'}
      </button>
      <span id="favorite-count" className="muted" role="status">
        {count}
      </span>
      <span
        id="favorite-selected"
        className="muted"
        aria-live="polite"
        title={hidden ? hidden.toLocaleString() + ' 条未在本页显示' : ''}
      >
        {selectedTotal ? '已选 ' + selectedTotal.toLocaleString() + ' 条' : ''}
      </span>
      <button
        id="favorite-clear"
        className="btn btn-ghost btn-xs"
        disabled={!selectedTotal}
        onClick={actions.clear}
      >
        清空选择
      </button>
      <button id="library-refresh" className="btn btn-ghost btn-xs" onClick={actions.refresh}>
        刷新
      </button>
      <ExportButton
        id="favorite-export"
        className="btn btn-primary btn-sm"
        count={selectedTotal}
        onClick={actions.deliver}
      >
        导出所选…
      </ExportButton>
    </div>
  );
}

export function LibraryRows(props: Table) {
  const {
    rows,
    selected,
    starred,
    current,
    playing,
    recent,
    loading,
    message,
    page,
    pages,
    actions,
    directory,
    reveal,
  } = props;
  const list = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => overlayScroll(list.current!), []);
  useLayoutEffect(() => {
    revealChange(list.current);
  }, [directory]);
  useLayoutEffect(() => {
    if (!reveal) return;
    if (reveal.index < 0) list.current!.scrollTop = 0;
    else {
      const row = list.current!.children[reveal.index];
      if (!row) return;
      row.scrollIntoView({ block: 'nearest' });
      return reveal.highlight?.(row);
    }
  }, [reveal]);
  return (
    <>
      <div id="library-warning" className="warning" role="status" hidden={!message}>
        {message}
      </div>
      <SelectionTools {...props} />
      <div id="favorite-list" ref={list} aria-busy={loading || undefined}>
        {rows.map((row) => {
          const { t } = row;
          return (
            <LibraryRow
              key={t.key}
              row={row}
              current={current === t.key}
              playing={current === t.key && playing}
              actions={actions}
              recent={recent}
              version={versionLabel(t.version || t.context) || t.scope.locale || ''}
              checked={selected.has(t.key)}
              favorite={starred.has(t.key)}
            />
          );
        })}
        {!rows.length && !loading && <Empty {...props} />}
      </div>
      <div id="library-pagination" className="line" hidden={loading || pages <= 1}>
        <button
          id="library-prev"
          className="btn btn-sec btn-xs"
          disabled={page === 0}
          onClick={() => actions.turnPage(-1)}
        >
          上一页
        </button>
        <span id="library-page" className="muted">
          第 {page + 1} / {pages} 页
        </span>
        <button
          id="library-next"
          className="btn btn-sec btn-xs"
          disabled={page + 1 >= pages}
          onClick={() => actions.turnPage(1)}
        >
          下一页
        </button>
      </div>
    </>
  );
}
