import { useEffect, useState } from 'react';
import { api } from '../shared/common';
import { ServiceDisconnected, errorText } from '../shared/http';
import { closeDialog, showDialog, DialogFooter } from '../shared/dialog';
import { t, useLanguage } from '../shared/i18n';
import { entryName } from '../shared/track-labels';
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
  useLanguage();
  const [found, setFound] = useState<Result[]>([]);
  const [skipped, setSkipped] = useState<{ entry: CatalogEntry; error: unknown }[]>([]);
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
          setSkipped((previous) => [...previous, { entry, error }]);
        }
        setChecked((count) => count + 1);
      }
      setDone(true);
    }
    void scan();
    return () => controller.abort();
  }, [queue, entryScope, id]);

  const matches = found.reduce((total, r) => total + r.hits.length, 0);
  const current = queue[checked] && entryName(queue[checked]);
  return (
    <>
      <div id="scan" className="muted">
        {done
          ? t(
              `已查 ${checked}/${queue.length} 个对象 · 找到 ${matches} 处 · 未核实 ${skipped.length} 个对象`,
              `Checked ${checked} of ${queue.length} · Found ${matches} · Unverified ${skipped.length}`,
            )
          : t(
              `正在查询 ${current} · ${checked}/${queue.length} · 已找到 ${matches} 处`,
              `Checking ${current} · ${checked}/${queue.length} · Found ${matches}`,
            )}
      </div>
      <div id="hits">
        {found.map(({ entry, hits }) => {
          const skins = [...new Set(hits.flatMap((h) => h.skins ?? []))];
          return (
            <div key={entry.id} className="info-card">
              <b>
                {entryName(entry)} · {hits.length}
                {t(' 个位置', hits.length === 1 ? ' location' : ' locations')}
              </b>
              <div className="mono">{hits.map((h) => basename(h.source)).join(t('、', ', '))}</div>
              {(skins.length ? skins : [undefined]).map((n) => (
                <button
                  key={n ?? 'all'}
                  className="btn btn-sec btn-xs"
                  onClick={() => {
                    closeDialog();
                    onChoose(entry, true, n, String(id));
                  }}
                >
                  {n === undefined ? t('查看媒体', 'View media') : t('皮肤 ', 'Skin ') + n}
                </button>
              ))}
            </div>
          );
        })}
      </div>
      <details id="skipped" hidden={!skipped.length}>
        <summary>{t('未核实的对象', 'Unverified entries')}</summary>
        {skipped.map(({ entry, error }) => (
          <p key={entry.id}>
            {entryName(entry)} · {errorText(error)}
          </p>
        ))}
      </details>
      <DialogFooter>
        <small>
          {t(
            '查询当前来源的全部对象和皮肤。关闭窗口即停止后续查询。',
            'Searching all entries and skins in this source. Close this dialog to stop.',
          )}
        </small>
        <button className="btn btn-sec" id="end" onClick={closeDialog}>
          {t('关闭', 'Close')}
        </button>
      </DialogFooter>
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
    () => t('查找媒体 ID ', 'Find media ID ') + id,
    <LocationSearch id={id} queue={queue} entryScope={entryScope} onChoose={onChoose} />,
  );
}
