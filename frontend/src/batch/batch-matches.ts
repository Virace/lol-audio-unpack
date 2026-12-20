import { ServiceDisconnected, errorText, localizedError, type ErrorRecord } from '../shared/http';
import { t } from '../shared/i18n';
import type { BatchContext, Source } from './batch-model';
import type { Skin } from '../skins/skin-model';

type MusicResult = { skins: Skin[]; error?: never } | (ErrorRecord & { error: string; skins?: never });
type MusicRow = { skins: Skin[]; error?: never } | { error: () => string; skins?: never };

// 缓存每个模式的音乐皮肤。勾选、切换类型或调整皮肤时只需重新取交集。
export function batchMusic(api: BatchContext['api'], source: Source, changed: () => void) {
  const { scope, source_stamp } = source;
  const rows = new Map<string, MusicRow>();
  let request: string | undefined, controller: AbortController | undefined;

  function stop() {
    controller?.abort();
    controller = request = undefined;
  }

  function retry() {
    stop();
    for (const [id, row] of rows) if (row.error) rows.delete(id);
  }

  function check(groups: string[][]) {
    const next = JSON.stringify(groups);
    if (next === request) return;
    stop();
    request = next;
    const pending = groups.map((ids) => ids.filter((id) => !rows.has(id))).filter((ids) => ids.length);
    if (!pending.length) return;
    controller = new AbortController();
    scan(pending, controller.signal);
  }

  // 按英雄分批，同一头像下的普通和经典来源一起返回。
  async function scan(pending: string[][], signal: AbortSignal) {
    for (let i = 0; i < pending.length; i += 10) {
      if (signal.aborted) return;
      const ids = pending.slice(i, i + 10).flat();
      try {
        const targets = ids.map((id) => ({ id }));
        const result = (await api('batch-music', { scope, source_stamp, targets }, signal)) as Record<
          string,
          MusicResult
        >;
        if (signal.aborted) return;
        for (const id of ids) {
          const row = result[id];
          // 缓存保留结构化失败原因，语言变化时只重绘提示，不重新读取客户端。
          if (row?.error) rows.set(id, { error: () => localizedError(row) });
          else if (Array.isArray(row?.skins)) rows.set(id, { skins: row.skins });
          else rows.set(id, { error: () => t('未返回音乐查找结果', 'No music search results were returned.') });
        }
      } catch (error) {
        if (signal.aborted) return;
        if (error instanceof ServiceDisconnected) return stop();
        for (const id of pending.slice(i).flat()) rows.set(id, { error: () => errorText(error) });
        changed();
        return;
      }
      changed();
    }
  }

  return { check, get: (id: string) => rows.get(id), stop, retry };
}
