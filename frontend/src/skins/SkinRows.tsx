import { Icon } from '../shared/Icon';
import { t } from '../shared/i18n';
import { useRef } from 'react';
import { modeName, nameOf, type SkinRow, type Variant } from './skin-model';

const labels: Record<string, [string, string]> = {
  VO: ['独立语音', 'Unique voice'],
  SFX: ['独立音效', 'Unique SFX'],
  MUS: ['独立音乐', 'Unique music'],
};

function Badges({ row }: { row: SkinRow }) {
  const { skin, classic, special, shared, types } = row.items[0];
  if (row.split)
    return (
      <span className="badge b-CTRL">
        {row.link?.same === false ? t('模式差异', 'Differs by mode') : t('待核实', 'Unverified')}
      </span>
    );
  if (shared != null)
    return (
      <span className="badge b-CTRL">
        {shared ? t('与主款共用', 'Shares parent audio') : t('与原皮共用', 'Shares base audio')}
      </span>
    );
  if (!skin && !classic && !special) return null;
  if (!types) return <span className="badge b-CTRL">{t('未核实', 'Unverified')}</span>;
  if (!types.length) return <span className="badge b-CTRL">{t('无独立音频', 'No unique audio')}</span>;
  return types.map((kind) => (
    <span key={kind} className={'badge b-' + (labels[kind] ? kind : 'ok')}>
      {labels[kind] ? t(...labels[kind]) : t('独立音频', 'Unique audio')}
    </span>
  ));
}

function describeRow({ items, modeRow, link, hint }: SkinRow) {
  const skin = items[0];
  const title = modeRow ? modeName(skin) : nameOf(skin);
  const details: string[] = [];
  if (!modeRow && skin.classic && !title.includes(t('经典', 'Classic'))) details.push(modeName(skin));
  const { positions, sameSkin, unique } = skin;
  if ((modeRow || skin.classic) && positions != null) {
    details.push(positions + t(' 个位置', positions === 1 ? ' location' : ' locations'));
    if (modeRow && sameSkin != null)
      details.push(sameSkin + t(' 个与普通同款共用', ' shared with the matching standard skin'));
    else if (unique != null && unique < positions)
      details.push(positions - unique + t(' 个与普通版各款共用', ' shared with standard skins'));
  }
  const info = items.map((v) => modeName(v) + ' #' + v.id);
  if (items.length > 1 && link?.same && !link.events_same) {
    info.push(
      link.events_same === false
        ? t('声音相同，事件声明不同', 'Same audio, different event declarations')
        : t('声音相同，事件声明待核实', 'Same audio, event declarations unverified'),
    );
  }
  return { title, note: hint || details.join(' · '), info: info.join(' · ') };
}

type RowProps = {
  row: SkinRow;
  index: number;
  initial: Set<number>;
  picks: Set<number>;
  music: boolean;
  toggle: (ids: number[], checked: boolean) => void;
  commit: (ids: Set<number>) => void;
  fold: (id: number, open: boolean) => void;
};

export function SkinOption({ row, index, initial, picks, music, toggle, commit, fold }: RowProps) {
  const { id, items, child, open } = row;
  const skin = items[0];
  const ids = items.map((s) => s.id);
  const active = ids.some((n) => initial.has(n));
  const checked = ids.every((n) => picks.has(n));
  const partial = !checked && items.find((s) => picks.has(s.id));
  const shared = skin.skin && skin.types?.length === 0;
  const { title, note, info } = describeRow(row);
  return (
    <div className={'line skin-row' + (child ? ' skin-child' : '')}>
      {child && <Icon name="branch" size={14} />}
      <input
        type="checkbox"
        aria-label={t(`勾选皮肤 ${skin.skin} ${title}`, `Select skin ${skin.skin} ${title}`)}
        value={index}
        checked={checked}
        ref={(box) => {
          if (box) box.indeterminate = !!partial;
        }}
        onChange={(event) => toggle(ids, event.currentTarget.checked)}
      />
      <button
        className={'skin-opt' + (active ? ' active' : '') + (shared ? ' skin-shared' : '')}
        data-skin={index}
        title={info}
        onClick={() => commit(new Set(ids))}
      >
        <span className="mono">{skin.skin}</span>
        <span className="skin-name">
          {title}
          {note && <small>{note}</small>}
          {partial && <small data-partial>{t('仅选' + modeName(partial), modeName(partial) + ' only')}</small>}
        </span>
        <span className="skin-labels">{!music && <Badges row={row} />}</span>
      </button>
      {row.fold && (
        <button
          className="btn btn-ghost btn-xs skin-fold"
          data-fold={id}
          aria-expanded={open}
          onClick={() => fold(id, !open)}
        >
          {open ? t('收起', 'Hide') : t('展开', 'Show')} {row.fold} <Icon name="chevronDown" />
        </button>
      )}
    </div>
  );
}

type HiddenProps = { items: Variant[][]; classic: boolean; remove: (id: number) => void; focusFilter: () => void };

export function HiddenSkins({ items, classic, remove, focusFilter }: HiddenProps) {
  const summary = useRef<HTMLElement>(null);
  if (!items.length) return null;
  const hidden = items.flat();
  function discard(id: number) {
    remove(id);
    if (hidden.length > 1) summary.current?.focus({ preventScroll: true });
    else focusFilter();
  }
  return (
    <details id="hidden-skins">
      <summary ref={summary}>
        {t(
          `${items.length} 款含隐藏选择，展开可取消`,
          `Hidden selections in ${items.length} ${items.length === 1 ? 'skin' : 'skins'}. Expand to deselect.`,
        )}
      </summary>
      <div className="line wrap">
        {hidden.map((skin) => {
          const label = `${classic ? modeName(skin) + ' · ' : ''}${skin.skin} · ${nameOf(skin)}`;
          return (
            <button
              key={skin.id}
              className="btn btn-sec btn-xs"
              data-remove={skin.id}
              aria-label={t('取消选择 ', 'Deselect ') + label}
              onClick={() => discard(skin.id)}
            >
              {label} <Icon name="close" size={14} />
            </button>
          );
        })}
      </div>
    </details>
  );
}
