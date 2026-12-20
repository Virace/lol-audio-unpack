import { Icon } from '../shared/Icon';
import { t, useLanguage } from '../shared/i18n';
import { label } from '../shared/labels';
import { entryName, skinName } from '../shared/track-labels';
import { createRoot } from 'react-dom/client';
import { Portrait } from '../shared/Portrait';
import { Segments } from '../shared/Segments';
import { Filters } from './Filters';
import type { filterResults, Selection } from './filter-results';
import { entrySubtitle, type CatalogEntry } from './FindRoster';
import { types } from '../shared/track-types';

type Props = {
  filters: ReturnType<typeof filterResults>['props'];
  entry: CatalogEntry;
  skins: { skin: number; name: string }[];
  classic?: CatalogEntry;
  selection?: Map<string, number[]>;
  mixed: boolean;
  busy: boolean;
  onSkins(): void;
  onApply(next: Partial<Selection>): void;
  onQuery(query: string): void;
  onView(view: string): void;
};

function Header({
  filters,
  entry,
  skins,
  selection,
  classic,
  mixed,
  busy,
  onSkins,
  onApply,
  onQuery,
  onView,
}: Props) {
  useLanguage();
  const { numbers, tracks, lobbyTracks, q, view, type } = filters.m;
  const skin = skins.find((s) => s.skin === numbers[0]);
  const text =
    numbers.length > 1
      ? !selection && numbers.length === skins.length
        ? t('全部皮肤', 'All skins')
        : t(`已选 ${numbers.length} 款`, `${numbers.length} skins selected`)
      : skin
        ? skin.skin + ' · ' + skinName(skin.name, skin.skin)
        : '';
  const mode = !selection
    ? ''
    : mixed
      ? t('普通 + 经典', 'Both modes')
      : label(selection.has(entry.id) ? 'ordinary' : 'classic');
  const placeholder =
    entry.group === 'item'
      ? t('搜装备名称、装备 ID、事件或媒体 ID', 'Item name, ID, event or media ID')
      : entry.group === 'champion'
        ? t('搜技能、动作、关联对象或媒体 ID', 'Ability, action, target or media ID')
        : t('搜分类、事件或媒体 ID', 'Category, event or media ID');
  const present = types.filter(
    (k) => k === 'ALL' || tracks.some((t) => t.type === k) || lobbyTracks.some((t) => t.type === k),
  );
  return (
    <>
      <div className="hero-row">
        <div className="hero-id" id="hero">
          <Portrait entry={entry} size={36} />
          <div className="object-title">
            <b title={entryName(entry)}>{entryName(entry)}</b>
            <small>{entrySubtitle(entry)}</small>
          </div>
          {skin || classic ? (
            <button
              className="skin-inline-btn"
              id="skin"
              data-tip={t('选择皮肤', 'Choose skins')}
              aria-label={[t('选择皮肤', 'Choose skins'), text, mode].filter(Boolean).join(' · ')}
              onClick={onSkins}
            >
              <span title={text}>{text || t('选择皮肤', 'Choose skins')}</span>
              <small>{mode || (classic ? t('含经典', 'Incl. Classic') : '(' + skins.length + ')')}</small>
              <Icon name="chevronDown" />
            </button>
          ) : entry.group === 'champion' && busy ? (
            <span className="skin-loading" />
          ) : null}
        </div>
        <div className="seg" id="views">
          <Segments
            options={[
              ['events', t('按事件', 'Events')],
              ['media', t('按媒体', 'Media')],
            ]}
            value={view}
            attribute="view"
            onChange={onView}
          />
        </div>
      </div>
      <div className="filter-bar">
        <input
          className="input"
          type="search"
          id="search"
          placeholder={placeholder}
          aria-label={t('搜索当前对象', 'Search this entry')}
          title={placeholder}
          value={q}
          onChange={(event) => onQuery(event.target.value)}
        />
        <div className="seg" id="types" hidden={present.length < 3 && !present.includes('MUS')}>
          <Segments
            options={present.map((key) => [key, key === 'SFX' ? t('音效', 'SFX') : label(key)] as const)}
            value={type}
            attribute="type"
            onChange={(key) => {
              if (key !== type || key === 'MUS') onApply({ type: key });
            }}
          />
        </div>
      </div>
      <div id="filters">
        <Filters {...filters} apply={onApply} />
      </div>
    </>
  );
}

const root = createRoot(document.querySelector('#find .mid-hero-hd')!);
export function renderHeader(props: Props) {
  root.render(<Header {...props} />);
}
