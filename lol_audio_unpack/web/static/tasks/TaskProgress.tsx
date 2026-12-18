import { createRoot } from 'react-dom/client';
import type { Task } from './task-types';
import { active } from './task-view';

const actions = { archive: '正在入库', export: '正在导出', audit: '正在检查' };

function taskTitle(task: Task) {
  if (task.status === 'cancelling') return '正在取消…';
  return actions[task.action] || '处理中';
}

function currentItem(task: Task) {
  const { target, phase, total = 0, completed = 0, merged = 0, unavailable = 0 } = task.progress ?? {};
  const media =
    phase === 'media' && (total || merged) ? `媒体 ${completed + merged + unavailable}/${total + merged}` : '';
  return [task.overall?.object_name || target || '正在准备', task.overall?.mode, media]
    .filter(Boolean)
    .join(' · ');
}

type Props = { task?: Task | null; inspect?: () => void; cancel?: () => void };

// 总进度按界面对象或清单条数计，媒体计数只出现在当前处理项。
export function TaskProgress({ task, inspect, cancel }: Props) {
  if (!task || !active(task)) return null;
  const now = currentItem(task);
  const overall = task.overall;
  const count = overall?.total ? `${overall.completed} / ${overall.total} ${overall.unit}` : '';
  const seconds = task.elapsed || 0;
  return (
    <>
      {inspect && <button className="run-details" type="button" aria-label="查看任务记录" onClick={inspect} />}
      <div className="run-main">
        <strong>{taskTitle(task)}</strong>
        <span className="run-count">{count || '准备中'}</span>
        <button
          type="button"
          className="btn btn-ghost btn-xs"
          data-stop=""
          title="取消任务"
          hidden={!cancel || task.status !== 'running' || !!task.disconnected}
          onClick={cancel}
        >
          取消
        </button>
      </div>
      <progress
        aria-label="任务总进度"
        max={overall?.total || undefined}
        value={overall?.total ? overall.completed : undefined}
        aria-valuetext={count ? '已处理 ' + count : undefined}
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
host.setAttribute('aria-label', '当前任务');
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
