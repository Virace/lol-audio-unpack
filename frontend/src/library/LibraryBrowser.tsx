import { errorText } from '../shared/http';
import { useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { api } from '../shared/common';
import { closeDialog, DialogFooter, showDialog } from '../shared/dialog';
import { formatNumber, t, uiLocale, useLanguage } from '../shared/i18n';
import { settings } from '../settings/preferences';
import { LibraryDirectory, LibraryFilters, type Navigation } from './LibraryDirectory';
import { LibraryRows, type Table } from './LibraryRows';
import { warningText, type LibraryWarnings } from './library-query';
import './favorites.css';

const root = createRoot(document.getElementById('favorites')!);

type Results = Omit<Table, 'message' | 'count'> & {
  total: number;
  warnings: LibraryWarnings;
  loadError: unknown;
};
type LibraryView = { navigation: Navigation; table: Results; sourceKey: number };

function resultCount(table: Results, favorites: boolean, message: string) {
  if (table.loading) return t('正在读取…', 'Loading…');
  if (table.empty === 'error') return message ? t('读取失败', 'Could not load') : '';
  const count = formatNumber(table.total);
  return favorites
    ? count + t(' 条收藏', table.total === 1 ? ' favorite' : ' favorites')
    : count + t(' 条', table.total === 1 ? ' track' : ' tracks');
}

// 语言变化只刷新展示，不触发目录查询、重算勾选或替换播放队列里的行。
function LibraryBrowser({ navigation, table, sourceKey }: LibraryView) {
  useLanguage();
  const message = table.loadError ? errorText(table.loadError) : warningText(table.warnings);
  const count = resultCount(table, navigation.filters.starred, message);
  return (
    <div className="favorite-layout">
      <LibraryDirectory key={sourceKey} {...navigation} />
      <div className="favorite-content">
        <LibraryFilters {...navigation} />
        <LibraryRows {...table} count={count} message={message} />
      </div>
    </div>
  );
}

export function renderLibrary(navigation: Navigation, table: Results, sourceKey: number) {
  root.render(<LibraryBrowser navigation={navigation} table={table} sourceKey={sourceKey} />);
}

type Usage = LibraryWarnings & { count: number; bytes: number };

function formatUsage(usage: Usage) {
  const { count, bytes } = usage;
  const scale = bytes >= 2 ** 30 ? 3 : bytes >= 2 ** 20 ? 2 : bytes >= 1024 ? 1 : 0;
  const digits = scale ? 2 : 0;
  const size = (bytes / 1024 ** scale).toLocaleString(uiLocale(), {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
  const originals = formatNumber(count) + t(' 份原件', count === 1 ? ' original' : ' originals');
  return [originals, size + ' ' + ['B', 'KiB', 'MiB', 'GiB'][scale], warningText(usage)]
    .filter(Boolean)
    .join(' · ');
}

function UsageDetails({ openStorage }: { openStorage: () => void }) {
  useLanguage();
  const [result, setResult] = useState<{ usage: Usage } | { error: unknown }>();
  useEffect(() => {
    const request = new AbortController();
    api('library-usage', {}, request.signal).then(
      (usage: Usage) => setResult({ usage }),
      (error) => {
        if (!request.signal.aborted) setResult({ error });
      },
    );
    return () => request.abort();
  }, []);
  return (
    <>
      <div>
        <b>{t('本地媒体库', 'Local library')}</b>
        <p className="mono">{settings.library}</p>
        <p id="library-size" role="status">
          {!result
            ? t('正在统计原件…', 'Counting originals…')
            : 'usage' in result
              ? formatUsage(result.usage)
              : errorText(result.error)}
        </p>
      </div>
      <div>
        <b>{t('默认导出目录', 'Default export folder')}</b>
        <p className="mono">{settings.output}</p>
      </div>
      <p>
        {t(
          '这里汇总已登记的原件大小，相同内容只计一次。索引、独立导出、版本核对基线独有的原件和文件系统开销另计。',
          'The total counts each saved original once. It excludes indexes, exported files, originals saved only for version comparisons, and file system overhead.',
        )}
      </p>
      <p>
        {t(
          '请保留完整的媒体库。备份收藏还需保留配置目录里的收藏记录。',
          'Keep the entire library together. To back up your favorites, also keep the favorites records in the configuration folder.',
        )}
      </p>
      <DialogFooter>
        <button
          id="storage-settings"
          className="btn btn-primary"
          onClick={() => {
            closeDialog();
            openStorage();
          }}
        >
          {t('存储与导出设置', 'Storage & export settings')}
        </button>
      </DialogFooter>
    </>
  );
}

export function storageUsage(openStorage: () => void) {
  showDialog(() => t('存储位置与用量', 'Storage and usage'), <UsageDetails openStorage={openStorage} />);
}
