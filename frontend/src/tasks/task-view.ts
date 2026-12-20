import type { Overall, Task, TaskStatus, TaskSummary } from './task-types';
import { batchFormats, formats, type ExportFormat } from '../delivery/formats';
import { formatNumber, t } from '../shared/i18n';
import { localizedMessage } from '../shared/http';
import { label } from '../shared/labels';
import './task-view.css';
import { settings } from '../settings/preferences';

const statuses: Record<TaskStatus, [string, string]> = {
  running: ['处理中', 'Running'],
  cancelling: ['正在取消', 'Cancelling'],
  ok: ['已完成', 'Completed'],
  partial: ['部分完成', 'Partially complete'],
  cancelled: ['已取消', 'Cancelled'],
  failed: ['失败', 'Failed'],
  skipped: ['已跳过', 'Skipped'],
};

export function statusText(status: TaskStatus) {
  return Object.hasOwn(statuses, status) ? t(...statuses[status]) : status;
}

export function modeText(mode?: string) {
  return mode && label(mode === 'regular' ? 'ordinary' : mode);
}

export function selectionLabel(format: ExportFormat, count: number) {
  const n = formatNumber(count);
  return t(
    `导出 ${formats[format]} · ${n} 条`,
    `Export · ${formats[format]} · ${n} ${count === 1 ? 'track' : 'tracks'}`,
  );
}

export function batchActionLabel(action: Task['action']) {
  return {
    archive: t('保存到媒体库', 'Save to library'),
    export: t('导出音频', 'Export audio'),
    audit: t('检查事件', 'Check events'),
  }[action];
}

export function targetCount(count: number) {
  const n = formatNumber(count);
  return t(`${n} 个对象`, `${n} ${count === 1 ? 'target' : 'targets'}`);
}

export function batchTaskLabel(action: Task['action'], count: number, format?: ExportFormat) {
  return [batchActionLabel(action), targetCount(count), action === 'export' && format && batchFormats[format]]
    .filter(Boolean)
    .join(' · ');
}

// 用真实类型和数量重绘已保存的摘要。缺少这些字段的历史记录沿用原文。
export function taskLabel(row: TaskSummary | Task) {
  const { kind, action, format, count, object_count } = row;
  if (row.retry_failed) return t('重试失败项', 'Retry failed items');
  // 整批重跑从离线位置清单读取，进度和历史仍然按对象计。
  const byTarget = kind === 'batch' || ('overall' in row && row.overall?.unit_id === 'objects');
  if (byTarget && action && object_count != null) return batchTaskLabel(action, object_count, format);
  if (kind === 'selection' && format && count != null) return selectionLabel(format, count);
  return row.label;
}

export function progressCount(overall?: Partial<Overall>) {
  if (!overall?.total || overall.completed == null) return '';
  const { unit_id, unit, total, completed } = overall;
  let suffix = unit;
  if (unit_id === 'tracks' || (!unit_id && unit === '条')) suffix = t('条', total === 1 ? 'track' : 'tracks');
  if (unit_id === 'objects' || (!unit_id && unit === '个对象'))
    suffix = t('个对象', total === 1 ? 'target' : 'targets');
  return `${formatNumber(completed)} / ${formatNumber(total)} ${suffix || ''}`.trim();
}

export function historyError(row: Pick<Task, 'history_error' | 'history_error_code'> | undefined) {
  return localizedMessage(row?.history_error_code, row?.history_error ?? '');
}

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
