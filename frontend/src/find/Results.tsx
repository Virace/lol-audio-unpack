import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { useVirtualizer } from '@tanstack/react-virtual';
import { Button } from 'react-aria-components';
import { AnimatePresence, motion, useReducedMotion } from 'motion/react';
import { Icon } from '../shared/Icon';
import { t as tr, useLanguage } from '../shared/i18n';
import { label } from '../shared/labels';
import { SoundRow, type SoundView } from './SoundRow';
import { GroupHeading } from './GroupHeading';
import { overlayScroll, revealChange, type SoundHighlight } from '../shared/interaction';

import type { Track, Row, Group, EventInfo } from '../shared/track-types';
import { animateDensity, measureLines } from './row-density';

type Props = SoundView & {
  list: Group[];
  rows: Row[];
  offset: number;
  dense: boolean;
  onGroup: (tracks: Track[], event?: EventInfo) => void;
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

let scrollToRow: ((i: number, highlight?: SoundHighlight) => void) | undefined;
export function reveal(index: number, highlight?: SoundHighlight) {
  scrollToRow?.(index, highlight);
}
type Empty = { message: () => string; reveal: boolean };
function EmptyResults({ message, reveal, onReveal }: Empty & Pick<Props, 'onReveal'>) {
  useLanguage();
  return (
    <div className="empty">
      {message()}
      {reveal && (
        <div>
          <button className="btn btn-sec btn-sm" data-action="reveal" onClick={onReveal}>
            {tr('显示共享声音', 'Show shared audio')}
          </button>
        </div>
      )}
    </div>
  );
}

function Results(view: Props) {
  useLanguage();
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
      <div ref={scroll} className="sound-scroll" role="region" aria-label={tr('声音列表', 'Sound list')}>
        <div className="virtual-space" style={{ height: virtual.getTotalSize() }}>
          {virtual.getVirtualItems().map((v) => {
            const entry = entries[v.index];
            const style = { transform: 'translateY(' + v.start + 'px)' };
            return (
              <div
                className="virtual-line"
                key={v.key}
                style={style}
                ref={virtual.measureElement}
                data-index={v.index}
              >
                {'row' in entry ? (
                  <SoundRow
                    {...entry}
                    view={view}
                    highlight={target?.row === entry.row ? target.highlight : undefined}
                  />
                ) : (
                  <GroupHeading {...entry} view={view} />
                )}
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
                aria-label={tr('声音目录', 'Sound index')}
                aria-expanded={open}
                onPress={() => show(true)}
              >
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
                    <b>{tr('声音目录', 'Index')}</b>
                    <Button
                      aria-label={dock ? tr('取消固定', 'Unpin index') : tr('固定目录', 'Pin index')}
                      onPress={() => {
                        show(true);
                        pin(!pinned);
                      }}
                    >
                      <Icon name={dock ? 'unpin' : 'pin'} />
                    </Button>
                    <Button aria-label={tr('关闭目录', 'Close index')} onPress={close}>
                      <Icon name="close" />
                    </Button>
                  </div>
                  {anchors.map((a, i) => (
                    <div key={a.at}>
                      {a.group !== anchors[i - 1]?.group && <strong>{label(a.group)}</strong>}
                      <Button
                        className={a === active ? 'here' : ''}
                        onPress={() => {
                          virtual.scrollToIndex(a.at, { align: 'start' });
                          revealChange(scroll.current);
                          show(false);
                        }}
                      >
                        {label(a.tag)}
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
