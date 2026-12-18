import { Icon } from '../shared/Icon';
import { useEffect, useMemo, useLayoutEffect, useRef, useState, memo } from 'react';
import { createRoot } from 'react-dom/client';
import { Portrait } from '../shared/Portrait';
import { Segments } from '../shared/Segments';
import { initials } from '../shared/initials';
import { entryMatcher } from '../shared/hero-search';
import { overlayScroll, revealChange } from '../shared/interaction';
import { showLocationSearch } from './Locate';
import type { TrackScope } from '../shared/track-types';

const sections = { champion: '英雄', classic: '经典', map: '地图', item: '装备' };
type Section = keyof typeof sections;
export type CatalogEntry = {
  id: string;
  name: string;
  group: Section;
  number?: number;
  title?: string;
  unavailable?: boolean;
  english?: string;
  icon?: string | boolean;
  special?: string;
  events?: string[];
  hint?: boolean;
  positions?: number;
  prime_alias?: string;
};
export function section(entry: CatalogEntry) {
  return entry.special ? 'classic' : entry.group;
}
export function entrySubtitle(entry: CatalogEntry) {
  if (entry.group === 'map') return ['Map ' + entry.number, entry.title].filter(Boolean).join(' · ');
  if (entry.group === 'item') return entry.title;
  return entry.name === entry.id ? '' : entry.id;
}

type Equipment = { items: unknown[]; hints: unknown[]; matched: number; total: number };
type Props = {
  entries: CatalogEntry[];
  entry: CatalogEntry;
  recent: CatalogEntry[];
  showRecent: boolean;
  showHints: boolean;
  equipment?: Equipment | null;
  query: string;
  reveal: number;
  onQuery(text: string): void;
  onChoose(entry: CatalogEntry, reveal?: boolean, skin?: number, media?: string): void;
  onHints(hints: boolean): void;
  entryScope(entry: CatalogEntry): TrackScope;
};

const letters: Record<string, string> = initials;
const letter = (e: CatalogEntry) => (letters[e.prime_alias || e.id] || e.prime_alias || e.id)[0].toUpperCase();
function groupedEntries(entries: CatalogEntry[], category: Section, q: string, hints: boolean) {
  const matches = entryMatcher(q);
  const pool = entries.filter((e) => section(e) === category && (!e.events || e.hint === hints) && matches(e));
  const heroes = category === 'champion' || category === 'classic';
  if (heroes) pool.sort((a, b) => letter(a).localeCompare(letter(b)) || a.name.localeCompare(b.name, 'zh-CN'));
  const groups = new Map<string, CatalogEntry[]>();
  if (heroes && !q)
    for (const entry of pool) {
      const key = letter(entry);
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key)!.push(entry);
    }
  return { pool, groups };
}

function Alphabet({ box, keys }: { box: React.RefObject<HTMLDivElement | null>; keys: string[] }) {
  const rail = useRef<HTMLElement>(null);
  const [index, mark] = useState(0);
  const [near, setNear] = useState(false);
  // 目录排在列表前面，必须等两个兄弟节点都挂载后才能绑定滚动监听。
  useEffect(() => {
    if (keys.length < 2) return;
    const nav = rail.current!;
    const roster = box.current!;
    const wrap = roster.parentElement!;
    function move(e: PointerEvent) {
      if (e.pointerType !== 'touch') setNear(wrap.getBoundingClientRect().right - e.clientX < 50);
    }
    function leave() {
      setNear(false);
    }
    function wheel(e: WheelEvent) {
      if (e.ctrlKey || nav.scrollHeight > nav.clientHeight) return;
      roster.scrollTop += e.deltaY;
      e.preventDefault();
    }
    function sync() {
      if (!roster.clientHeight) return;
      let current = roster.children.length - 1;
      // 末组不足一屏时停在自然底部。其他组按容器定位，避开吸顶标题的偏移。
      if (!roster.scrollTop || roster.scrollTop + roster.clientHeight < roster.scrollHeight - 1) {
        while (current > 0 && (roster.children[current] as HTMLElement).offsetTop > roster.scrollTop + 1)
          current--;
      }
      mark(current);
    }
    sync();
    const resize = new ResizeObserver(sync);
    resize.observe(roster);
    roster.addEventListener('scroll', sync, { passive: true });
    wrap.addEventListener('pointermove', move);
    wrap.addEventListener('pointerleave', leave);
    nav.addEventListener('wheel', wheel, { passive: false });
    return () => {
      resize.disconnect();
      roster.removeEventListener('scroll', sync);
      wrap.removeEventListener('pointermove', move);
      wrap.removeEventListener('pointerleave', leave);
      nav.removeEventListener('wheel', wheel);
    };
  }, [box, keys]);
  useLayoutEffect(() => {
    const nav = rail.current!;
    const button = nav.children[index] as HTMLElement;
    if (button && !nav.contains(document.activeElement) && nav.scrollHeight > nav.clientHeight)
      nav.scrollTop = button.offsetTop - (nav.clientHeight - button.offsetHeight) / 2;
  }, [index, keys]);
  function jump(i: number) {
    const roster = box.current!;
    const group = roster.children[i] as HTMLElement;
    roster.scrollTop = group.offsetTop;
    revealChange(roster);
    if (!matchMedia('(prefers-reduced-motion: reduce)').matches)
      group.firstElementChild?.animate(
        [{ backgroundColor: 'var(--active-bg)' }, { backgroundColor: 'transparent' }],
        { duration: 420, easing: 'ease-out' },
      );
  }
  return (
    <nav
      className={'az-rail' + (near ? ' near' : '')}
      id="alphabet"
      aria-label="按首字母定位"
      ref={rail}
      hidden={keys.length < 2}
    >
      {keys.map((key, i) => (
        <button
          key={key}
          className="az-btn"
          tabIndex={i === index ? 0 : -1}
          data-letter={key}
          aria-current={i === index ? 'location' : undefined}
          onKeyDown={(event) => {
            const next: Record<string, number> = {
              ArrowUp: i - 1,
              ArrowDown: i + 1,
              Home: 0,
              End: keys.length - 1,
            };
            if (!Object.hasOwn(next, event.key)) return;
            event.stopPropagation();
            event.preventDefault();
            (rail.current!.children[next[event.key]] as HTMLElement | undefined)?.focus();
          }}
          onClick={() => jump(i)}
        >
          {key}
        </button>
      ))}
    </nav>
  );
}

const RosterItem = memo(function RosterItem({
  entry,
  active,
  onChoose,
}: {
  entry: CatalogEntry;
  active: boolean;
  onChoose: Props['onChoose'];
}) {
  return (
    <button
      className={'roster-item' + (active ? ' active' : '')}
      data-entry={entry.id}
      onClick={() => onChoose(entry)}
    >
      <span className="roster-main">
        <Portrait entry={entry} />
        <span className="entry-name">
          {entry.name}
          <small>{entrySubtitle(entry)}</small>
        </span>
      </span>
      <span className="muted">
        {entry.group === 'champion' ? entry.title : entry.positions ? entry.positions + ' 条' : ''}
      </span>
    </button>
  );
});

function Roster({
  entries,
  entry,
  recent,
  showRecent,
  showHints,
  equipment,
  query,
  reveal,
  onQuery,
  onChoose,
  onHints,
  entryScope,
}: Props) {
  const category = section(entry);
  const q = query.toLowerCase().trim();
  const items = category === 'item';
  const canLocate = !items && /^\d+$/.test(q) && Number(q) <= 4294967295;
  const { pool, groups } = useMemo(
    () => groupedEntries(entries, category, q, showHints),
    [entries, category, q, showHints],
  );
  const keys = useMemo(() => [...groups.keys()], [groups]);
  const box = useRef<HTMLDivElement>(null);
  const strip = useRef<HTMLDivElement>(null);
  const prevCategory = useRef(category);
  useLayoutEffect(() => overlayScroll(box.current!), []);
  useLayoutEffect(() => {
    strip.current!.scrollLeft = 0;
  }, [recent]);
  useLayoutEffect(() => {
    if (prevCategory.current !== category) {
      prevCategory.current = category;
      revealChange(box.current);
    }
    box.current!.scrollTop = 0;
  }, [category, q, showHints]);
  useLayoutEffect(() => {
    box.current?.querySelector('.roster-item.active')?.scrollIntoView({ block: 'nearest' });
  }, [reveal]);

  const categories = Object.entries(sections).flatMap(([key, label]): [string, string][] => {
    const count = entries.filter((item) => section(item) === key).length;
    if (!count) return [];
    return [[key, label + (key === 'item' ? (equipment ? ' ' + equipment.items.length : '') : ' ' + count)]];
  });
  const item = (e: CatalogEntry) => (
    <RosterItem key={e.id} entry={e} active={e.id === entry.id} onChoose={onChoose} />
  );
  const results = groups.size ? (
    [...groups].map(([key, members]) => (
      <section key={key} className="letter-group">
        <div className="letter-hd" id={'letter-' + key}>
          {key}
        </div>
        {members.map(item)}
      </section>
    ))
  ) : pool.length ? (
    pool.map(item)
  ) : (
    <p className="empty">当前分类没有匹配对象</p>
  );
  const locate = () =>
    showLocationSearch(
      Number(q),
      entries.filter((e) => e.group !== 'item'),
      entry,
      entryScope,
      onChoose,
    );
  return (
    <>
      <div className="cat-tabs" id="categories">
        <Segments
          options={categories}
          value={category}
          attribute="cat"
          className="cat-tab"
          onChange={(key) => onChoose(key === category ? entry : entries.find((e) => section(e) === key)!)}
        />
      </div>
      <div className="left-search-box">
        <input
          className="input"
          id="roster-search"
          type="search"
          aria-label="搜索目录"
          placeholder={items ? '搜装备名称、英文名或装备 ID' : '搜名称、外号、拼音或媒体 ID'}
          value={query}
          onChange={(event) => onQuery(event.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && canLocate) locate();
          }}
        />
        <button className="id-hit" id="locate" hidden={!canLocate} onClick={locate}>
          在此来源查找 ID {q} <Icon name="forward" size={14} />
        </button>
        <div ref={strip} id="recent" className="recent-strip" hidden={!showRecent}>
          {showRecent && (
            <>
              <span className="muted">最近</span>
              {recent.map((e) => (
                <button
                  key={e.id}
                  className={'recent-pill' + (e.id === entry.id ? ' active' : '')}
                  data-entry={e.id}
                  onClick={() => onChoose(e, true)}
                >
                  <Portrait entry={e} size={16} /> {e.name}
                </button>
              ))}
            </>
          )}
        </div>
      </div>
      <div className="roster-wrap">
        <Alphabet box={box} keys={keys} />
        <div id="roster" ref={box} className="roster-scroll">
          {items && equipment ? (
            <>
              <div className="roster-note">
                <div className="seg" hidden={!equipment.hints.length}>
                  <Segments
                    options={[
                      ['known', '已匹配 ' + equipment.items.length],
                      ['hint', '编号线索 ' + equipment.hints.length],
                    ]}
                    value={showHints ? 'hint' : 'known'}
                    attribute="items"
                    onChange={(key) => onHints(key === 'hint')}
                  />
                </div>
                <div>
                  {showHints
                    ? '事件名以装备编号开头，可能沿用旧版名称。请核对原始事件。'
                    : '按编号或完整名称匹配 ' + equipment.matched + ' / ' + equipment.total + ' 条有媒体的事件'}
                </div>
              </div>
              <div>{results}</div>
            </>
          ) : (
            results
          )}
        </div>
      </div>
    </>
  );
}
const root = createRoot(document.querySelector('#find .col-left')!);
export function renderRoster(props: Props) {
  root.render(<Roster {...props} />);
}
