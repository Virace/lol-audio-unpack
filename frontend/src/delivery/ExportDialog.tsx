import { useMemo, useRef, useState } from 'react';
import { errorText } from '../shared/http';
import { formatNumber, t } from '../shared/i18n';
import { cleanPath } from '../shared/paths';
import { fileLabel, useExportPreview } from './preview';
import { DeliveryFields, deliveryPreferences } from './DeliveryFields';
import {
  clearProblem,
  closeDialog,
  CopyNumber,
  DialogFooter,
  PathField,
  problem,
  showDialog,
  toast,
} from '../shared/dialog';
import { useExportAvailability } from '../tasks/ExportButton';
import { formats, type ExportFormat, type SampleFormat } from './formats';
import { persist, settings } from '../settings/preferences';
import type { Task } from '../tasks/task-types';
import { canSaveOne, organizedOptions, selectionLabel } from '../tasks/task-view';
import { CopyWarning, copyWarnings } from '../tasks/TaskWarnings';
import type { SelectionItem as Item } from '../shared/track-types';

type Layout = ReturnType<typeof organizedOptions> & { format: ExportFormat };
type ExportOptions = Layout & {
  sample_format: SampleFormat;
  save_as?: boolean;
  hardlink?: boolean;
  filename?: string;
};

function exportItems(tracks: Item[]) {
  return tracks.map(({ scope, stamp, id, source, preferred }) => ({ scope, stamp, id, source, preferred }));
}

function selectionPayload(items: Item[], output: string, options: ExportOptions) {
  const label = selectionLabel(options.format, items.length);
  return { kind: 'selection', action: 'export', label, items, output, ...options } as const;
}

type Selection = ReturnType<typeof selectionPayload>;
type ExportContext = {
  task: Task | null;
  allowed: (count: number) => boolean;
  start: (payload: Selection) => Promise<unknown>;
  independent: (payload: Selection, taskId: string) => Promise<unknown>;
};

export async function quickWav(ctx: ExportContext, tracks: Item[]) {
  if (!tracks.length) return;
  try {
    await ctx.start(
      selectionPayload(exportItems(tracks), settings.output, {
        format: 'wav',
        sample_format: settings.sample_format,
        ...organizedOptions(true, false, settings),
      }),
    );
  } catch (error) {
    problem(error);
  }
}

type Destination = { alternate: boolean; path: string; keepFolders: boolean; withVersion: boolean };
type DestinationProps = {
  alongside: boolean;
  values: Destination;
  onChange: (destination: Destination) => void;
};

function DestinationFields({ alongside, values, onChange }: DestinationProps) {
  const { alternate, path, keepFolders, withVersion } = values;
  return (
    <>
      <div className="line wrap" hidden={alongside}>
        <label>
          <input
            name="destination-type"
            type="radio"
            checked={!alternate}
            id="default-output"
            onChange={() => onChange({ ...values, alternate: false })}
          />
          {t('默认导出目录', 'Default export folder')}
        </label>
        <label>
          <input
            name="destination-type"
            type="radio"
            checked={alternate}
            id="other-output"
            onChange={() => onChange({ ...values, alternate: true })}
          />
          {t('另存到其他目录', 'Save elsewhere')}
        </label>
      </div>
      <div id="other-path" hidden={!alternate}>
        {alongside && (
          <p>
            {t(
              '批量任务继续运行。请选择与批量输出、媒体库互不包含的目录。',
              'The batch will keep running. Choose a folder outside the batch output and library folders. It must not contain either folder.',
            )}
          </p>
        )}
        <PathField
          label={t('导出目录（仅本次）', 'Export folder for this task')}
          id="destination"
          value={path}
          hint={t('输入或粘贴完整的本机目录', 'Enter or paste the full local path')}
          onChange={(path) => onChange({ ...values, path })}
        />
        <div className="line wrap save-choices">
          <label>
            <input
              type="checkbox"
              id="keep-folders"
              checked={keepFolders}
              onChange={(event) => onChange({ ...values, keepFolders: event.target.checked })}
            />
            {t('保留目录结构', 'Keep folder structure')}
          </label>
          <label>
            <input
              type="checkbox"
              id="add-version"
              checked={withVersion}
              onChange={(event) => onChange({ ...values, withVersion: event.target.checked })}
            />
            {t('加入游戏版本号', 'Include game version')}
          </label>
        </div>
      </div>
    </>
  );
}

type Props = { ctx: ExportContext; items: Item[]; initialFormat: ExportFormat; alongside?: string };

function ExportDialog({ ctx, items, initialFormat, alongside }: Props) {
  const [destination, setDestination] = useState<Destination>({
    alternate: !!alongside,
    path: '',
    keepFolders: false,
    withVersion: false,
  });
  const [preferences, setPreferences] = useState(() => deliveryPreferences(initialFormat));
  const [filename, setFilename] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const submit = useRef<HTMLButtonElement>(null);
  const { blocked, singleSave, singleAllowed, taskId } = useExportAvailability();
  const allowed = alongside ? singleSave && singleAllowed && taskId === alongside : !blocked;
  const retainOriginals = useMemo(() => items.some((item) => !item.scope.library), [items]);
  const single = items.length === 1;
  const { alternate, keepFolders, withVersion, path } = destination;
  const root = alternate ? cleanPath(path) : settings.output;
  const { format, group_type, group_event, sample_format } = preferences;
  const organized = !alternate || keepFolders;
  const includeVersion = alternate && withVersion;
  const layout = useMemo(
    () => ({
      format,
      ...organizedOptions(organized, includeVersion, { group_type, group_event: !alongside && group_event }),
    }),
    [format, organized, includeVersion, group_type, group_event, alongside],
  );
  // 多选时只取首条做示例。平铺大厅文件的前缀取决于整个清单是否跨英雄。
  const request = useMemo(() => {
    const item = items[0];
    const hero = item.scope.champion;
    const prefix_lobby = !!hero && items.some(({ scope }) => scope.champion && hero !== scope.champion);
    return { item, ...layout, prefix_lobby };
  }, [items, layout]);
  const { files, error } = useExportPreview(request);
  const disabled = submitting || !allowed || !root || (single && !files?.length);
  const preview = fileLabel(root, filename, files);
  const previewError = error ? errorText(error) : '';
  const hardlink = !alongside && format !== 'wav' && preferences.hardlink;
  const merge = !single && !layout.group_event;

  async function send() {
    if (disabled) return;
    clearProblem();
    const payload = selectionPayload(items, root, {
      ...layout,
      sample_format,
      hardlink,
      save_as: alternate,
      filename: single ? filename.trim() : undefined,
    });
    setSubmitting(true);
    try {
      if (alongside) await ctx.independent(payload, alongside);
      else await ctx.start(payload);
      void persist(preferences);
      if (submit.current) closeDialog();
    } catch (error) {
      problem(error);
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="export-form">
      <DestinationFields alongside={!!alongside} values={destination} onChange={setDestination} />
      {single && (
        <label className="field" htmlFor="filename">
          {t('文件名（可选）', 'File name (optional)')}
          <input
            className="input"
            id="filename"
            placeholder={
              organized || includeVersion
                ? t('可写一句台词或备注', 'Enter a voice line or note')
                : fileLabel('', '', files)
            }
            value={filename}
            onChange={(event) => setFilename(event.target.value)}
          />
        </label>
      )}
      {root && preview && (
        <small id="export-path" role="status">
          {files && (single ? t('保存到', 'Save to') : t('路径示例', 'Example path'))}
          <span className="mono">{preview}</span>
        </small>
      )}
      {previewError && (
        <small className="error" role="alert">
          {!single && t('首条路径无法预览。', 'The first path could not be previewed. ')}
          {previewError}
          {error instanceof Error && 'requestId' in error && typeof error.requestId === 'string' && (
            <CopyNumber number={error.requestId} />
          )}
        </small>
      )}
      <small id="export-rule" hidden={!merge && !copyWarnings(layout).length}>
        <CopyWarning options={layout} />
        {merge &&
          t(
            '相同成品只写一份，完成后可查看合并数量和对应文件。',
            'Identical files are saved once. The task report lists the files and how many were merged.',
          )}
      </small>
      {retainOriginals && (
        <small className="export-library">
          {t('原件同时保留在本地媒体库', 'Originals also saved in')}
          <span className="mono">{settings.library}</span>
        </small>
      )}
      <details>
        <summary id="advanced">
          {t('高级设置', 'Advanced')} · {formats[format]}
          {hardlink && t(' · 硬链接', ' · Hard links')}
        </summary>
        <DeliveryFields
          values={preferences}
          onChange={setPreferences}
          exporting
          organized={organized}
          alongside={!!alongside}
        />
        <small>
          {t(
            '导出后记住格式设置。另存目录和路径选项仅本次有效。',
            'Format settings are saved after export. The alternate folder and path options apply only to this task.',
          )}
        </small>
      </details>
      <DialogFooter>
        <button className="btn btn-sec" id="back" onClick={closeDialog}>
          {t('取消', 'Cancel')}
        </button>
        <button
          className="btn btn-primary"
          id="send"
          ref={submit}
          onClick={send}
          disabled={disabled}
          title={
            allowed || submitting
              ? ''
              : t('任务已变化，请关闭后重新打开导出', 'The task has changed. Close and reopen the export dialog.')
          }
        >
          {t('导出', 'Export')}
        </button>
      </DialogFooter>
    </div>
  );
}

export function deliver(
  ctx: ExportContext,
  tracks: Item[],
  format: ExportFormat,
  picked = false,
  favorites = false,
) {
  if (!tracks.length) return;
  if (!ctx.allowed(tracks.length))
    return toast(
      t(
        '请等待当前任务结束。批量期间可右键单独另存一条声音。',
        'Wait for the current task to finish. During a batch, right-click a track to save it separately.',
      ),
    );
  const alongside = canSaveOne(ctx.task) ? ctx.task?.id : undefined;
  const count = tracks.length;
  const title = () => {
    if (alongside) return t('单条另存为', 'Save track as');
    const n = formatNumber(count);
    if (favorites)
      return t(`从媒体库导出 ${n} 条`, `Export ${n} ${count === 1 ? 'track' : 'tracks'} from the library`);
    if (picked) return t(`导出所选 ${n} 条`, `Export ${n} selected ${count === 1 ? 'track' : 'tracks'}`);
    return t('导出当前音频', 'Export current track');
  };
  showDialog(
    title,
    <ExportDialog ctx={ctx} items={exportItems(tracks)} initialFormat={format} alongside={alongside} />,
  );
}
