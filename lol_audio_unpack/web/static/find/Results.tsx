import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { useVirtualizer } from '@tanstack/react-virtual';
import { Button } from 'react-aria-components';
import { AnimatePresence, motion, useReducedMotion } from 'motion/react';
import { Icon } from '../shared/Icon';
import { followPlayback } from '../player/player';
import { basename, describeEvent, size, types } from './catalog';
import { overlayScroll, revealChange, type SoundHighlight } from '../shared/interaction';
import { choice, groupSelection } from './sound-selection';

import type { Track, Row, Group, EventInfo } from '../shared/track-types';
import { TrackDuration } from './AudioInfo';
import { animateDensity, measureLines } from './row-density';

type Props = {
  list: Group[];
  rows: Row[];
  review: boolean;
  offset: number;
  selected?: Row;
  playing?: string;
  chosen: ReadonlySet<string>;
  multi: boolean;
  hideBase: boolean;
  dense: boolean;
  parameters: { observe: (node: HTMLElement, track: Track) => void; unobserve: (node: HTMLElement) => void };
  label: (row: Row, index: number) => string;
  isFavorite: (track: Track) => boolean;
  onChoose: (row: Row) => void;
  onFavorite: (row: Row) => void;
  onPlay: (row: Row) => void;
  onGroup: (tracks: Track[], event?: EventInfo) => void;
  onMenu: (event: React.MouseEvent<HTMLElement>, row: Row, checked: boolean) => void;
  onReveal: () => void;
};
type Entry = { head: Group; index: number } | { row: Row; offset: number };
type Anchor = { group: string; tag: string; at: number; count: number };

function structure(groups: Group[], rows: Row[]) {
  const entries: Entry[] = [],
    anchors: Anchor[] = [],
    positions: number[] = [];
  for (const [index, head] of groups.entries()) {
    if (head.section) {
      const { group, tag } = head.section;
      const last = anchors.at(-1);
      if (last?.group === group && last.tag === tag) last.count++;
      else anchors.push({ group, tag, at: entries.length, count: 1 });
      entries.push({ head, index });
    } else if (head.heading) entries.push({ head, index });
    head.list.forEach((_, offset) => {
      positions[head.start + offset] = entries.length;
      entries.push({ row: rows[head.start + offset], offset });
    });
  }
  return { entries, anchors, positions };
}

type SoundProps = { row: Row; offset: number; view: Props; highlight?: SoundHighlight };

function Sound({ row, offset, view, highlight }: SoundProps) {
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
    row.e && !t.lobby ? (types[t.type] || '声音') + ' ' + String(ordinal + 1).padStart(2, '0') : title;
  const info = [
    t.fragment ? '预加载片段' : '',
    t.multiple && !t.lobby ? basename(t.source) : '',
    t.mode || (t.inherited || t.ordinary || (t.base && view.hideBase) ? '共用' : ''),
    view.multi && t.skins?.length ? '皮肤 ' + t.skins.join('、') : '',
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
        aria-label={(view.review ? '移除 ' : '勾选 ') + (t.title || t.id)}
        checked={checked}
        disabled={!!t.issue}
        onClick={(event) => event.stopPropagation()}
        onChange={() => view.onChoose(row)}
      />
      <button className="play-btn" aria-label={(playing ? '暂停 ' : '试听 ') + title} disabled={!!t.issue}>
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
        aria-label={(liked ? '取消收藏 ' : '收藏 ') + title}
        data-tip={liked ? '取消收藏' : '加入收藏'}
      >
        <Icon name="heart" size={16} filled={liked} />
      </button>
      <b title={title}>{caption}</b>
      <small className="row-source" title={info}>
        {info}
      </small>
      <small className="media-number">
        {t.lobby ? '英雄 ' : ''}
        {t.id}
      </small>
      {t.issue ? <span className="error">{t.issue}</span> : <TrackDuration track={t} />}
      {view.review ? (
        <button
          className="btn btn-ghost btn-xs"
          data-action="remove-choice"
          disabled={!!t.issue}
          onClick={(event) => {
            event.stopPropagation();
            view.onChoose(row);
          }}
          aria-label={'从清单移除 ' + title}
        >
          移除
        </button>
      ) : (
        <small className="file-size">
          {size(t.bytes)} · {t.source.split('.').at(-1)?.toUpperCase()}
        </small>
      )}
    </div>
  );
}

let scrollToRow: ((i: number, highlight?: SoundHighlight) => void) | undefined;
export function reveal(index: number, highlight?: SoundHighlight) {
  scrollToRow?.(index, highlight);
}
type Empty = { message: string; reveal: boolean };
function EmptyResults({ message, reveal, onReveal }: Empty & Pick<Props, 'onReveal'>) {
  return (
    <div className="empty">
      {message}
      {reveal && (
        <div>
          <button className="btn btn-sec btn-sm" data-action="reveal" onClick={onReveal}>
            显示共享声音
          </button>
        </div>
      )}
    </div>
  );
}

function Results(view: Props) {
  const { entries, anchors, positions } = useMemo(() => structure(view.list, view.rows), [view.list, view.rows]);
  const scroll = useRef<HTMLDivElement>(null);
  const [target, setTarget] = useState<{ row: Row; highlight: SoundHighlight }>();
  const [open, show] = useState(false),
    [pinned, pin] = useState(false);
  const panel = useRef<HTMLDivElement>(null);
  const timer = useRef<number | undefined>(undefined);
  const reduce = useReducedMotion();
  const density = useRef(view.dense);
  useLayoutEffect(() => overlayScroll(scroll.current!), []);
  const virtual = useVirtualizer({
    count: entries.length,
    getScrollElement: () => scroll.current,
    // 切页时滚动区和可见行同时改变尺寸，避免在尺寸通知中同步重排列表。
    useAnimationFrameWithResizeObserver: true,
    overscan: 6,
    estimateSize: (i) => ('head' in entries[i] ? 38 : view.dense ? 37 : 46),
  });
  useLayoutEffect(() => {
    virtual.measure();
    virtual.scrollToOffset(view.offset);
    scrollToRow = (i, highlight) => {
      const position = positions[i];
      if (position == null) return;
      virtual.scrollToIndex(position, { align: 'auto' });
      if (highlight) setTarget({ row: view.rows[i], highlight });
    };
    return () => {
      scrollToRow = undefined;
    };
  }, [virtual, positions, view.rows, view.offset]);
  useLayoutEffect(() => {
    if (density.current === view.dense) return;
    density.current = view.dense;
    const box = scroll.current!;
    // 样式已经切换，末行可能溢出原有占位高度。以更新前的虚拟总高判断是否到底。
    const atEnd = box.scrollTop > 0 && virtual.getTotalSize() - box.clientHeight - box.scrollTop <= 1;
    const first = virtual.range?.startIndex;
    const before = !reduce && measureLines(box, virtual.getVirtualItems());
    virtual.measure();
    if (first == null) return;
    const align = () => {
      if (atEnd) virtual.scrollToIndex(entries.length - 1, { align: 'end' });
      else virtual.scrollToIndex(first, { align: 'start' });
    };
    align();
    let animations: Animation[] = [];
    const frame = requestAnimationFrame(() => {
      // 展开行高时，浏览器在新总高度提交前会把滚动位置限制在旧底部。
      if (atEnd) align();
      if (before) animations = animateDensity(box, before);
    });
    return () => {
      cancelAnimationFrame(frame);
      for (const animation of animations) animation.cancel();
    };
  }, [view.dense, virtual, entries, reduce]);
  useEffect(() => {
    const close = (e: PointerEvent) => {
      if (!panel.current?.contains(e.target as Node)) show(false);
    };
    document.addEventListener('pointerdown', close);
    return () => {
      clearTimeout(timer.current);
      document.removeEventListener('pointerdown', close);
    };
  }, []);
  const active = anchors.findLast((a) => a.at <= (virtual.range?.startIndex ?? 0));
  const hasDirectory = anchors.length > 1;
  const dock = pinned && hasDirectory;
  useEffect(() => {
    if (!hasDirectory) {
      clearTimeout(timer.current);
      show(false);
    }
  }, [hasDirectory]);
  const close = () => {
    show(false);
    pin(false);
  };
  return (
    <div className="result-layout">
      <div ref={scroll} className="sound-scroll" role="region" aria-label="声音列表">
        <div className="virtual-space" style={{ height: virtual.getTotalSize() }}>
          {virtual.getVirtualItems().map((v) => {
            const entry = entries[v.index];
            const style = { transform: 'translateY(' + v.start + 'px)' };
            if ('row' in entry)
              return (
                <div
                  className="virtual-line"
                  key={v.key}
                  style={style}
                  ref={virtual.measureElement}
                  data-index={v.index}
                >
                  <Sound
                    {...entry}
                    view={view}
                    highlight={target?.row === entry.row ? target.highlight : undefined}
                  />
                </div>
              );
            const { head, index } = entry;
            if (!head.section)
              return (
                <div
                  className="virtual-line"
                  style={style}
                  key={v.key}
                  ref={virtual.measureElement}
                  data-index={v.index}
                >
                  <div className="event-head">
                    <b title={head.heading}>{head.heading}</b>
                    <span className="mono" title={head.detail}>
                      {head.detail}
                    </span>
                    <small>{head.list.length} 条</small>
                  </div>
                </div>
              );
            const { e, section } = head;
            const note = e ? describeEvent(e) : '';
            // 只省去紧邻标签的同名首段，播放器、检索和收藏仍使用完整标题。
            const label = e ? e.label || e.category : section.tag;
            const tag = e ? e.tag : section.group;
            const [first, ...rest] = label.split(' · ');
            const repeated = first === tag;
            const heading = repeated ? rest.join(' · ') : label;
            const { selected, total } = groupSelection(head.list, view.chosen);
            return (
              <div
                className="virtual-line"
                style={style}
                key={v.key}
                ref={virtual.measureElement}
                data-index={v.index}
              >
                <div className="event-head">
                  <span className={repeated ? 'event-kind' : 'event-kind extra'}>{tag}</span>
                  {heading && <b title={label}>{heading}</b>}
                  <span className="mono" title={e?.name}>
                    {e?.name}
                  </span>
                  {view.multi && e?.skins?.length ? (
                    <small title={e.skins.join('、')}>
                      皮肤 {e.skins.slice(0, 3).join('、')}
                      {e.skins.length > 3 ? ' 等 ' + e.skins.length + ' 款' : ''}
                    </small>
                  ) : null}
                  {total ? (
                    <button
                      className="btn btn-ghost btn-xs event-select"
                      data-event={index}
                      aria-label={`${selected === total ? '移除' : '勾选'}本组 ${total} 条，已选 ${selected} 条`}
                      onClick={() => view.onGroup(head.list, e)}
                      data-tip="勾选或移除此组内可用的声音"
                    >
                      {(selected === total || !selected) && <Icon name={selected ? 'check' : 'add'} size={12} />}
                      <span>
                        {selected && selected !== total ? selected + '/' : ''}
                        {total} 条
                      </span>
                    </button>
                  ) : (
                    <small>无媒体</small>
                  )}
                </div>
                {note && <div className="ctrl-note">{note}</div>}
              </div>
            );
          })}
        </div>
      </div>
      <AnimatePresence>
        {hasDirectory && (
          <motion.div
            key="directory"
            className={dock ? 'toc dock' : 'toc'}
            initial={reduce ? false : { opacity: 0, width: 0 }}
            animate={{ opacity: 1, width: dock ? 145 : 23 }}
            exit={{ opacity: 0, width: 0, pointerEvents: 'none' }}
            transition={{ duration: reduce ? 0 : 0.17, ease: 'easeOut' }}
            ref={panel}
            onKeyDown={(e) => {
              if (e.key === 'Escape') close();
            }}
            onMouseEnter={() => {
              clearTimeout(timer.current);
              timer.current = window.setTimeout(() => show(true), 190);
            }}
            onMouseLeave={() => {
              clearTimeout(timer.current);
              timer.current = window.setTimeout(() => show(false), 220);
            }}
          >
            {!dock && (
              <Button className="toc-toggle" aria-label="声音目录" aria-expanded={open} onPress={() => show(true)}>
                <Icon name="tree" />
                {anchors.map((a) => (
                  <span key={a.at} className={a === active ? 'here' : ''} />
                ))}
              </Button>
            )}
            <AnimatePresence>
              {(open || dock) && (
                <motion.div
                  className="toc-body"
                  initial={reduce ? false : { opacity: 0, x: 6 }}
                  animate={{ opacity: 1, x: 0 }}
                  exit={{ opacity: 0 }}
                  transition={{ duration: reduce ? 0 : 0.14 }}
                >
                  <div className="toc-title">
                    <b>声音目录</b>
                    <Button
                      aria-label={dock ? '取消固定' : '固定目录'}
                      onPress={() => {
                        show(true);
                        pin(!pinned);
                      }}
                    >
                      <Icon name={dock ? 'unpin' : 'pin'} />
                    </Button>
                    <Button aria-label="关闭目录" onPress={close}>
                      <Icon name="close" />
                    </Button>
                  </div>
                  {anchors.map((a, i) => (
                    <div key={a.at}>
                      {a.group !== anchors[i - 1]?.group && <strong>{a.group}</strong>}
                      <Button
                        className={a === active ? 'here' : ''}
                        onPress={() => {
                          virtual.scrollToIndex(a.at, { align: 'start' });
                          revealChange(scroll.current);
                          show(false);
                        }}
                      >
                        {a.tag}
                        <small>{a.count}</small>
                      </Button>
                    </div>
                  ))}
                </motion.div>
              )}
            </AnimatePresence>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}
const root = createRoot(document.getElementById('results')!);
export function renderResults(view: Props, empty: Empty) {
  root.render(view.list.length ? <Results {...view} /> : <EmptyResults {...empty} onReveal={view.onReveal} />);
}
