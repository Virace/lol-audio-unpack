import { errorText } from '../shared/http';
import { formatNumber, t as tr, uiLocale, useLanguage } from '../shared/i18n';
import { subjectName } from '../shared/labels';
import { trackContext, trackName } from '../shared/track-labels';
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
  const [result, setResult] = useState<Owner | null>();
  async function check() {
    setChecking(true);
    try {
      const owners: Owner[] = await api('ownership', track.scope);
      const owner = owners.find((o) => track.source.endsWith('/' + o.path));
      setResult(owner ?? null);
    } catch (error) {
      setChecking(false);
      toast(errorText(error));
    }
  }
  if (result === null)
    return tr('该来源没有可核实的归属记录', 'No ownership record could be verified for this source.');
  if (result)
    return tr(
      `归属 ${result.owner} · 声明 ${result.declared_by.join('、')}`,
      `Owner ${result.owner} · Declared by ${result.declared_by.join(', ')}`,
    );
  return (
    <button className="btn btn-sec btn-xs" id="owner" disabled={checking} onClick={check}>
      {tr('核对皮肤归属', 'Check skin ownership')}
    </button>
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
  useLanguage();
  const { t, e } = row;
  const event = e?.name || t.preferred;
  const category = e?.category || t.category;
  const context = trackContext(t);
  const version = versionLabel(context);
  return (
    <div className="info-card">
      {!!e?.subjects.length && (
        <Field label={tr('关联对象', 'Related to')}>
          {e.subjects
            .map((subject) =>
              subject.kind === 'specific_skin'
                ? [subject.name + ' #' + subject.number, ...(subject.series || [])].join(' · ')
                : subjectName(subject.name),
            )
            .join(tr('、', ', '))}
        </Field>
      )}
      {event && (
        <Field label={tr('原始事件名', 'Original event')} mono>
          {event}
        </Field>
      )}
      {event && category && (
        <Field label={tr('原始分类', 'Original category')} mono>
          {category}
        </Field>
      )}
      <Field
        label={t.lobby ? tr('英雄 ID / 大小', 'Champion ID / size') : tr('媒体 ID / 大小', 'Media ID / size')}
        mono
      >
        {t.id} · {size(t.bytes)}
      </Field>
      {t.lobby && (
        <Field label={tr('大厅原件', 'Lobby file')}>
          {trackName(t)} · {tr('来源英雄 ', 'Source champion ')}
          {t.asset_id}
        </Field>
      )}
      <div className="kv">
        <div className="kv-k">{tr('音频参数', 'Audio details')}</div>
        <TrackSpecs track={t} />
      </div>
      {!!t.skins?.length && ((t.scope.skin_ids?.length ?? 0) > 1 || mixed) && (
        <Field label={tr('本次选择中的声明皮肤', 'Selected skins using this sound')}>
          {t.skins.join(tr('、', ', '))}
        </Field>
      )}
      <Field label={tr('取自', 'Source')}>{version}</Field>
      {!!t.saved_at && (
        <Field label={tr('保存时间', 'Saved')}>
          {new Date(t.saved_at).toLocaleString(uiLocale(), { hour12: false })}
        </Field>
      )}
      <details>
        <summary>{tr('查看来源', 'View source')}</summary>
        {version !== context && <Field label={tr('完整来源', 'Full source')}>{context}</Field>}
        <Field label={tr('文件', 'File')} mono>
          {t.source}
        </Field>
        {t.scope.champion && !t.scope.library && !t.lobby && <Ownership track={t} />}
      </details>
      {!!t.events?.length && (
        <details>
          <summary>{tr(`关联事件（${t.events.length}）`, `Linked events (${t.events.length})`)}</summary>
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
          <summary>{tr('解析依据', 'Event details')}</summary>
          <div className="mono">
            {[
              e.slot && tr('技能标记 ', 'Ability key ') + e.slot,
              tr('事件哈希 ', 'Event hash ') + e.hash,
              tr('动作 ', 'Actions ') + (e.actions || []).map((a) => '0x' + a.toString(16)).join(', '),
              tr('播放关系 ', 'Playback links ') + (e.play_status || e.status),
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

function EmptyDetails({ library }: { library: boolean }) {
  useLanguage();
  return (
    <p className="empty">
      {library
        ? tr('选择已保存的声音，查看来源和试听。', 'Select a saved sound to see its source and play it.')
        : tr('选择一条音频，查看来源和试听。', 'Select a sound to see its source and play it.')}
    </p>
  );
}

export function renderDetails(row: Row | undefined, mixed: boolean, library: boolean, busy: boolean) {
  details.render(
    row ? (
      <Details key={row.t.key} row={row} mixed={mixed} />
    ) : (
      (library || !busy) && <EmptyDetails library={library} />
    ),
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

function Actions({ library, index, total, review, count, track, onReview, onExport }: ExportProps) {
  useLanguage();
  const picked = formatNumber(count);
  const position =
    index === undefined
      ? ''
      : index < 0
        ? tr('不在当前结果', 'Outside results')
        : tr(
            `${library ? '媒体库 · ' : ''}第 ${formatNumber(index + 1)} / ${formatNumber(total)} 行`,
            `${library ? 'Library · ' : ''}${formatNumber(index + 1)} of ${formatNumber(total)}`,
          );
  const scope = count ? (
    library ? (
      tr(`已选 ${picked} 条`, `${picked} selected`)
    ) : review ? (
      tr(`已选清单 · ${picked} 条`, `Selection · ${picked}`)
    ) : (
      <button className="export-scope review" data-action="review" onClick={onReview}>
        {tr(`已勾选 ${picked} 条 · 查看清单`, `${picked} selected · View list`)}{' '}
        <Icon name="chevronRight" size={14} />
      </button>
    )
  ) : track ? (
    tr('当前音频 · ', 'Current · ') + (trackName(track) || 'ID ' + track.id)
  ) : library ? (
    tr('勾选多条声音可以一起导出', 'Select sounds to export them together.')
  ) : (
    tr('未选择音频', 'No sound selected')
  );
  return (
    <>
      {createPortal(position, document.getElementById('position')!)}
      <div className="export-scope">{scope}</div>
      <ExportButton
        className="btn btn-primary"
        data-action={library ? 'export-favorites' : 'export'}
        count={count || (track ? 1 : 0)}
        onClick={onExport}
      >
        {count ? tr(`导出所选 ${picked} 条`, `Export selected (${picked})`) : tr('导出当前音频', 'Export sound')}…
      </ExportButton>
    </>
  );
}

export function renderActions(props: ExportProps) {
  actions.render(<Actions {...props} />);
}
