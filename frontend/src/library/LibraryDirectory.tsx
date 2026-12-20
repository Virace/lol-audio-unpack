import { Icon } from '../shared/Icon';
import { useLayoutEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { formatNumber, t } from '../shared/i18n';
import { label } from '../shared/labels';
import { entryName, skinName, sourceLabel } from '../shared/track-labels';
import { types } from '../shared/track-types';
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
  if (entry.group === 'map') return 'map';
  const name = entry.prime_alias || entry.id;
  const spellings: Record<string, string> = initials;
  return (spellings[name] || name)[0].toUpperCase();
}

function groupedTargets(targets: Target[], search: string) {
  const matches = entryMatcher(search.trim());
  const entries = targets
    .filter((t) => matches(t.entry))
    .sort(
      (a, b) =>
        Number(a.entry.group === 'map') - Number(b.entry.group === 'map') ||
        letter(a.entry).localeCompare(letter(b.entry), 'en') ||
        a.label.localeCompare(b.label, 'zh-CN'),
    );
  const groups = new Map<string, Target[]>();
  for (const target of entries) {
    const key = letter(target.entry);
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key)!.push(target);
  }
  return [...groups];
}

function sectionName(key: string) {
  return key === 'map' ? label('map') : key;
}

export function LibraryDirectory({ filters, targets, focus, favoriteCount, choose, storage }: Navigation) {
  const [search, setSearch] = useState('');
  const [near, setNear] = useState(false);
  const roster = useRef<HTMLDivElement>(null);
  const groups = useMemo(() => groupedTargets(targets, search), [targets, search]);
  const count = targets.reduce((sum, t) => sum + t.count, 0);
  const current = filters.starred ? 'starred' : filters.section;
  const modes = [
    ['', label('ALL')],
    ['ordinary', t('英雄', 'Champions')],
    ['classic', label('classic')],
    ['map', label('map')],
  ] as const;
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
              <small>
                {entry.group === 'map' ? label('map_number') + ' ' + entry.number : entry.prime_alias || entry.id}
              </small>
            )}
          </span>
        </span>
        <span className="muted" id={id === 'starred' ? 'starred-count' : undefined}>
          {formatNumber(total)}
        </span>
      </button>
    );
  }

  return (
    <aside className="favorite-directory">
      <div className="cat-tabs" id="library-mode" role="group" aria-label={t('媒体库目录', 'Library categories')}>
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
          placeholder={t('搜名称、外号、拼音或编号', 'Name, alias, Pinyin or ID')}
          aria-label={t('搜索库内对象', 'Search library entries')}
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
          aria-label={t('收藏和首字母定位', 'Jump to favorites or a letter')}
          hidden={!groups.length}
        >
          {['starred', ...groups.map(([key]) => key)].map((key, i) => (
            <button
              key={key}
              className="az-btn"
              data-jump={i}
              aria-label={t('定位', 'Jump to ') + (i ? sectionName(key) : t('我的收藏', 'Favorites'))}
              onClick={() => jump(i)}
            >
              {!i ? <Icon name="heart" size={13} filled /> : key === 'map' ? <Icon name="map" size={13} /> : key}
            </button>
          ))}
        </nav>
        <div className="roster-scroll" id="favorite-sections" ref={roster}>
          {item('starred', t('我的收藏', 'Favorites'), favoriteCount)}
          {item('', t('全部已保存', 'All saved'), count)}
          {groups.map(([key, items]) => (
            <div className="library-letter" key={key}>
              <div className="letter-hd">{sectionName(key)}</div>
              {items.map(({ id, entry, count }) => item(id, entryName(entry), count, entry))}
            </div>
          ))}
          {!groups.length && search.trim() && (
            <p className="empty">{t('没有匹配的对象', 'No matching entries')}</p>
          )}
        </div>
      </div>
      <button className="btn btn-ghost btn-sm" id="library-storage" onClick={storage}>
        {t('存储位置与用量', 'Storage and usage')}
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
  const labels = [...groups].map(([id, v]) => ({
    id,
    label: sourceLabel(v.label) + t('（', ' (') + formatNumber(v.count) + t('）', ')'),
  }));
  const allVersions = t('全部游戏版本', 'All versions');
  const allLanguages = t('全部语言', 'All languages');
  const title = labels.find((v) => v.id === version)?.label ?? allVersions;
  return createPortal(
    <>
      <select
        id="library-version"
        className="input"
        aria-label={t('游戏版本', 'Game version')}
        title={title}
        value={version}
        onChange={(e) => update({ version: e.target.value })}
      >
        <option value="">{allVersions}</option>
        {labels.map((v) => (
          <option key={v.id} value={v.id}>
            {v.label}
          </option>
        ))}
      </select>
      <select
        id="library-language"
        className="input"
        aria-label={t('游戏音频语言', 'Game audio language')}
        title={locale ? sourceLabel(locale) : allLanguages}
        value={locale}
        onChange={(e) => update({ locale: e.target.value, version: '' })}
      >
        <option value="">{allLanguages}</option>
        {[...languages].sort().map((code) => (
          <option key={code} value={code}>
            {sourceLabel(code)}
          </option>
        ))}
      </select>
    </>,
    document.getElementById('library-filters')!,
  );
}

const mapTags = ['interface', 'announcer', 'environment', 'building', 'music', 'minion', 'item'];
const heroTags = ['P', 'Q', 'W', 'E', 'R', 'attack', 'movement', 'kill', 'recall', 'death', 'lobby'];

export function LibraryFilters(props: Navigation) {
  const { entry, available, groups, filters, update } = props;
  const { starred, section, skins, order, group, recent, search, kind, mode, tag } = filters;
  const value = skins.join(',');
  const missing = skins.some((n) => !(n in available));
  const selected =
    skins.length > 1 || missing
      ? t('已选皮肤 ', 'Selected skins ') + value + (missing ? t(' · 未全部保存', ' · Some are missing') : '')
      : '';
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
              <b>
                {starred ? t('我的收藏', 'Favorites') : entry ? entryName(entry) : t('全部已保存', 'All saved')}
              </b>
              {entry?.title && <small>{entry.title}</small>}
            </span>
          </div>
          <select
            id="library-skin"
            className="input"
            aria-label={t('库内皮肤', 'Saved skins')}
            value={value}
            hidden={!section || (!Object.keys(available).length && !skins.length)}
            title={
              selected ||
              (value ? value + ' · ' + skinName(available[value], Number(value)) : t('全部皮肤', 'All skins'))
            }
            onChange={(e) => update({ skins: e.target.value ? e.target.value.split(',').map(Number) : [] })}
          >
            <option value="">{t('全部皮肤', 'All skins')}</option>
            {selected && <option value={value}>{selected}</option>}
            {Object.entries(available).map(([id, name]) => (
              <option key={id} value={id}>
                {id} · {skinName(name, Number(id))}
              </option>
            ))}
          </select>
          <select
            id="favorite-order"
            className="input"
            aria-label={t('收藏分组', 'Group favorites')}
            hidden={!starred}
            value={order}
            onChange={(e) => update({ order: e.target.value, group: '' })}
          >
            <option value="hero">{t('按英雄', 'By champion')}</option>
            <option value="event">{t('按事件', 'By event')}</option>
          </select>
          <select
            id="favorite-group"
            className="input"
            aria-label={t('筛选收藏分组', 'Filter favorite groups')}
            hidden={!starred}
            value={group}
            onChange={(e) => update({ group: e.target.value })}
          >
            {groups.map((g) => (
              <option key={g.key} value={g.key}>
                {g.label} ({formatNumber(g.count)})
              </option>
            ))}
          </select>
        </div>
        <select
          id="library-sort"
          className="input"
          aria-label={t('媒体库排序', 'Sort library')}
          hidden={starred}
          value={recent ? 'recent' : ''}
          onChange={(e) => update({ recent: e.target.value === 'recent' })}
        >
          <option value="">{t('默认排序', 'Default order')}</option>
          <option value="recent">{t('最近保存', 'Recently saved')}</option>
        </select>
      </div>
      <div className="filter-bar">
        <input
          className="input"
          id="favorite-search"
          type="search"
          placeholder={t('搜技能、皮肤、事件或媒体 ID', 'Ability, skin, event or ID')}
          aria-label={t('搜索媒体库', 'Search the library')}
          value={search}
          onChange={(e) => update({ search: e.target.value })}
        />
        <div className="seg" id="library-types" role="group" aria-label={t('声音类型', 'Audio type')}>
          <Segments
            options={types.map((key) => [key, key === 'SFX' ? t('音效', 'SFX') : label(key)] as const)}
            value={kind}
            onChange={(kind) => update({ kind })}
            attribute="kind"
          />
        </div>
      </div>
      <div
        className="filter-bar"
        id="library-tags"
        role="group"
        aria-label={t('技能和动作', 'Abilities and actions')}
      >
        {tags.map((key) => (
          <button
            key={key}
            className={key === tag ? 'fchip active' : 'fchip'}
            data-tag={key}
            aria-pressed={tag === key}
            onClick={() => update({ tag: key })}
          >
            {key === 'R' ? 'R ' + label('ultimate') : key ? label(key) : t('全部动作', 'All actions')}
          </button>
        ))}
      </div>
    </div>
  );
}
