import { useSyncExternalStore } from 'react';

export const $ = (id: string) => {
  const element = document.getElementById(id);
  if (!element) throw new Error('缺少工作台挂载点 ' + id);
  return element;
};
export let online = true;
function connection(connected: boolean) {
  if (online === connected) return;
  online = connected;
  window.dispatchEvent(new CustomEvent('workbench-connection', { detail: { connected } }));
}

function subscribe(listener: () => void) {
  window.addEventListener('workbench-connection', listener);
  return () => window.removeEventListener('workbench-connection', listener);
}

// 只恢复仍属于当前视图的读取。换页或切换对象会先取消对应的监听。
export function onReconnect(signal: AbortSignal, read: () => void) {
  if (!online) window.addEventListener('workbench-connection', read, { signal, once: true });
}

export function useOnline() {
  return useSyncExternalStore(subscribe, () => online);
}

// 断连由顶部统一提示。提交没有回包时，任务控制器仍需按 status 0 核实提交结果。
export class ServiceDisconnected extends Error {
  readonly status = 0;
  constructor(readonly requestId?: string | null) {
    super('本机服务未连接');
  }
}

export function errorText(error: unknown, prefix = '') {
  if (error instanceof ServiceDisconnected) return '';
  return prefix + (error instanceof Error ? error.message : String(error));
}

export function failure(message: string, status: number, number?: string | null) {
  const error = new Error(message + (number ? ' · 编号 ' + number : ''));
  return Object.assign(error, { status, requestId: number });
}

export async function api(route: string, data: object = {}, signal?: AbortSignal) {
  const body = JSON.stringify(data);
  let response;
  try {
    response = await fetch('/api/' + route, {
      method: 'POST',
      signal,
      body,
      headers: { 'Content-Type': 'application/json', 'X-Workbench': '1' },
    });
  } catch (err) {
    if ((err instanceof Error && err.name === 'AbortError') || signal?.aborted) throw err;
    connection(false);
    throw new ServiceDisconnected();
  }
  const number = response.headers.get('X-Request-ID');
  const binary = route === 'cover' || route === 'portrait' || route === 'item-icon';
  let result;
  try {
    result = response.ok && binary ? await response.blob() : await response.json();
  } catch (err) {
    if ((err instanceof Error && err.name === 'AbortError') || signal?.aborted) throw err;
    if (err instanceof TypeError) {
      connection(false);
      throw new ServiceDisconnected(number);
    }
    connection(true);
    if (response.ok) throw failure('本机服务返回的数据不完整，请重新连接并核对任务状态', 0, number);
  }
  connection(true);
  if (!response.ok) {
    throw failure(
      result?.error || '本机服务无法完成请求，请检查诊断日志',
      response.status,
      result?.request_id || number,
    );
  }
  return result;
}
