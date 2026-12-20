import { createRoot } from 'react-dom/client';
import { formatNumber, t, useLanguage } from '../shared/i18n';
import { sourceLabel } from '../shared/track-labels';
import type { Task } from './task-types';
import { active, modeText, progressCount } from './task-view';

function taskTitle(task: Task) {
  if (task.status === 'cancelling') return t('正在取消…', 'Cancelling…');
  return (
    {
      archive: t('正在入库', 'Saving to library'),
      export: t('正在导出', 'Exporting'),
      audit: t('正在检查', 'Checking events'),
    }[task.action] || t('处理中', 'Processing')
  );
}

function currentItem(task: Task) {
  const { target, phase, total = 0, completed = 0, merged = 0, unavailable = 0 } = task.progress ?? {};
  const media =
    phase === 'media' && (total || merged)
      ? `${t('媒体', 'Media')} ${formatNumber(completed + merged + unavailable)}/${formatNumber(total + merged)}`
      : '';
  const name = task.overall?.object_name || target;
  return [name ? sourceLabel(name) : t('正在准备', 'Preparing'), modeText(task.overall?.mode), media]
    .filter(Boolean)
    .join(' · ');
}

type Props = { task?: Task | null; inspect?: () => void; cancel?: () => void };

// 总进度按界面对象或清单条数计，媒体计数只出现在当前处理项。
export function TaskProgress({ task, inspect, cancel }: Props) {
  useLanguage();
  if (!task || !active(task)) return null;
  const now = currentItem(task);
  const overall = task.overall;
  const count = progressCount(overall);
  const seconds = task.elapsed || 0;
  return (
    <>
      {inspect && (
        <button
          className="run-details"
          type="button"
          aria-label={t('查看任务记录', 'View task history')}
          onClick={inspect}
        />
      )}
      <div className="run-main">
        <strong id={inspect ? 'global-task-title' : undefined}>{taskTitle(task)}</strong>
        <span className="run-count">{count || t('准备中', 'Preparing')}</span>
        <button
          type="button"
          className="btn btn-ghost btn-xs"
          data-stop=""
          title={t('取消任务', 'Cancel task')}
          hidden={!cancel || task.status !== 'running' || !!task.disconnected}
          onClick={cancel}
        >
          {t('取消', 'Cancel')}
        </button>
      </div>
      <progress
        aria-label={t('任务总进度', 'Overall task progress')}
        max={overall?.total || undefined}
        value={overall?.total ? overall.completed : undefined}
        aria-valuetext={count ? t('已处理 ', 'Processed ') + count : undefined}
      />
      <div className="run-now">
        <span title={now}>{now}</span>
        <time>
          {Math.floor(seconds / 60)}:{String(seconds % 60).padStart(2, '0')}
        </time>
      </div>
    </>
  );
}

const host = document.createElement('aside');
host.id = 'global-task';
host.className = 'live-task';
host.setAttribute('aria-labelledby', 'global-task-title');
host.hidden = true;
document.body.append(host);
const overlay = createRoot(host);

export function globalProgress(
  task: Props['task'],
  batch: boolean,
  inspect: Props['inspect'],
  cancel: Props['cancel'],
) {
  host.hidden = batch || !active(task);
  overlay.render(host.hidden ? null : <TaskProgress task={task} inspect={inspect} cancel={cancel} />);
}
