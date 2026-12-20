import { failure, api, ServiceDisconnected } from './http';
import { mode } from './navigation';
import { problem } from './dialog';
import { t } from './i18n';
export { $, api } from './http';
export { problem, toast } from './dialog';
export { clearLibraryPortraits, setPortraitSource, portraitUrl } from './portraits';

// 错误对象可能包含用户输入、文件名和路径，仅回传脚本位置，不上报原始堆栈。
let lastReport = 0,
  lastResize = 0;
async function pageError(event: ErrorEvent | PromiseRejectionEvent) {
  const error = event instanceof ErrorEvent ? event.error : event.reason;
  if (error instanceof ServiceDisconnected) return event.preventDefault();
  // 浏览器会把未能在本帧送达的尺寸通知作为无栈 ErrorEvent 派发，下一帧继续。
  const resize =
    event instanceof ErrorEvent &&
    !error &&
    (event.message === 'ResizeObserver loop completed with undelivered notifications.' ||
      event.message === 'ResizeObserver loop limit exceeded');
  const now = Date.now();
  if (error?.name === 'AbortError' || now - (resize ? lastResize : lastReport) < 1500) return;
  if (resize) lastResize = now;
  else lastReport = now;
  if (error?.requestId || error?.status === 0) return problem(error);
  const message = t(
    '工作台页面发生错误，请刷新后核对任务状态',
    'The workbench encountered an error. Refresh the page and check the task status.',
  );
  try {
    const frames: string[] =
      String(error?.stack || '')
        .match(/[\w-]+\.js:\d+:\d+/g)
        ?.slice(0, 10) || [];
    if (!frames.length && event instanceof ErrorEvent && event.filename) {
      frames.push(event.filename.split('/').pop() + ':' + event.lineno + ':' + event.colno);
    }
    const result = await api('page-error', {
      kind: event.type === 'error' ? 'error' : 'promise',
      frames,
      page: mode === 'welcome' ? 'find' : mode,
      name: resize ? 'ResizeObserverLoop' : error?.name || (error ? 'Error' : 'BrowserError'),
    });
    if (!resize) problem(failure(message, 0, result.request_id));
  } catch {
    if (!resize) problem(new Error(message));
  }
}
window.addEventListener('error', pageError);
window.addEventListener('unhandledrejection', pageError);
