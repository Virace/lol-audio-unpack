import { problem, toast } from '../shared/dialog';
import { localizedError, requestSuffix, type ErrorRecord } from '../shared/http';
import { t } from '../shared/i18n';
import { directories } from '../shared/paths';
import { updateAvailability } from './ExportButton';
import { globalProgress } from './TaskProgress';
import { confirmCancel, confirmRepeat } from './TaskConfirmation';
import { updateTask, batchFinished, refreshHistory } from '../batch/batch';
import { active, canSaveOne, historyError, statusText, taskLabel } from './task-view';
import type { SelectionItem } from '../shared/track-types';
import type { Task, TaskContext, TaskRecord, TaskResult, TaskStatus } from './task-types';

type Host = {
  task: Task | null;
  api: TaskContext['api'];
  history: () => void;
  settings: { open_after_export: boolean; output: string };
  openFolder: (path: string, file?: string) => void;
};

type SelectionPayload = { kind: 'selection'; items: SelectionItem[] };
type Submission =
  | { id: string }
  | ({ submission: string } & (
      | { id: number; output: string }
      | { kind: 'batch' }
      | SelectionPayload
      | { kind: 'selection'; items: undefined; library_groups: ReturnType<typeof packSelection> }
    ));
type SingleResult = TaskResult & { status: TaskStatus; request_id?: string };
type LibraryGroup = Pick<SelectionItem, 'scope' | 'source' | 'stamp'> & {
  numbers: [number, number][];
  events: Map<SelectionItem['preferred'], number>;
};

// 独立另存不会替换主任务；保留这次失败的最小信息，切换语言时仍可显示原因和排错编号。
class SaveError extends Error {
  constructor(
    private readonly issue: ErrorRecord,
    private readonly partial: boolean,
    readonly requestId?: string,
  ) {
    super();
  }
  override get message() {
    const prefix = this.partial
      ? t('部分完成，', 'Partially complete. ')
      : t('单条另存失败，', 'Could not save the track. ');
    return (
      prefix +
      (localizedError(this.issue) || t('请查看导出目录', 'Check the export folder.')) +
      requestSuffix(this.requestId)
    );
  }
}

// 跨页选择按库、容器和查询凭据压缩，事件只传一次，保留每个位置的首选事件。
function packSelection(items: SelectionItem[]) {
  const groups = new Map<string, LibraryGroup>();
  for (const { scope, source, stamp, id, preferred } of items) {
    const key = JSON.stringify([scope, source, stamp]);
    let group = groups.get(key);
    if (!group) {
      group = { scope, source, stamp, numbers: [], events: new Map() };
      groups.set(key, group);
    }
    const { numbers, events } = group;
    if (!events.has(preferred)) events.set(preferred, events.size);
    numbers.push([id, events.get(preferred)!]);
  }
  return [...groups.values()].map(({ scope, source, stamp, numbers, events }) => {
    const group = [scope, source, numbers, [...events.keys()]];
    // 由客户端直接收藏的记录保留入库前的查询凭据。
    return stamp === scope.library ? group : [...group, stamp];
  });
}

function openResult(ctx: Host, result: TaskResult) {
  const path = result.folder || result.output;
  if (path) ctx.openFolder(path, result.reveal_file);
}

function revealExport(ctx: Host, result?: TaskResult) {
  if (directories.desktop && ctx.settings.open_after_export && result?.action === 'export' && result.folder)
    openResult(ctx, result);
}

function announceResult(ctx: Host, task: Task, batch: boolean) {
  const result = task.result;
  if (result?.action === 'archive' || result?.action === 'export')
    window.dispatchEvent(new Event('library-changed'));
  if (task.status === 'cancelled' && !result?.history_error && !task.history_error) return;
  const failed = task.status === 'failed' || task.status === 'partial';
  const message = () => {
    const issue = historyError(result) || historyError(task);
    if (issue) return issue + requestSuffix(task.request_id);
    if (failed) return statusText(task.status) + t('，请查看批量处理中的任务记录', '. See Task history in Batch.');
    return result?.output ? t('导出完成', 'Export complete') : taskLabel(task) + ' · ' + statusText(task.status);
  };
  const open =
    directories.desktop && result?.output && task.status === 'ok' ? () => openResult(ctx, result) : undefined;
  if (batch) batchFinished(message, open);
  else toast(message(), open);
}

export function taskController(ctx: Host, inBatch: () => boolean) {
  const { api } = ctx;
  let timer: number | undefined;
  let menuAction: string | undefined;
  let generation = 0,
    pending = false,
    saving = false,
    checking = false;
  // 只在发起页响应本次提交。其他页会收到进度，刷新后的页面也会恢复任务。
  let ownTask: string | undefined, ownSubmission: string | undefined;
  const channel = typeof BroadcastChannel === 'function' ? new BroadcastChannel('lau-tasks') : null;
  const blocked = () =>
    pending || checking || saving || active(ctx.task) || !!ctx.task?.side_busy || !!ctx.task?.disconnected;
  const allowed = (count: number) =>
    !blocked() || (count === 1 && !pending && !checking && !saving && canSaveOne(ctx.task));

  function syncExport() {
    // 另一窗口也可能开始或结束任务，已展开的菜单不继续提供旧操作。
    const action = !allowed(1) ? 'wait' : canSaveOne(ctx.task) ? 'save-as' : 'export';
    const menu = document.getElementById('track-menu');
    if (menuAction !== action && menu?.matches(':popover-open')) menu.hidePopover();
    menuAction = action;
    updateAvailability({
      blocked: blocked(),
      singleSave: canSaveOne(ctx.task),
      singleAllowed: allowed(1),
      taskId: ctx.task?.id,
    });
  }

  function render() {
    const batch = inBatch();
    if (batch) updateTask(ctx.task);
    globalProgress(ctx.task, batch, ctx.history, cancel);
    syncExport();
  }

  function showTask(task: Task | null, announce = true, submitted = false) {
    clearTimeout(timer);
    const old = ctx.task;
    ctx.task = task;
    render();
    if (task && (active(task) || task.side_busy)) timer = window.setTimeout(poll, task.disconnected ? 2000 : 450);
    if (task && !active(task) && (task.id === ownTask || (ownSubmission && task.submission === ownSubmission))) {
      ownTask = ownSubmission = undefined;
      if (task.status === 'ok') revealExport(ctx, task.result);
    }
    if (!announce || (!submitted && !active(old))) return;
    if (!task) {
      toast(
        t(
          '本机服务已重启，无法确认上次任务结果，请核对导出目录',
          'The local service restarted. Check the export folder to verify the last task.',
        ),
      );
    } else if (!active(task) && (submitted || task.id === old?.id)) {
      announceResult(ctx, task, inBatch());
    }
  }

  async function poll() {
    if (pending) return;
    const request = ++generation;
    let next: Task | null;
    try {
      next = (await api('task')) as Task | null;
    } catch {
      if (request !== generation) return;
      const task = ctx.task;
      if (task && (active(task) || task.side_busy)) showTask({ ...task, disconnected: true });
      else timer = window.setTimeout(poll, 2000);
      return;
    }
    if (request === generation) {
      checking = false;
      showTask(next);
    }
  }

  async function submit(route: 'start' | 'repeat' | 'cancel' | 'retry' | 'retry-failed', data: Submission) {
    if (pending || checking)
      throw new Error(t('正在确认上次提交，请稍候', 'Checking the previous submission. Please wait.'));
    if (route !== 'cancel' && blocked())
      throw new Error(t('请等待当前任务结束', 'Wait for the current task to finish.'));
    pending = true;
    const submission = 'submission' in data ? data.submission : undefined;
    if (route !== 'cancel') {
      ownTask = undefined;
      ownSubmission = submission;
    }
    clearTimeout(timer);
    ++generation;
    render();
    let result: Task;
    try {
      result = (await api(route, data)) as Task;
    } catch (error) {
      // 未收到提交回包时先取回当前状态，不自动再发一次写入。
      pending = false;
      checking = true;
      await poll();
      if (checking) render();
      if (
        error instanceof Error &&
        'status' in error &&
        error.status === 0 &&
        submission &&
        ctx.task?.submission === submission
      ) {
        channel?.postMessage('refresh');
        return ctx.task;
      }
      throw error;
    }
    pending = false;
    if (route !== 'cancel') ownTask = result.id;
    showTask(result, true, route !== 'cancel');
    channel?.postMessage('refresh');
    return result;
  }

  async function cancel() {
    const task = ctx.task;
    if (task?.status !== 'running' || pending || task.disconnected) return;
    const yes = await confirmCancel(task);
    if (!yes || ctx.task?.id !== task.id || ctx.task.status !== 'running') return;
    try {
      await submit('cancel', { id: task.id });
    } catch (err) {
      problem(err);
    }
  }

  async function start(payload: SelectionPayload | { kind: 'batch' }) {
    const submission = crypto.randomUUID();
    if (
      payload.kind === 'selection' &&
      payload.items.length > 1000 &&
      payload.items.every((item) => item.scope.library)
    ) {
      return submit('start', {
        ...payload,
        items: undefined,
        library_groups: packSelection(payload.items),
        submission,
      });
    }
    return submit('start', { ...payload, submission });
  }

  async function retry(route: 'retry' | 'retry-failed', record: TaskRecord) {
    if (ctx.task?.id !== record.task_id)
      throw new Error(
        t('当前任务已变化，请重新选择任务记录', 'The task has changed. Select it again in Task history.'),
      );
    return submit(route, { id: record.task_id });
  }

  async function independent(payload: SelectionPayload, taskId: string) {
    if (!allowed(1) || ctx.task?.id !== taskId || !canSaveOne(ctx.task))
      throw new Error(t('当前任务已变化，请重新打开导出窗口', 'The task has changed. Reopen the export dialog.'));
    saving = true;
    render();
    try {
      const result = (await api('save-single', {
        ...payload,
        alongside: taskId,
        submission: crypto.randomUUID(),
      })) as SingleResult;
      window.dispatchEvent(new Event('library-changed'));
      if (result.status !== 'ok') {
        const row = result.targets?.[0];
        const { error, error_code, error_params, cause } = row?.error ? row : row?.export_errors?.[0] || result;
        throw new SaveError(
          { error, error_code, error_params, cause },
          result.status === 'partial',
          result.request_id,
        );
      }
      revealExport(ctx, result);
      const issue = historyError(result);
      if (issue) toast(issue + requestSuffix(result.request_id));
      else
        toast(t('单条另存完成', 'Track saved'), directories.desktop ? () => openResult(ctx, result) : undefined);
    } finally {
      saving = false;
      render();
      channel?.postMessage('refresh');
      channel?.postMessage('records');
      refreshHistory();
      void poll();
    }
  }

  async function repeat(record: TaskRecord) {
    if (blocked() || !record.repeatable) return;
    if (!record.id)
      throw new Error(t('这条任务记录已不存在，请刷新列表', 'This record no longer exists. Refresh the list.'));
    const output = await confirmRepeat(record, ctx.settings.output);
    if (!output || blocked()) return;
    return submit('repeat', { id: record.id, output, submission: crypto.randomUUID() });
  }

  if (channel)
    channel.onmessage = (event) => {
      if (event.data === 'records') refreshHistory();
      else void poll();
    };
  window.addEventListener('focus', poll);
  document.addEventListener('visibilitychange', () => {
    if (!document.hidden) void poll();
  });
  const commands = {
    start,
    blocked,
    cancel,
    syncExport,
    repeat,
    independent,
    allowed,
    recordsChanged: () => channel?.postMessage('records'),
    retryFailed: (r: TaskRecord) => retry('retry-failed', r),
    retry: (r: TaskRecord) => retry('retry', r),
  };
  return { commands, render, showTask, poll };
}
