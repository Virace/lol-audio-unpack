import { Icon } from '../shared/Icon';
import { useEffect, useMemo, useState } from 'react';
import { t, useLanguage } from '../shared/i18n';
import { active, taskLabel } from './task-view';
import { confirmAction } from './TaskConfirmation';
import { Badge, TaskDetails } from './TaskDetails';
import { TaskProgress } from './TaskProgress';
import { errorText, useOnline } from '../shared/http';
import { date, sourceSummary } from './task-history';
import type { Task, TaskContext, TaskRecord, TaskSummary } from './task-types';
import './task-history.css';

type Props = {
  ctx: TaskContext;
  back: () => void;
  task?: Task | null;
  blocked: boolean;
  refreshKey: number;
};

type Entries = {
  rows: TaskSummary[];
  saved: boolean;
  observed?: string;
  selected?: TaskSummary;
};

function useHistory({ ctx: { api }, task, refreshKey }: Props) {
  const [entries, setEntries] = useState<Entries>();
  const connected = useOnline();
  const [error, setError] = useState<unknown>();
  const [revision, setRevision] = useState(0);
  const { id, record_id, at, status, label } = task ?? {};

  // 轮询会更新耗时和进度，只有任务身份、状态或记录内容变化时才重读历史。
  useEffect(() => {
    if (!connected) return;
    const controller = new AbortController();
    const { signal } = controller;
    async function load() {
      try {
        const stored = (await api('exports', {}, signal)) as TaskSummary[];
        if (signal.aborted) return;
        // 主任务落库和发布终态可能相差一个轮询周期，同一编号只列一次。
        const rows =
          id && at && status && label != null && !record_id && !stored.some((row) => row.task_id === id)
            ? [{ task_id: id, at, status, label }, ...stored]
            : stored;
        setError(undefined);
        setEntries((previous) => {
          const follow = previous?.observed !== id && status && active({ status });
          const selected = follow ? id : previous?.selected?.task_id;
          return {
            rows,
            saved: stored.length > 0,
            observed: id,
            selected: rows.find((r) => r.task_id === selected) ?? rows[0],
          };
        });
      } catch (err) {
        if (!signal.aborted) setError(err);
      }
    }
    void load();
    return () => controller.abort();
  }, [connected, api, id, record_id, at, status, label, refreshKey, revision]);

  const select = (row: TaskSummary) => setEntries((list) => list && { ...list, selected: { ...row } });
  return { entries, error: error ? errorText(error) : '', select, refresh: () => setRevision((n) => n + 1) };
}

type DetailProps = Pick<Props, 'ctx' | 'task' | 'blocked'> & { row: TaskSummary };

function Detail({ row, ctx, task, blocked }: DetailProps) {
  const [detail, setDetail] = useState<TaskRecord>();
  const connected = useOnline();
  const [error, setError] = useState<unknown>();
  const { source, api } = ctx;
  const names = useMemo(() => new Map(source?.entries.map((entry) => [entry.id, entry.name])), [source]);

  useEffect(() => {
    if (!connected) return;
    const controller = new AbortController();
    const { signal } = controller;
    async function load() {
      try {
        const query = row.id ? { id: row.id } : { task_id: row.task_id };
        const data = (await api('task-detail', query, signal)) as TaskRecord;
        if (signal.aborted) return;
        setError(undefined);
        setDetail(data);
      } catch (err) {
        if (!signal.aborted) setError(err);
      }
    }
    void load();
    return () => controller.abort();
  }, [connected, api, row]);

  if (error) return errorText(error);
  if (!detail) return connected ? t('正在读取任务详情…', 'Loading task details…') : null;
  const current = task?.id === detail.task_id ? task : null;
  return <TaskDetails record={detail} task={current} ctx={ctx} blocked={blocked} names={names} />;
}

export function TaskHistory(props: Props) {
  useLanguage();
  const { ctx, task, back, blocked } = props;
  const { entries, error, select, refresh } = useHistory(props);
  const selected = entries?.selected;

  async function clear() {
    const confirmed = await confirmAction(() => ({
      title: t('清空任务记录？', 'Clear task history?'),
      body: t(
        '清除历史选择和重新执行入口，保留媒体库、导出文件与诊断日志。',
        'This removes saved selections and the option to repeat tasks. Your library, exported files and diagnostic logs will be kept.',
      ),
      accept: t('清空记录', 'Clear history'),
    }));
    if (!confirmed || ctx.blocked()) return;
    try {
      await ctx.api('clear-exports');
      ctx.recordsChanged();
      refresh();
    } catch (err) {
      ctx.toast(errorText(err));
    }
  }

  return (
    <div className="history-panel">
      <section className="col col-mid">
        <div className="right-hd">
          <b>{t('最近任务', 'Recent tasks')}</b>
          <button
            className="btn btn-ghost btn-xs"
            data-clear=""
            disabled={blocked}
            hidden={!entries?.saved}
            onClick={clear}
          >
            {t('清空记录', 'Clear history')}
          </button>
        </div>
        <div className="record-list" aria-label={t('任务记录', 'Task history')}>
          {error ||
            (entries?.rows.length === 0 ? (
              <p className="empty">{t('暂无任务记录', 'No recent tasks')}</p>
            ) : (
              entries?.rows.map((row) => (
                <button
                  key={row.task_id}
                  className="record-entry"
                  data-key={row.task_id}
                  aria-pressed={selected?.task_id === row.task_id}
                  onClick={() => select(row)}
                >
                  <div className="record-line">
                    <strong>{taskLabel(task?.id === row.task_id && !row.id ? task : row)}</strong>
                    <Badge status={row.status} />
                  </div>
                  {(row.sources || row.source_names) && <span>{sourceSummary(row)}</span>}
                  <time>{date(row.at)}</time>
                </button>
              ))
            ))}
        </div>
      </section>
      <section className="col col-right">
        <div className="right-hd">
          <b>{t('任务详情', 'Task details')}</b>
          {ctx.source && (
            <button className="btn btn-sec btn-xs" data-back="" onClick={back}>
              <Icon name="back" size={14} /> {t('返回选择对象', 'Back to targets')}
            </button>
          )}
        </div>
        <div id="record-progress" className="live-task" data-job={task?.id} hidden={!active(task)}>
          <TaskProgress task={task} cancel={ctx.cancel} />
        </div>
        <div className="right-scroll record-detail" key={selected?.task_id}>
          {selected ? (
            <Detail row={selected} task={task} ctx={ctx} blocked={blocked} />
          ) : (
            entries && (
              <p className="empty">
                {t(
                  '任务完成后可在这里查看选择和结果。',
                  'Your selection and results will appear here when a task finishes.',
                )}
              </p>
            )
          )}
        </div>
      </section>
    </div>
  );
}
