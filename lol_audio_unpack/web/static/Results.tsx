import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { useVirtualizer } from '@tanstack/react-virtual';
import { Button } from 'react-aria-components';
import { AnimatePresence, motion, useReducedMotion } from 'motion/react';
import { ListTree, Pin, PinOff, X, Play, Pause, Heart } from 'lucide-react';
import { followPlayback } from './player.js';
import { basename, describeEvent, size, types } from './catalog.js';
import { overlayScroll, revealChange } from './interaction.js';
import { choice } from './sound-selection.js';
import './sound-list.css';

type Track = {
  type: keyof typeof types;
  id: number;
  key: string;
  choice?: string;
  position?: string;
  fragment?: boolean;
  title?: string;
  lobby?: boolean;
  source: string;
  bytes: number;
  issue?: string;
  multiple?: boolean;
  skins?: number[];
  ordinary?: boolean;
  mode?: string;
  inherited?: boolean;
  base?: boolean;
};
type EventInfo = {
  tracks: Track[];
  group: string;
  tag: string;
  label: string;
  category: string;
  name: string;
  control_only?: boolean;
  skins?: number[];
};
type Group = {
  e?: EventInfo;
  section?: { group: string; tag: string };
  heading?: string;
  detail?: string;
  list: Track[];
  start: number;
};
type Row = { t: Track; e?: EventInfo; index: number };
type Props = {
  list: Group[];
  rows: Row[];
  review: boolean;
  offset: number;
  selected?: Row;
  playing?: string;
  chosen: Map<string, unknown>;
  multi: boolean;
  hideBase: boolean;
  dense: boolean;
  parameters: { observe: (node: HTMLElement, track: Track) => void; unobserve: (node: HTMLElement) => void };
  label: (row: Row, index: number) => string;
  isFavorite: (track: Track) => boolean;
  eventLabel: (tracks: Track[]) => string;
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

function Sound({ row, offset, view }: { row: Row; offset: number; view: Props }) {
  const ref = useRef<HTMLDivElement>(null);
  const { t, index } = row,
    { parameters } = view;
  useLayoutEffect(() => {
    const el = ref.current!;
    parameters.observe(el, t);
    return () => parameters.unobserve(el);
  }, [parameters, t, row]);
  const active = view.selected?.index === index;
  const activeKey = active ? view.selected?.t.key : undefined;
  const playing = active && view.playing === activeKey;
  useLayoutEffect(() => {
    if (activeKey) return followPlayback(ref.current!, activeKey);
  }, [activeKey]);
  // 搜索和共享过滤都会改变可见行号，声音序号始终来自事件原始关联。
  const ordinal = row.e ? row.e.tracks.indexOf(t) : offset;
  const title = view.label(row, ordinal);
  const liked = view.isFavorite(t);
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
        checked={view.chosen.has(choice(t))}
        disabled={!!t.issue}
        readOnly
      />
      <button className="play-btn" aria-label={(playing ? '暂停 ' : '试听 ') + title} disabled={!!t.issue}>
        {playing ? <Pause size={12} fill="currentColor" /> : <Play size={12} fill="currentColor" />}
      </button>
      <button
        className="quick-favorite"
        data-action="favorite"
        aria-pressed={liked}
        disabled={!!t.issue}
        aria-label={(liked ? '取消收藏 ' : '收藏 ') + title}
        data-tip={liked ? '取消收藏' : '加入收藏'}
      >
        <Heart size={15} fill={liked ? 'currentColor' : 'none'} />
      </button>
      <b title={title}>{caption}</b>
      <small className="row-source" title={info}>
        {info}
      </small>
      <small className="media-number">
        {t.lobby ? '英雄 ' : ''}
        {t.id}
      </small>
      {t.issue ? <span className="error">{t.issue}</span> : <span data-duration="">…</span>}
      {view.review ? (
        <button
          className="btn btn-ghost btn-xs"
          data-action="remove-choice"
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

let scrollToRow: ((i: number) => void) | undefined;
export function reveal(index: number) {
  scrollToRow?.(index);
}
type Empty = { message: string; reveal: boolean };
function EmptyResults({ message, reveal }: Empty) {
  return (
    <div className="empty">
      {message}
      {reveal && (
        <div>
          <button className="btn btn-sec btn-sm" data-action="reveal">
            显示共享声音
          </button>
        </div>
      )}
    </div>
  );
}

function Results(view: Props) {
  const { entries, anchors, positions } = useMemo(
    () => structure(view.list, view.rows),
    [view.list, view.rows],
  );
  const scroll = useRef<HTMLDivElement>(null);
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
    scrollToRow = (i) => {
      if (positions[i] != null) virtual.scrollToIndex(positions[i], { align: 'auto' });
    };
    return () => {
      scrollToRow = undefined;
    };
  }, [virtual, positions, view.offset]);
  useLayoutEffect(() => {
    if (density.current === view.dense) return;
    density.current = view.dense;
    // 虚拟列表只测最终行高。对仍在视口里的行播放位置过渡，避免反复测量中间帧。
    const box = scroll.current!;
    // 样式已经切换，末行可能溢出原有占位高度。以更新前的虚拟总高判断是否到底。
    const atEnd = box.scrollTop > 0 && virtual.getTotalSize() - box.clientHeight - box.scrollTop <= 1;
    const first = virtual.range?.startIndex;
    const lines = () => Array.from(box.querySelectorAll<HTMLElement>('.virtual-line'));
    const before = new Map(
      reduce ? [] : lines().map((el) => [el.dataset.index, el.getBoundingClientRect().top]),
    );
    virtual.measure();
    if (first == null) return;
    const align = () => {
      if (atEnd) virtual.scrollToIndex(entries.length - 1, { align: 'end' });
      else virtual.scrollToIndex(first, { align: 'start' });
    };
    align();
    const frame = requestAnimationFrame(() => {
      // 展开行高时，浏览器在新总高度提交前会把滚动位置限制在旧底部。
      if (atEnd) align();
      if (reduce) return;
      const offsets = lines().map((el) => {
        const old = before.get(el.dataset.index);
        return { el, dy: old === undefined ? 0 : old - el.getBoundingClientRect().top };
      });
      for (const { el, dy } of offsets) {
        if (!dy) continue;
        el.animate(
          [
            { translate: '0 ' + dy + 'px', opacity: 0.7 },
            { translate: 'none', opacity: 1 },
          ],
          { duration: 170, easing: 'ease-out' },
        );
      }
    });
    return () => cancelAnimationFrame(frame);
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
                  <Sound {...entry} view={view} />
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
                  {head.list.some((t) => !t.issue) ? (
                    <button
                      className="btn btn-ghost btn-xs event-select"
                      data-event={index}
                      data-tip="勾选或移除此组内可用的声音"
                    >
                      {view.eventLabel(head.list)}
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
              <Button
                className="toc-toggle"
                aria-label="声音目录"
                aria-expanded={open}
                onPress={() => show(true)}
              >
                <ListTree size={16} />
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
                      {dock ? <PinOff size={15} /> : <Pin size={15} />}
                    </Button>
                    <Button aria-label="关闭目录" onPress={close}>
                      <X size={16} />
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
  root.render(view.list.length ? <Results {...view} /> : <EmptyResults {...empty} />);
}
