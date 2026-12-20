import { useLayoutEffect, useRef } from 'react';
import { Icon } from '../shared/Icon';
import { t as tr } from '../shared/i18n';
import { label } from '../shared/labels';
import type { SoundHighlight } from '../shared/interaction';
import type { Row, Track } from '../shared/track-types';
import { errorWithId } from '../shared/http';
import { followPlayback } from '../player/player';
import { basename, size } from './catalog';
import { choice } from './sound-selection';
import { TrackDuration } from './AudioInfo';

export type SoundView = {
  review: boolean;
  selected?: Row;
  playing?: string;
  chosen: ReadonlySet<string>;
  multi: boolean;
  hideBase: boolean;
  parameters: { observe: (node: HTMLElement, track: Track) => void; unobserve: (node: HTMLElement) => void };
  label: (row: Row, index: number) => string;
  isFavorite: (track: Track) => boolean;
  onChoose: (row: Row) => void;
  onFavorite: (row: Row) => void;
  onPlay: (row: Row) => void;
  onMenu: (event: React.MouseEvent<HTMLElement>, row: Row, checked: boolean) => void;
};

type SoundProps = { row: Row; offset: number; view: SoundView; highlight?: SoundHighlight };

export function SoundRow({ row, offset, view, highlight }: SoundProps) {
  const ref = useRef<HTMLDivElement>(null);
  const { t, index } = row,
    { parameters } = view;
  useLayoutEffect(() => {
    const el = ref.current!;
    parameters.observe(el, t);
    return () => parameters.unobserve(el);
  }, [parameters, t, row]);
  const active = view.selected?.index === index;
  useLayoutEffect(() => {
    if (active) return highlight?.(ref.current!);
  }, [active, highlight]);
  const activeKey = active ? view.selected?.t.key : undefined;
  const playing = active && view.playing === activeKey;
  useLayoutEffect(() => {
    if (activeKey) return followPlayback(ref.current!, activeKey);
  }, [activeKey]);
  // 搜索和共享过滤都会改变可见行号，声音序号始终来自事件原始关联。
  const ordinal = row.e ? row.e.tracks.indexOf(t) : offset;
  const title = view.label(row, ordinal);
  const liked = view.isFavorite(t);
  const checked = view.chosen.has(choice(t));
  const caption =
    row.e && !t.lobby ? label(t.type || 'sound') + ' ' + String(ordinal + 1).padStart(2, '0') : title;
  const info = [
    t.fragment ? tr('预加载片段', 'Preloaded clip') : '',
    t.multiple && !t.lobby ? basename(t.source) : '',
    t.mode ? label(t.mode) : t.inherited || t.ordinary || (t.base && view.hideBase) ? tr('共用', 'Shared') : '',
    view.multi && t.skins?.length
      ? tr('皮肤 ', t.skins.length === 1 ? 'Skin ' : 'Skins ') + t.skins.join(tr('、', ', '))
      : '',
  ]
    .filter(Boolean)
    .join(' · ');
  return (
    <div
      ref={ref}
      data-sound={index}
      onClick={() => {
        if (!t.issue) view.onPlay(row);
      }}
      onContextMenu={(event) => view.onMenu(event, row, checked)}
      className={[
        'sound-row',
        active ? 'selected' : '',
        playing ? 'playing' : '',
        t.issue ? 'missing-row' : '',
      ].join(' ')}
    >
      <input
        type="checkbox"
        aria-label={(view.review ? tr('移除 ', 'Remove ') : tr('勾选 ', 'Select ')) + title}
        checked={checked}
        disabled={!!t.issue}
        onClick={(event) => event.stopPropagation()}
        onChange={() => view.onChoose(row)}
      />
      <button
        className="play-btn"
        aria-label={(playing ? tr('暂停 ', 'Pause ') : tr('试听 ', 'Play ')) + title}
        disabled={!!t.issue}
      >
        <Icon name={playing ? 'pause' : 'play'} size={14} />
      </button>
      <button
        className="quick-favorite"
        data-action="favorite"
        onClick={(event) => {
          event.stopPropagation();
          view.onFavorite(row);
        }}
        aria-pressed={liked}
        disabled={!!t.issue}
        aria-label={
          liked
            ? tr('取消收藏 ' + title, 'Remove ' + title + ' from favorites')
            : tr('收藏 ' + title, 'Add ' + title + ' to favorites')
        }
        data-tip={liked ? tr('取消收藏', 'Remove from favorites') : tr('加入收藏', 'Add to favorites')}
      >
        <Icon name="heart" size={16} filled={liked} />
      </button>
      <b title={title}>{caption}</b>
      <small className="row-source" title={info}>
        {info}
      </small>
      <small className="media-number">
        {t.lobby ? tr('英雄 ', 'Champion ') : ''}
        {t.id}
      </small>
      {t.issue ? (
        <span className="error">{t.issue_detail ? errorWithId(t.issue_detail) : t.issue}</span>
      ) : (
        <TrackDuration track={t} />
      )}
      {view.review ? (
        <button
          className="btn btn-ghost btn-xs"
          data-action="remove-choice"
          disabled={!!t.issue}
          onClick={(event) => {
            event.stopPropagation();
            view.onChoose(row);
          }}
          aria-label={tr('从清单移除 ' + title, 'Remove ' + title + ' from selection')}
        >
          {tr('移除', 'Remove')}
        </button>
      ) : (
        <small className="file-size">
          {size(t.bytes)} · {t.source.split('.').at(-1)?.toUpperCase()}
        </small>
      )}
    </div>
  );
}
