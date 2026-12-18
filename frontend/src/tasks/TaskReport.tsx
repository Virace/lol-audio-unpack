import { errorText, ServiceDisconnected } from '../shared/http';
import { useEffect, useRef, useState } from 'react';
import { statuses } from './task-view';
import { objectRows, recordTitle, resultInfo, sections } from './task-report';
import type { ReportRow, TaskContext, TaskResult } from './task-types';

type ReportProps = { api: TaskContext['api']; id: string; result: TaskResult; rows: ReportRow[] };
type ReportPage = { pages: number; records: unknown[] };
type Section = { field: string; page: number; data?: ReportPage; error?: string };

// 按对象请求明细，避免整个报告的记录同时驻留在浏览器内存中。
async function downloadReport(
  { api, id, result, rows }: ReportProps,
  signal: AbortSignal,
  message: (text: string) => void,
) {
  const head = await api('report', { id }, signal);
  const pieces: BlobPart[] = [JSON.stringify(head).slice(0, -1), ',"targets":['];
  for (const [target, row] of rows.entries()) {
    if (signal.aborted) return;
    message(`准备 ${target + 1} / ${rows.length}`);
    const data = row.details ? await api('report', { id, target }, signal) : row;
    if (target) pieces.push(',');
    pieces.push(new Blob([JSON.stringify(data)]));
  }
  if (signal.aborted) return;
  const link = document.createElement('a');
  link.download = `lol-audio-${result.action}-${id}.json`;
  link.href = URL.createObjectURL(new Blob([...pieces, ']}'], { type: 'application/json' }));
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 30000);
}

function Download(props: ReportProps) {
  const [progress, setProgress] = useState('');
  const [error, setError] = useState('');
  const request = useRef<AbortController | null>(null);
  useEffect(() => () => request.current?.abort(), []);

  async function start() {
    const controller = new AbortController();
    request.current = controller;
    setError('');
    setProgress('导出完整 JSON');
    try {
      await downloadReport(props, controller.signal, setProgress);
    } catch (err) {
      if (!controller.signal.aborted) setError(errorText(err));
    } finally {
      if (!controller.signal.aborted) setProgress('');
    }
  }

  return (
    <>
      <div className="record-line">
        <b>逐项结果</b>
        <button
          type="button"
          className="btn btn-sec btn-xs"
          data-download=""
          disabled={!!progress}
          onClick={start}
        >
          {progress || '导出完整 JSON'}
        </button>
      </div>
      <div className="batch-error" role="alert" data-error="">
        {error}
      </div>
    </>
  );
}

function Records({
  data,
  field,
  page,
  select,
}: Required<Pick<Section, 'data' | 'field' | 'page'>> & { select: (field: string, page: number) => void }) {
  const step = (to: number, text: string) => (
    <button
      className="btn btn-xs btn-sec"
      data-section={field}
      data-index={to}
      disabled={to < 0 || to >= data.pages}
      onClick={() => select(field, to)}
    >
      {text}
    </button>
  );
  return (
    <>
      <div className="batch-pages">
        {step(page - 1, '上一页')}
        <span className="batch-hint">
          第 {page + 1} / {data.pages} 页
        </span>
        {step(page + 1, '下一页')}
      </div>
      <div className="batch-records">
        {data.records.map((record, index) => (
          <details key={index}>
            <summary>{recordTitle(record)}</summary>
            <pre className="mono">{JSON.stringify(record, null, 2)}</pre>
          </details>
        ))}
      </div>
    </>
  );
}

type TargetProps = Pick<ReportProps, 'api' | 'id'> & { row: ReportRow; index: number };
function Target({ api, id, row, index }: TargetProps) {
  const [section, setSection] = useState<Section>();
  const request = useRef<AbortController | null>(null);
  useEffect(() => () => request.current?.abort(), []);

  async function select(field: string, page = 0) {
    request.current?.abort();
    const controller = (request.current = new AbortController());
    const { signal } = controller;
    setSection({ field, page });
    try {
      const data = (await api('report', { id, target: index, section: field, page }, signal)) as ReportPage;
      if (!signal.aborted) setSection({ field, page, data });
    } catch (err) {
      if (!signal.aborted)
        setSection(err instanceof ServiceDisconnected ? undefined : { field, page, error: errorText(err) });
    }
  }

  return (
    <section data-target={index}>
      <b>
        {row.mode || row.target} · {statuses[row.status]}
      </b>
      {resultInfo(row).map((text) => (
        <div key={text} className="batch-hint">
          {text}
        </div>
      ))}
      {(row.error || row.reason) && <div className="batch-error">{row.error || row.reason}</div>}
      {row.export && <div className="batch-hint mono">{row.export}</div>}
      <div className="batch-pages">
        {Object.entries(row.details || {}).map(([field, count]) => (
          <button
            key={field}
            className={section?.field === field ? 'fchip active' : 'fchip'}
            data-section={field}
            onClick={() => select(field)}
          >
            {sections[field] || field} ({count})
          </button>
        ))}
      </div>
      <div data-page="">
        {section &&
          (section.data ? (
            <Records
              key={section.field + ':' + section.page}
              field={section.field}
              page={section.page}
              data={section.data}
              select={select}
            />
          ) : (
            <div>{section.error || '读取中…'}</div>
          ))}
      </div>
    </section>
  );
}

export function TaskReport(props: ReportProps) {
  const { rows, api, id } = props;
  return (
    <>
      <Download {...props} />
      <div className="record-results">
        {objectRows(rows).map((group) => (
          <details key={group.key} className="info-card" open={group.status === 'failed'}>
            <summary>
              {group.name} · {statuses[group.status]} · {group.positions} 个来源位置
            </summary>
            {group.entries.map(({ row, index }) => (
              <Target key={index} api={api} id={id} row={row} index={index} />
            ))}
          </details>
        ))}
      </div>
    </>
  );
}
