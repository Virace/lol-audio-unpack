import { useEffect, useMemo, useRef, useState } from 'react';
import { api } from '../shared/common';
import { cleanPath, displayFolder } from '../shared/paths';
import { DeliveryFields, deliveryPreferences } from './DeliveryFields';
import { clearProblem, closeDialog, DialogFooter, PathField, problem, showDialog, toast } from '../shared/dialog';
import { useExportAvailability } from '../tasks/ExportButton';
import { formats, type ExportFormat, type SampleFormat } from './formats';
import { persist, settings } from '../settings/preferences';
import type { Task } from '../tasks/task-types';
import { canSaveOne, organizedOptions } from '../tasks/task-view';
import { CopyWarning, copyWarnings } from '../tasks/TaskWarnings';
import type { SelectionItem as Item } from '../shared/track-types';

type Layout = ReturnType<typeof organizedOptions> & { format: ExportFormat };
type ExportOptions = Layout & {
  sample_format: SampleFormat;
  save_as?: boolean;
  hardlink?: boolean;
  filename?: string;
};
type FileName = { folder: string; stem: string; suffix: string };

function exportItems(tracks: Item[]) {
  return tracks.map(({ scope, stamp, id, source, preferred }) => ({ scope, stamp, id, source, preferred }));
}

function selectionPayload(items: Item[], output: string, options: ExportOptions) {
  const label = '导出 ' + formats[options.format] + ' · ' + items.length + ' 条';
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

// 只有单条需要服务端核对命名。路径、备注、采样格式和硬链接不影响目录结构，修改时复用结果。
function useFileNames(item: Item | undefined, layout: Layout) {
  const [preview, setPreview] = useState<{ item: Item; layout: Layout; files: FileName[] }>();
  useEffect(() => {
    if (!item) return;
    const controller = new AbortController();
    const { signal } = controller;
    api('export-preview', { item, ...layout }, signal)
      .then((files) => {
        if (signal.aborted) return;
        clearProblem();
        setPreview({ item, layout, files });
      })
      .catch((error) => {
        if (signal.aborted) return;
        setPreview({ item, layout, files: [] });
        problem(error);
      });
    return () => controller.abort();
  }, [item, layout]);

  // 切换格式后的首次渲染就让旧预览失效，避免提交尚未核实的名称。
  return preview && preview.item === item && preview.layout === layout ? preview.files : undefined;
}

function fileLabel(root: string, filename: string, files?: FileName[]) {
  if (!files) return '正在确认文件名…';
  if (!files.length) return '';
  const first = files[0];
  const name = filename.trim().replace(/\.(wem|ogg|wav)$/i, '') || first.stem;
  const matching = files.filter((file) => file.folder === first.folder);
  const suffix = matching.map((file) => file.suffix).join(' / ');
  const more = files.length > matching.length ? '（共 ' + files.length + ' 个文件）' : '';
  const label = name + suffix + more;
  return root ? displayFolder(displayFolder(root, first.folder), label) : label;
}

function directoryLabel(root: string, layout: Layout) {
  const groups = [layout.organized && '按语言、对象和皮肤整理', layout.include_version && '按游戏版本分目录'];
  return root + '（' + groups.filter(Boolean).join('，') + '）';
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
          默认导出目录
        </label>
        <label>
          <input
            name="destination-type"
            type="radio"
            checked={alternate}
            id="other-output"
            onChange={() => onChange({ ...values, alternate: true })}
          />
          另存到其他目录
        </label>
      </div>
      <div id="other-path" hidden={!alternate}>
        {alongside && <p>批量任务继续运行。请选择与批量输出、媒体库互不包含的目录。</p>}
        <PathField
          label="导出目录（仅本次）"
          id="destination"
          value={path}
          hint="输入或粘贴完整的本机目录"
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
            保留目录结构
          </label>
          <label>
            <input
              type="checkbox"
              id="add-version"
              checked={withVersion}
              onChange={(event) => onChange({ ...values, withVersion: event.target.checked })}
            />
            加入游戏版本号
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
  const files = useFileNames(single ? items[0] : undefined, layout);
  const disabled = submitting || !allowed || !root || (single && !files?.length);
  // 平铺另存时目录已在输入框中，自动文件名直接显示在文件名栏。
  const previewRoot = organized || includeVersion ? root : '';
  const preview = single ? fileLabel(previewRoot, filename, files) : directoryLabel(previewRoot, layout);
  const hardlink = !alongside && format !== 'wav' && preferences.hardlink;
  const merge = !single && !layout.group_event;

  async function send() {
    if (disabled) return;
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
          文件名（可选）
          <input
            className="input"
            id="filename"
            placeholder={previewRoot ? '可写一句台词或备注' : preview}
            title={previewRoot ? undefined : preview}
            value={filename}
            onChange={(event) => setFilename(event.target.value)}
          />
        </label>
      )}
      {previewRoot && preview && (
        <small id="export-path" role="status">
          {(!single || files) && '保存到'}
          <span className="mono">{preview}</span>
        </small>
      )}
      <small id="export-rule" hidden={!merge && !copyWarnings(layout).length}>
        <CopyWarning options={layout} />
        {merge && '相同成品只写一份，完成后可查看合并数量和对应文件。'}
      </small>
      {retainOriginals && (
        <small className="export-library">
          原件同时保留在本地媒体库<span className="mono">{settings.library}</span>
        </small>
      )}
      <details>
        <summary id="advanced">
          高级设置 · {formats[format]}
          {hardlink && ' · 硬链接'}
        </summary>
        <DeliveryFields
          values={preferences}
          onChange={setPreferences}
          exporting
          organized={organized}
          alongside={!!alongside}
        />
        <small>导出后记住格式设置。另存目录和路径选项仅本次有效。</small>
      </details>
      <DialogFooter>
        <button className="btn btn-sec" id="back" onClick={closeDialog}>
          取消
        </button>
        <button
          className="btn btn-primary"
          id="send"
          ref={submit}
          onClick={send}
          disabled={disabled}
          title={allowed || submitting ? '' : '任务已变化，请关闭后重新打开导出'}
        >
          导出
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
  if (!ctx.allowed(tracks.length)) return toast('请等待当前任务结束。批量期间可右键单独另存一条声音。');
  const alongside = canSaveOne(ctx.task) ? ctx.task?.id : undefined;
  const title = alongside
    ? '单条另存为'
    : favorites
      ? '从媒体库导出 ' + tracks.length + ' 条'
      : picked
        ? '导出所选 ' + tracks.length + ' 条'
        : '导出当前音频';
  showDialog(
    title,
    <ExportDialog ctx={ctx} items={exportItems(tracks)} initialFormat={format} alongside={alongside} />,
  );
}
