import type { Task, TaskStatus } from './task-types';
import './task-view.css';
import { settings } from '../settings/preferences';

export const statuses: Record<TaskStatus, string> = {
  running: '处理中',
  cancelling: '正在取消',
  ok: '已完成',
  partial: '部分完成',
  cancelled: '已取消',
  failed: '失败',
  skipped: '已跳过',
};

export const active = (task?: Pick<Task, 'status'> | null) =>
  task?.status === 'running' || task?.status === 'cancelling';

export const canSaveOne = (task?: Task | null) =>
  task?.status === 'running' && task.kind === 'batch' && !task.side_busy && !task.disconnected;

/**
 * 保留用户的分组偏好，平铺导出仅在本次请求中关闭分组。
 */
export function organizedOptions(
  organized: boolean,
  include_version: boolean,
  values: Pick<typeof settings, 'group_event' | 'group_type'>,
) {
  return {
    organized,
    include_version,
    ignore_revision: settings.ignore_revision,
    group_type: organized && values.group_type,
    group_event: organized && values.group_event,
  };
}
