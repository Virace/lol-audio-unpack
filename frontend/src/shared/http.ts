import { useSyncExternalStore } from 'react';
import { language, t, type Language } from './i18n';

type Catalog = Record<string, Partial<Record<Language, string>>>;
const catalogs = import.meta.glob<Catalog>('../../../lol_audio_unpack/i18n/**/*.json', {
  eager: true,
  import: 'default',
});
const messages: Catalog = Object.assign(Object.create(null), ...Object.values(catalogs));

export type ErrorRecord = {
  error?: string;
  error_code?: string;
  error_params?: object;
  cause?: ErrorRecord;
  request_id?: string;
};

export function localizedMessage(code: string | undefined, fallback: string, params?: object): string {
  const entry = code && messages[code];
  if (!entry) return fallback;
  const text = entry[language()] || entry.en || entry.zh;
  if (!text) return fallback;
  const values = (params ?? {}) as Record<string, unknown>;
  let missing = false;
  const result = text.replace(/\{(\w+)\}/g, (_, key: string) => {
    if (!Object.hasOwn(values, key)) missing = true;
    const value = values[key];
    if (Array.isArray(value)) return value.length ? value.join(t('、', ', ')) : t('无', 'none');
    return String(value);
  });
  return missing ? fallback : result;
}

export function localizedError(record: ErrorRecord): string {
  const reason = localizedMessage(record.error_code, record.error ?? '', record.error_params);
  return record.cause ? [reason, localizedError(record.cause)].filter(Boolean).join(' ') : reason;
}

export function requestSuffix(number?: string | null) {
  return number ? t(' · 编号 ', ' · ID ') + number : '';
}

export function errorWithId(record: ErrorRecord) {
  return localizedError(record) + requestSuffix(record.request_id);
}

export const $ = (id: string) => {
  const element = document.getElementById(id);
  if (!element) throw new Error(t('缺少工作台挂载点 ', 'Missing workbench element ') + id);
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
    super(t('本机服务未连接', 'Disconnected from the local service'));
  }
}

export function errorText(error: unknown, prefix = '') {
  if (error instanceof ServiceDisconnected) return '';
  return prefix + (error instanceof Error ? error.message : String(error));
}

// 保留服务端错误码和参数，弹窗切换语言时读取当前说明。旧服务仍可提供安全的后备文本。
class RequestFailure extends Error {
  constructor(
    readonly record: ErrorRecord,
    readonly status: number,
    readonly requestId?: string | null,
  ) {
    super();
  }
  override get message() {
    return localizedError(this.record) + requestSuffix(this.requestId);
  }
}

export function failure(message: string, status: number, number?: string | null) {
  return new RequestFailure({ error: message }, status, number);
}

export async function api(route: string, data: object = {}, signal?: AbortSignal) {
  const body = JSON.stringify(data);
  let response;
  try {
    response = await fetch('/api/' + route, {
      method: 'POST',
      signal,
      body,
      headers: { 'Content-Type': 'application/json', 'X-Workbench': '1', 'X-LAU-Language': language() },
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
    if (response.ok)
      throw failure(
        t(
          '本机服务返回的数据不完整，请重新连接并核对任务状态',
          'Incomplete response. Reconnect and check the task status.',
        ),
        0,
        number,
      );
  }
  connection(true);
  if (!response.ok) {
    throw new RequestFailure(
      result?.error
        ? result
        : {
            error: t(
              '本机服务无法完成请求，请检查诊断日志',
              'The local service could not complete the request. Check the diagnostic log.',
            ),
          },
      response.status,
      result?.request_id || number,
    );
  }
  return result;
}
