import { useEffect, useState } from 'react';
import { api } from '../shared/common';
import { ServiceDisconnected, errorText } from '../shared/http';
import { closeDialog, showDialog } from '../shared/dialog';
import { basename } from './catalog';
import type { CatalogEntry } from './FindRoster';
import type { TrackScope } from '../shared/track-types';

type Hit = { skins?: number[]; source: string };
type Result = { entry: CatalogEntry; hits: Hit[] };
type Props = {
  id: number;
  queue: CatalogEntry[];
  entryScope(entry: CatalogEntry): TrackScope;
  onChoose(entry: CatalogEntry, reveal: boolean, skin?: number, media?: string): void;
};

function LocationSearch({ id, queue, entryScope, onChoose }: Props) {
  const [found, setFound] = useState<Result[]>([]);
  const [skipped, setSkipped] = useState<string[]>([]);
  const [checked, setChecked] = useState(0);
  const [done, setDone] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    async function scan() {
      for (const entry of queue) {
        try {
          const hits: Hit[] = await api('locate', { scope: entryScope(entry), id }, signal);
          if (signal.aborted) return;
          if (hits.length) setFound((previous) => [...previous, { entry, hits }]);
        } catch (error) {
          if (signal.aborted) return;
          if (error instanceof ServiceDisconnected) break;
          setSkipped((previous) => [...previous, entry.name + ' · ' + errorText(error)]);
        }
        setChecked((count) => count + 1);
      }
      setDone(true);
    }
    void scan();
    return () => controller.abort();
  }, [queue, entryScope, id]);

  const matches = found.reduce((total, r) => total + r.hits.length, 0);
  return (
    <>
      <div id="scan" className="muted">
        {done
          ? '已查 ' +
            checked +
            '/' +
            queue.length +
            ' 个对象 · 找到 ' +
            matches +
            ' 处 · 未核实 ' +
            skipped.length +
            ' 个对象'
          : '正在查询 ' +
            queue[checked]?.name +
            ' · ' +
            checked +
            '/' +
            queue.length +
            ' · 已找到 ' +
            matches +
            ' 处'}
      </div>
      <div id="hits">
        {found.map(({ entry, hits }) => {
          const skins = [...new Set(hits.flatMap((h) => h.skins ?? []))];
          return (
            <div key={entry.id} className="info-card">
              <b>
                {entry.name} · {hits.length} 个位置
              </b>
              <div className="mono">{hits.map((h) => basename(h.source)).join('、')}</div>
              {(skins.length ? skins : [undefined]).map((n) => (
                <button
                  key={n ?? 'all'}
                  className="btn btn-sec btn-xs"
                  onClick={() => {
                    closeDialog();
                    onChoose(entry, true, n, String(id));
                  }}
                >
                  {n === undefined ? '查看媒体' : '皮肤 ' + n}
                </button>
              ))}
            </div>
          );
        })}
      </div>
      <details id="skipped" hidden={!skipped.length}>
        <summary>未核实的对象</summary>
        {skipped.map((message, i) => (
          <p key={i}>{message}</p>
        ))}
      </details>
    </>
  );
}

export function showLocationSearch(
  id: number,
  entries: CatalogEntry[],
  current: CatalogEntry,
  entryScope: Props['entryScope'],
  onChoose: Props['onChoose'],
) {
  const queue = entries.toSorted(
    (a, b) =>
      Number(b === current) - Number(a === current) || Number(b.group === 'map') - Number(a.group === 'map'),
  );
  showDialog(
    '查找媒体 ID ' + id,
    <LocationSearch id={id} queue={queue} entryScope={entryScope} onChoose={onChoose} />,
    <>
      <small>查询当前来源的全部对象和皮肤。关闭窗口即停止后续查询。</small>
      <button className="btn btn-sec" id="end" onClick={closeDialog}>
        关闭
      </button>
    </>,
  );
}
