import { Icon } from '../shared/Icon';
import { useRef } from 'react';
import { modeName, nameOf, type SkinRow, type Variant } from './skin-model';

const labels: Record<string, string> = { VO: '独立语音', SFX: '独立音效', MUS: '独立音乐' };

function Badges({ row }: { row: SkinRow }) {
  const { skin, classic, special, shared, types } = row.items[0];
  if (row.split) return <span className="badge b-CTRL">{row.link?.same === false ? '模式差异' : '待核实'}</span>;
  if (shared != null) return <span className="badge b-CTRL">与{shared ? '主款' : '原皮'}共用</span>;
  if (!skin && !classic && !special) return null;
  if (!types) return <span className="badge b-CTRL">未核实</span>;
  if (!types.length) return <span className="badge b-CTRL">无独立音频</span>;
  return types.map((kind) => (
    <span key={kind} className={'badge b-' + (labels[kind] ? kind : 'ok')}>
      {labels[kind] || '独立音频'}
    </span>
  ));
}

function describeRow({ items, modeRow, link, hint }: SkinRow) {
  const skin = items[0];
  const title = modeRow ? modeName(skin) : nameOf(skin);
  const details: string[] = [];
  if (!modeRow && skin.classic && !title.includes('经典')) details.push('经典模式');
  const { positions, sameSkin, unique } = skin;
  if ((modeRow || skin.classic) && positions != null) {
    details.push(positions + ' 个位置');
    if (modeRow && sameSkin != null) details.push(sameSkin + ' 个与普通同款共用');
    else if (unique != null && unique < positions) details.push(positions - unique + ' 个与普通版各款共用');
  }
  const info = items.map((v) => modeName(v) + ' #' + v.id);
  if (items.length > 1 && link?.same && !link.events_same) {
    info.push(link.events_same === false ? '声音相同，事件声明不同' : '声音相同，事件声明待核实');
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
        aria-label={`勾选皮肤 ${skin.skin} ${title}`}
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
          {partial && <small data-partial>仅选{modeName(partial)}</small>}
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
          {open ? '收起' : '展开'} {row.fold} <Icon name="chevronDown" />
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
      <summary ref={summary}>{items.length} 款含隐藏选择，展开可取消</summary>
      <div className="line wrap">
        {hidden.map((skin) => {
          const label = `${classic ? modeName(skin) + ' · ' : ''}${skin.skin} · ${nameOf(skin)}`;
          return (
            <button
              key={skin.id}
              className="btn btn-sec btn-xs"
              data-remove={skin.id}
              aria-label={'取消选择 ' + label}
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
