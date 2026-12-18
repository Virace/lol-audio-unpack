import { Icon } from '../shared/Icon';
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
  const { numbers, tracks, lobbyTracks, q, view, type } = filters.m;
  const skin = skins.find((s) => s.skin === numbers[0]);
  const text =
    numbers.length > 1
      ? !selection && numbers.length === skins.length
        ? '全部皮肤'
        : '已选 ' + numbers.length + ' 款'
      : skin
        ? skin.skin + ' · ' + (skin.skin === 0 ? '原皮肤' : skin.name)
        : '';
  const mode = !selection ? '' : mixed ? '普通 + 经典' : selection.has(entry.id) ? '普通' : '经典';
  const placeholder =
    entry.group === 'item'
      ? '搜装备名称、装备 ID、事件或媒体 ID'
      : entry.group === 'champion'
        ? '搜技能、动作、关联对象或媒体 ID'
        : '搜分类、事件或媒体 ID';
  const present = (Object.keys(types) as (keyof typeof types)[]).filter(
    (k) => k === 'ALL' || tracks.some((t) => t.type === k) || lobbyTracks.some((t) => t.type === k),
  );
  return (
    <>
      <div className="hero-row">
        <div className="hero-id" id="hero">
          <Portrait entry={entry} size={36} />
          <div className="object-title">
            <b>{entry.name}</b>
            <small>{entrySubtitle(entry)}</small>
          </div>
          {skin || classic ? (
            <button className="skin-inline-btn" id="skin" data-tip="选择皮肤" onClick={onSkins}>
              <span>{text || '选择皮肤'}</span>
              <small>{mode || (classic ? '含经典' : '(' + skins.length + ')')}</small>
              <Icon name="chevronDown" />
            </button>
          ) : entry.group === 'champion' && busy ? (
            <span className="skin-loading" />
          ) : null}
        </div>
        <div className="seg" id="views">
          <Segments
            options={[
              ['events', '按事件'],
              ['media', '按媒体'],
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
          aria-label="搜索当前对象"
          value={q}
          onChange={(event) => onQuery(event.target.value)}
        />
        <div className="seg" id="types" hidden={present.length < 3 && !present.includes('MUS')}>
          <Segments
            options={present.map((key) => [key, types[key]] as const)}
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
