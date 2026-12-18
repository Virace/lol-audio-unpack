import { errorText, ServiceDisconnected } from '../shared/http';
import { Fragment, useEffect, useMemo, useRef, useState } from 'react';
import { CopyNumber } from '../shared/dialog';
import { directories } from '../shared/paths';
import { active, statuses } from './task-view';
import { date, optionsFor, scopeRows, text, type Names } from './task-history';
import { resultInfo } from './task-report';
import { TaskReport } from './TaskReport';
import type { Task, TaskContext, TaskRecord, TaskStatus } from './task-types';

const phases = {
  submitted: '已提交',
  start: '开始处理',
  done: '来源处理结束',
  cancelling: '已请求取消',
  finished: '任务结束',
};
type EventRow = { at: string; target?: string; phase: keyof typeof phases; status?: TaskStatus; error?: string };

export function Badge({ status }: { status: TaskStatus }) {
  const tone = status === 'ok' ? 'b-ok' : status === 'failed' ? 'b-err' : 'b-CTRL';
  return <span className={'badge ' + tone}>{statuses[status]}</span>;
}

function Log({ id, api }: { id: string; api: TaskContext['api'] }) {
  const [lines, setLines] = useState<string[]>([]);
  const request = useRef<AbortController | null>(null);
  useEffect(() => () => request.current?.abort(), []);
  async function toggle(open: boolean) {
    request.current?.abort();
    if (!open) return;
    const controller = (request.current = new AbortController());
    try {
      const rows = (await api('log', { id }, controller.signal)) as EventRow[];
      if (!controller.signal.aborted)
        setLines(
          rows.map((row) =>
            text([
              row.at.slice(11, 19),
              row.target,
              phases[row.phase],
              row.status && statuses[row.status],
              row.error,
            ]),
          ),
        );
    } catch (err) {
      if (!controller.signal.aborted) setLines(err instanceof ServiceDisconnected ? [] : [errorText(err)]);
    }
  }
  return (
    <details className="record-log" onToggle={(e) => toggle(e.currentTarget.open)}>
      <summary>本次过程</summary>
      <div>
        {lines.map((line, index) => (
          <div key={index}>{line}</div>
        ))}
      </div>
    </details>
  );
}

function Selection({ record, names }: { record: TaskRecord; names: Names }) {
  const [limit, setLimit] = useState(40);
  const { rows, count } = useMemo(() => scopeRows(record, names, limit), [record, names, limit]);
  return (
    <section data-scope="">
      <div className="record-line">
        <b>{record.retry_failed ? '重试范围' : '当时选择'}</b>
        <span>
          {count}
          {record.targets.length ? ' 个对象' : ' 条声音'}
        </span>
      </div>
      <div className="record-scopes">
        {rows.map(({ name, parts }, index) => (
          <div key={index}>
            <strong>{name}</strong>
            <small>
              {parts.map((part, i) => (
                <Fragment key={i}>
                  {i > 0 && <br />}
                  {part}
                </Fragment>
              ))}
            </small>
          </div>
        ))}
      </div>
      <button className="btn btn-ghost btn-xs" hidden={limit >= count} onClick={() => setLimit((n) => n + 40)}>
        显示更多
      </button>
    </section>
  );
}

type Props = { record: TaskRecord; task?: Task | null; ctx: TaskContext; blocked: boolean; names: Names };
type Action = 'repeat' | 'retryFailed' | 'retry';

function Actions({ record, task, ctx, blocked }: Omit<Props, 'names'>) {
  const [error, setError] = useState<{ message: string; requestId?: string }>();
  const { output, folder } = task?.result ?? {};
  const retry = task && ['cancelled', 'failed', 'partial'].includes(record.status);
  async function send(action: Action) {
    if (ctx.blocked()) return;
    setError(undefined);
    try {
      await ctx[action](record);
    } catch (err) {
      if (err instanceof ServiceDisconnected) return;
      const requestId =
        err instanceof Error && 'requestId' in err && typeof err.requestId === 'string'
          ? err.requestId
          : undefined;
      setError({ message: errorText(err), requestId });
    }
  }
  const button = (action: Action, title: string) => (
    <button
      className={'btn btn-sm ' + (action === 'repeat' ? 'btn-primary' : 'btn-sec')}
      data-record-write={action}
      disabled={blocked}
      title={blocked ? '请等待当前任务结束' : ''}
      onClick={() => send(action)}
    >
      {title}
    </button>
  );
  return (
    <>
      <div className="record-actions">
        {record.repeatable && button('repeat', '重新执行')}
        {task?.retryable && button('retryFailed', '仅重试失败项')}
        {retry && button('retry', '按原范围重试')}
        {directories.desktop && output && (
          <button className="btn btn-sec btn-sm" data-folder="" onClick={() => ctx.openFolder(folder || output)}>
            打开所在文件夹
          </button>
        )}
        {record.action === 'archive' && (
          <button className="btn btn-sec btn-sm" data-library="" onClick={ctx.showLibrary}>
            查看媒体库
          </button>
        )}
      </div>
      <div className="batch-error" role="alert" data-action-error="">
        {error?.message}
        {error?.requestId && <CopyNumber number={error.requestId} />}
      </div>
    </>
  );
}

// 归档只保留选择与汇总。过程日志、重试及逐项报告只属于同编号的当前主任务。
export function TaskDetails({ record, task, ctx, blocked, names }: Props) {
  const issue = task?.result?.history_error || task?.history_error || task?.error || task?.result?.error;
  const requestId = (issue || ['partial', 'failed'].includes(record.status)) && task?.request_id;
  const overall = record.overall;
  const stats = resultInfo(record.totals || {});
  const duration = record.elapsed ? '耗时 ' + record.elapsed + ' 秒' : '耗时不足 1 秒';
  const progress =
    !active(record) && overall?.total ? `已处理 ${overall.completed} / ${overall.total} ${overall.unit}` : '';
  return (
    <>
      <div className="record-heading">
        <div className="record-line">
          <strong>{record.label}</strong>
          <Badge status={record.status} />
        </div>
        <div className="record-meta">
          {text([
            date(record.at),
            !active(record) && record.elapsed != null && duration,
            record.retry_of && '重试',
          ])}
        </div>
        <div className="record-options">
          {optionsFor(record).map((line, i) => (
            <div key={i}>{line}</div>
          ))}
        </div>
        {issue && <div className="batch-error">{issue}</div>}
        <div className="record-number">
          {requestId && (
            <>
              排错编号 {requestId} <CopyNumber number={requestId} />
            </>
          )}
        </div>
        <Actions ctx={ctx} record={record} task={task} blocked={blocked} />
      </div>
      {(progress || !!stats.length) && (
        <div className="record-totals">
          {progress}
          {stats.map((line) => (
            <div key={line} className="batch-hint">
              {line}
            </div>
          ))}
        </div>
      )}
      <Selection record={record} names={names} />
      <section data-report="">
        {task?.result?.targets?.length ? (
          <TaskReport id={task.id} result={task.result} rows={task.result.targets} api={ctx.api} />
        ) : null}
      </section>
      {task && <Log id={task.id} api={ctx.api} />}
    </>
  );
}
