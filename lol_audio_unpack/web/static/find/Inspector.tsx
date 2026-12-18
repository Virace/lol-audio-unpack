import { errorText } from '../shared/http';
import { Icon } from '../shared/Icon';
import { useState, type ReactNode } from 'react';
import { createRoot } from 'react-dom/client';
import { createPortal } from 'react-dom';
import { api, toast } from '../shared/common';
import { describeEvent, size } from './catalog';
import { versionLabel } from '../settings/preferences';
import { TrackSpecs } from './AudioInfo';
import { ExportButton } from '../tasks/ExportButton';
import type { Track, Row } from '../shared/track-types';

type Owner = { path: string; owner: string; declared_by: number[] };

function Ownership({ track }: { track: Track }) {
  const [checking, setChecking] = useState(false);
  const [result, setResult] = useState('');
  async function check() {
    setChecking(true);
    try {
      const owners: Owner[] = await api('ownership', track.scope);
      const owner = owners.find((o) => track.source.endsWith('/' + o.path));
      setResult(
        owner ? '归属 ' + owner.owner + ' · 声明 ' + owner.declared_by.join('、') : '该来源没有可核实的归属记录',
      );
    } catch (error) {
      setChecking(false);
      toast(errorText(error));
    }
  }
  return (
    result || (
      <button className="btn btn-sec btn-xs" id="owner" disabled={checking} onClick={check}>
        核对皮肤归属
      </button>
    )
  );
}

function Field({ label, children, mono }: { label: string; children: ReactNode; mono?: boolean }) {
  return (
    <div className="kv">
      <div className="kv-k">{label}</div>
      <div className={mono ? 'mono' : ''}>{children}</div>
    </div>
  );
}

function Details({ row, mixed }: { row: Row; mixed: boolean }) {
  const { t, e } = row;
  const event = e?.name || t.preferred;
  const category = e?.category || t.category;
  const version = versionLabel(t.context);
  return (
    <div className="info-card">
      {!!e?.subjects.length && (
        <Field label="关联对象">
          {e.subjects
            .map((subject) =>
              subject.kind === '特定皮肤'
                ? [subject.name + ' #' + subject.number, ...(subject.series || [])].join(' · ')
                : subject.name,
            )
            .join('、')}
        </Field>
      )}
      {event && (
        <Field label="原始事件名" mono>
          {event}
        </Field>
      )}
      {event && category && (
        <Field label="原始分类" mono>
          {category}
        </Field>
      )}
      <Field label={t.lobby ? '英雄 ID / 大小' : '媒体 ID / 大小'} mono>
        {t.id} · {size(t.bytes)}
      </Field>
      {t.lobby && (
        <Field label="大厅原件">
          {t.title} · 来源英雄 {t.asset_id}
        </Field>
      )}
      <div className="kv">
        <div className="kv-k">音频参数</div>
        <TrackSpecs track={t} />
      </div>
      {!!t.skins?.length && ((t.scope.skin_ids?.length ?? 0) > 1 || mixed) && (
        <Field label="本次选择中的声明皮肤">{t.skins.join('、')}</Field>
      )}
      <Field label="取自">{version}</Field>
      {!!t.saved_at && (
        <Field label="保存时间">{new Date(t.saved_at).toLocaleString('zh-CN', { hour12: false })}</Field>
      )}
      <details>
        <summary>查看来源</summary>
        {version !== t.context && <Field label="完整来源">{t.context}</Field>}
        <Field label="文件" mono>
          {t.source}
        </Field>
        {t.scope.champion && !t.scope.library && !t.lobby && <Ownership track={t} />}
      </details>
      {!!t.events?.length && (
        <details>
          <summary>关联事件（{t.events.length}）</summary>
          {t.events.map((item, index) => (
            <p className="mono" key={index}>
              {item.name}
              <br />
              {item.category}
            </p>
          ))}
        </details>
      )}
      {e && (
        <details>
          <summary>解析依据</summary>
          <div className="mono">
            {[
              e.slot && '技能标记 ' + e.slot,
              '事件哈希 ' + e.hash,
              '动作 ' + (e.actions || []).map((a) => '0x' + a.toString(16)).join(', '),
              '播放关系 ' + (e.play_status || e.status),
              describeEvent(e),
            ]
              .filter(Boolean)
              .join(' · ')}
          </div>
        </details>
      )}
    </div>
  );
}

const details = createRoot(document.getElementById('details')!);
const actions = createRoot(document.getElementById('actions')!);

export function renderDetails(row: Row | undefined, mixed: boolean, empty: string) {
  details.render(
    row ? <Details key={row.t.key} row={row} mixed={mixed} /> : empty && <p className="empty">{empty}</p>,
  );
}

type ExportProps = {
  library: boolean;
  index?: number;
  total: number;
  review: boolean;
  count: number;
  track?: Track;
  onReview(): void;
  onExport(): void;
};

export function renderActions({ library, index, total, review, count, track, onReview, onExport }: ExportProps) {
  const position =
    index === undefined
      ? ''
      : index < 0
        ? '不在当前结果'
        : `${library ? '媒体库 · ' : ''}第 ${index + 1} / ${total} 行`;
  const scope = count ? (
    library ? (
      '已选 ' + count + ' 条'
    ) : review ? (
      '已选清单 · ' + count + ' 条'
    ) : (
      <button className="export-scope review" data-action="review" onClick={onReview}>
        已勾选 {count} 条 · 查看清单 <Icon name="chevronRight" size={14} />
      </button>
    )
  ) : track ? (
    '当前音频 · ' + (track.title || 'ID ' + track.id)
  ) : library ? (
    '勾选多条声音可以一起导出'
  ) : (
    '未选择音频'
  );
  actions.render(
    <>
      {createPortal(position, document.getElementById('position')!)}
      <div className="export-scope">{scope}</div>
      <ExportButton
        className="btn btn-primary"
        data-action={library ? 'export-favorites' : 'export'}
        count={count || (track ? 1 : 0)}
        onClick={onExport}
      >
        {count ? '导出所选 ' + count + ' 条' : '导出当前音频'}…
      </ExportButton>
    </>,
  );
}
