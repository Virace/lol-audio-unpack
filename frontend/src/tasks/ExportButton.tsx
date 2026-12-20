import { useSyncExternalStore, type ComponentProps } from 'react';
import { t, useLanguage } from '../shared/i18n';

type Availability = { blocked: boolean; singleSave: boolean; singleAllowed: boolean; taskId?: string };
let current: Availability = { blocked: false, singleSave: false, singleAllowed: true };
const listeners = new Set<() => void>();

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

// 主任务、独立另存和未收到回包的请求都能改变导出权限。控制器负责计算，视图只订阅变化。
export function updateAvailability(next: Availability) {
  if (
    current.blocked === next.blocked &&
    current.singleSave === next.singleSave &&
    current.singleAllowed === next.singleAllowed &&
    current.taskId === next.taskId
  )
    return;
  current = next;
  for (const listener of listeners) listener();
}

const snapshot = () => current;
const readBlocked = () => current.blocked;
export function useExportAvailability() {
  return useSyncExternalStore(subscribe, snapshot);
}

export function useTaskBlocked() {
  return useSyncExternalStore(subscribe, readBlocked);
}

type Props = ComponentProps<'button'> & { count: number };
export function ExportButton({ count, children, disabled, ...attributes }: Props) {
  useLanguage();
  const { blocked, singleSave, singleAllowed } = useExportAvailability();
  const unavailable = disabled || !count || (count === 1 ? !singleAllowed : blocked);
  const title =
    !count || !blocked
      ? ''
      : unavailable
        ? t('请等待当前任务结束', 'Wait for the current task to finish')
        : t('批量处理期间可单条另存到其他目录', 'Save a track in a different folder while the batch runs');
  return (
    <button type="button" {...attributes} data-export-count={count} disabled={unavailable} title={title}>
      {count === 1 && singleSave ? t('单条另存为…', 'Save track as…') : children}
    </button>
  );
}
