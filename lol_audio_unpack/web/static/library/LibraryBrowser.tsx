import { errorText } from '../shared/http';
import { useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { api } from '../shared/common';
import { showDialog } from '../shared/dialog';
import { settings } from '../settings/preferences';
import { LibraryDirectory, LibraryFilters, type Navigation } from './LibraryDirectory';
import { LibraryRows, type Table } from './LibraryRows';
import './favorites.css';

const root = createRoot(document.getElementById('favorites')!);

export function renderLibrary(navigation: Navigation, table: Table, sourceKey: number) {
  root.render(
    <div className="favorite-layout">
      <LibraryDirectory key={sourceKey} {...navigation} />
      <div className="favorite-content">
        <LibraryFilters {...navigation} />
        <LibraryRows {...table} />
      </div>
    </div>,
  );
}

type Usage = { count: number; bytes: number; warnings: string[] };

function formatUsage({ count, bytes, warnings }: Usage) {
  const scale = bytes >= 2 ** 30 ? 3 : bytes >= 2 ** 20 ? 2 : bytes >= 1024 ? 1 : 0;
  const size = (bytes / 1024 ** scale).toFixed(scale ? 2 : 0) + ' ' + ['B', 'KiB', 'MiB', 'GiB'][scale];
  return count.toLocaleString() + ' 份原件 · ' + size + (warnings.length ? ' · ' + warnings.join(' · ') : '');
}

function UsageDetails() {
  const [label, setLabel] = useState('正在统计原件…');
  useEffect(() => {
    const request = new AbortController();
    api('library-usage', {}, request.signal).then(
      (result: Usage) => setLabel(formatUsage(result)),
      (error) => {
        if (!request.signal.aborted) setLabel(errorText(error));
      },
    );
    return () => request.abort();
  }, []);
  return (
    <>
      <div>
        <b>本地媒体库</b>
        <p className="mono">{settings.library}</p>
        <p id="library-size">{label}</p>
      </div>
      <div>
        <b>默认导出目录</b>
        <p className="mono">{settings.output}</p>
      </div>
      <p>这里汇总已登记的原件大小，相同内容只计一次。索引、独立导出、版本核对基线独有的原件和文件系统开销另计。</p>
      <p>请保留完整的媒体库。备份收藏还需保留配置目录里的收藏记录。</p>
    </>
  );
}

export function storageUsage(openStorage: () => void) {
  const dialog = showDialog(
    '存储位置与用量',
    <UsageDetails />,
    <button
      id="storage-settings"
      className="btn btn-primary"
      onClick={() => {
        dialog.close();
        openStorage();
      }}
    >
      存储与导出设置
    </button>,
  );
}
