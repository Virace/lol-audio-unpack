import { Icon } from '../shared/Icon';
import { useLayoutEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { types } from '../find/catalog';
import { entryMatcher } from '../shared/hero-search';
import { initials } from '../shared/initials';
import { overlayScroll, revealChange } from '../shared/interaction';
import { Portrait } from '../shared/Portrait';
import { Segments } from '../shared/Segments';
import type { FavoriteGroup } from './favorite-store';
import { editionKey, type Directory, type Entry, type Filters, type Target } from './library-query';

export type Navigation = Directory & {
  filters: Filters;
  entry: Entry | null;
  available: Record<string, string>;
  groups: FavoriteGroup[];
  favoriteLocales: string[];
  favoriteCount: number;
  focus: number;
  update: (patch: Partial<Filters>) => void;
  choose: (id: string, mode?: string) => void;
  storage: () => void;
};

function letter(entry: Entry) {
  if (entry.group === 'map') return '地图';
  const name = entry.prime_alias || entry.id;
  const spellings: Record<string, string> = initials;
  return (spellings[name] || name)[0].toUpperCase();
}

function groupedTargets(targets: Target[], search: string) {
  const matches = entryMatcher(search.trim());
  const entries = targets
    .filter((t) => matches(t.entry))
    .sort(
      (a, b) => letter(a.entry).localeCompare(letter(b.entry), 'en') || a.label.localeCompare(b.label, 'zh-CN'),
    );
  const groups = new Map<string, Target[]>();
  for (const target of entries) {
    const key = letter(target.entry);
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key)!.push(target);
  }
  return [...groups];
}

const modes: [string, string][] = [
  ['', '全部'],
  ['ordinary', '英雄'],
  ['classic', '经典'],
  ['map', '地图'],
];

export function LibraryDirectory({ filters, targets, focus, favoriteCount, choose, storage }: Navigation) {
  const [search, setSearch] = useState('');
  const [near, setNear] = useState(false);
  const roster = useRef<HTMLDivElement>(null);
  const groups = useMemo(() => groupedTargets(targets, search), [targets, search]);
  const count = targets.reduce((sum, t) => sum + t.count, 0);
  const current = filters.starred ? 'starred' : filters.section;
  useLayoutEffect(() => overlayScroll(roster.current!), []);
  useLayoutEffect(() => {
    if (focus) roster.current?.querySelector('.active')?.scrollIntoView({ block: 'nearest' });
  }, [focus]);

  function select(id: string, mode?: string) {
    if (mode === undefined ? current === id : !filters.starred && filters.mode === mode) return;
    setSearch('');
    if (mode !== undefined) roster.current!.scrollTop = 0;
    choose(id, mode);
  }

  function jump(index: number) {
    const list = roster.current!;
    const target = index
      ? list.querySelectorAll<HTMLElement>('.library-letter')[index - 1]
      : (list.firstElementChild as HTMLElement);
    list.scrollTop = target.offsetTop;
    revealChange(list);
  }

  function item(id: string, name: string, total: number, entry?: Entry) {
    const active = current === id;
    return (
      <button
        key={id}
        className={active ? 'roster-item active' : 'roster-item'}
        data-section={id}
        aria-pressed={active}
        onClick={() => select(id)}
      >
        <span className="roster-main">
          {entry ? (
            <Portrait entry={{ ...entry, offline: true }} />
          ) : (
            <span className="av" aria-hidden="true">
              <Icon name={id === 'starred' ? 'heart' : 'library'} size={17} filled={id === 'starred'} />
            </span>
          )}
          <span className="entry-name">
            {name}
            {entry && (
              <small>{entry.group === 'map' ? 'Map ' + entry.number : entry.prime_alias || entry.id}</small>
            )}
          </span>
        </span>
        <span className="muted" id={id === 'starred' ? 'starred-count' : undefined}>
          {total.toLocaleString()}
        </span>
      </button>
    );
  }

  return (
    <aside className="favorite-directory">
      <div className="cat-tabs" id="library-mode" aria-label="媒体库目录">
        <Segments
          options={modes}
          value={filters.mode}
          onChange={(mode) => select('', mode)}
          attribute="mode"
          className="cat-tab"
        />
      </div>
      <div className="left-search-box">
        <input
          className="input"
          id="library-roster-search"
          type="search"
          placeholder="搜名称、外号、拼音或编号"
          aria-label="搜索库内对象"
          value={search}
          onChange={(e) => {
            setSearch(e.target.value);
            roster.current!.scrollTop = 0;
          }}
        />
      </div>
      <div
        className="roster-wrap"
        onPointerMove={(e) => {
          if (e.pointerType !== 'touch') setNear(e.currentTarget.getBoundingClientRect().right - e.clientX < 50);
        }}
        onPointerLeave={() => setNear(false)}
      >
        <nav
          className={near ? 'az-rail near' : 'az-rail'}
          id="library-alphabet"
          aria-label="收藏和首字母定位"
          hidden={!groups.length}
        >
          {['starred', ...groups.map(([key]) => key)].map((key, i) => (
            <button
              key={key}
              className="az-btn"
              data-jump={i}
              aria-label={'定位' + (i ? key : '我的收藏')}
              onClick={() => jump(i)}
            >
              {!i ? <Icon name="heart" size={13} filled /> : key === '地图' ? <Icon name="map" size={13} /> : key}
            </button>
          ))}
        </nav>
        <div className="roster-scroll" id="favorite-sections" ref={roster}>
          {item('starred', '我的收藏', favoriteCount)}
          {item('', '全部已保存', count)}
          {groups.map(([key, items]) => (
            <div className="library-letter" key={key}>
              <div className="letter-hd">{key}</div>
              {items.map(({ id, entry, count }) => item(id, entry.name, count, entry))}
            </div>
          ))}
          {!groups.length && search.trim() && <p className="empty">没有匹配的对象</p>}
        </div>
      </div>
      <button className="btn btn-ghost btn-sm" id="library-storage" onClick={storage}>
        存储位置与用量
      </button>
    </aside>
  );
}

// 顶栏和媒体库本体共用同一份筛选条件，来源切换仍由工作台控制顶栏可见性。
function VersionFilters({ versions, favoriteLocales, filters, update }: Navigation) {
  const { locale, version } = filters;
  const languages = new Set([...versions.map((v) => v.locale), ...favoriteLocales]);
  const groups = new Map<string, { label: string; count: number }>();
  for (const v of versions) {
    if (locale && v.locale !== locale) continue;
    const id = editionKey(v);
    const group = groups.get(id) ?? { label: id === v.id ? v.label : id, count: 0 };
    group.count += v.count;
    groups.set(id, group);
  }
  const labels = [...groups].map(([id, v]) => ({ id, label: v.label + '（' + v.count + '）' }));
  const title = labels.find((v) => v.id === version)?.label ?? '全部游戏版本';
  return createPortal(
    <>
      <select
        id="library-version"
        className="input"
        aria-label="游戏版本"
        title={title}
        value={version}
        onChange={(e) => update({ version: e.target.value })}
      >
        <option value="">全部游戏版本</option>
        {labels.map((v) => (
          <option key={v.id} value={v.id}>
            {v.label}
          </option>
        ))}
      </select>
      <select
        id="library-language"
        className="input"
        aria-label="音频语言"
        value={locale}
        onChange={(e) => update({ locale: e.target.value, version: '' })}
      >
        <option value="">全部语言</option>
        {[...languages].sort().map((code) => (
          <option key={code} value={code}>
            {code}
          </option>
        ))}
      </select>
    </>,
    document.getElementById('library-filters')!,
  );
}

const mapTags = ['界面', '系统播报', '环境', '建筑', '音乐', '小兵', '装备'];
const heroTags = ['P', 'Q', 'W', 'E', 'R', '攻击', '移动', '击杀', '回城', '死亡', '大厅'];

export function LibraryFilters(props: Navigation) {
  const { entry, available, groups, filters, update } = props;
  const { starred, section, skins, order, group, recent, search, kind, mode, tag } = filters;
  const value = skins.join(',');
  const missing = skins.some((n) => !(n in available));
  const selected = skins.length > 1 || missing ? '已选皮肤 ' + value + (missing ? ' · 未全部保存' : '') : '';
  const actions = entry?.group === 'map' || mode === 'map' ? mapTags : heroTags;
  const tags = [...new Set(['', ...actions, tag])];
  return (
    <div className="mid-hero-hd">
      <VersionFilters {...props} />
      <div className="hero-row">
        <div className="hero-id">
          <div className="line" id="library-object">
            {entry && <Portrait entry={{ ...entry, offline: true }} size={32} />}
            <span className="object-title">
              <b>{starred ? '我的收藏' : entry?.name || '全部已保存'}</b>
              {entry?.title && <small>{entry.title}</small>}
            </span>
          </div>
          <select
            id="library-skin"
            className="input"
            aria-label="库内皮肤"
            value={value}
            hidden={!section || (!Object.keys(available).length && !skins.length)}
            title={selected || (value ? value + ' · ' + available[value] : '全部皮肤')}
            onChange={(e) => update({ skins: e.target.value ? e.target.value.split(',').map(Number) : [] })}
          >
            <option value="">全部皮肤</option>
            {selected && <option value={value}>{selected}</option>}
            {Object.entries(available).map(([id, label]) => (
              <option key={id} value={id}>
                {id} · {label}
              </option>
            ))}
          </select>
          <select
            id="favorite-order"
            className="input"
            aria-label="收藏分组"
            hidden={!starred}
            value={order}
            onChange={(e) => update({ order: e.target.value, group: '' })}
          >
            <option value="hero">按英雄</option>
            <option value="event">按事件</option>
          </select>
          <select
            id="favorite-group"
            className="input"
            aria-label="筛选收藏分组"
            hidden={!starred}
            value={group}
            onChange={(e) => update({ group: e.target.value })}
          >
            {groups.map((g) => (
              <option key={g.key} value={g.key}>
                {g.label} ({g.count})
              </option>
            ))}
          </select>
        </div>
        <select
          id="library-sort"
          className="input"
          aria-label="媒体库排序"
          hidden={starred}
          value={recent ? 'recent' : ''}
          onChange={(e) => update({ recent: e.target.value === 'recent' })}
        >
          <option value="">默认排序</option>
          <option value="recent">最近保存</option>
        </select>
      </div>
      <div className="filter-bar">
        <input
          className="input"
          id="favorite-search"
          type="search"
          placeholder="搜技能、皮肤、事件或媒体 ID"
          aria-label="搜索媒体库"
          value={search}
          onChange={(e) => update({ search: e.target.value })}
        />
        <div className="seg" id="library-types" aria-label="声音类型">
          <Segments
            options={Object.entries(types)}
            value={kind}
            onChange={(kind) => update({ kind })}
            attribute="kind"
          />
        </div>
      </div>
      <div className="filter-bar" id="library-tags" aria-label="技能和动作">
        {tags.map((key) => (
          <button
            key={key}
            className={key === tag ? 'fchip active' : 'fchip'}
            data-tag={key}
            aria-pressed={tag === key}
            onClick={() => update({ tag: key })}
          >
            {key === 'R' ? 'R 大招' : key || '全部动作'}
          </button>
        ))}
      </div>
    </div>
  );
}
