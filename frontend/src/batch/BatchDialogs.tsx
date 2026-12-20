import { Icon } from '../shared/Icon';
import { LanguagePicker } from '../shared/LanguagePicker';
import { CopyNumber } from '../shared/dialog';
import { formatNumber, t } from '../shared/i18n';
import { errorText } from '../shared/http';
import { entryName } from '../shared/track-labels';
import { useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import { CopyWarning } from '../tasks/TaskWarnings';
import { batchFormats as formats, batchSamples as samples } from '../delivery/formats';
import { fileLabel, useExportPreview } from '../delivery/preview';
import { versionLabel } from '../settings/preferences';
import { targetMode, type BatchPayload, type Entry, type ObjectRange } from './batch-model';
import { batchActionLabel, modeText, targetCount } from '../tasks/task-view';
import { filterLabels, lobbyLabel, scopeHint } from './batch-labels';
import type { BatchRange } from './batch-range';

type DialogProps = {
  title: string;
  children: ReactNode;
  footer: ReactNode;
  apply: () => void;
  dismiss: () => void;
};

function Dialog({ title, children, footer, apply, dismiss }: DialogProps) {
  const ref = useRef<HTMLDialogElement>(null);
  useLayoutEffect(() => {
    const dialog = ref.current!;
    dialog.showModal();
    dialog.querySelector('textarea')?.focus();
  }, []);
  function close() {
    const dialog = ref.current!;
    // 用户确认后立即处理，同一页面内等原生 dialog 的离场动画结束再卸载。
    if (dialog.returnValue === 'apply') apply();
    Promise.allSettled(dialog.getAnimations().map((animation) => animation.finished)).then(dismiss);
  }
  return (
    <dialog className="batch-skins" ref={ref} onClose={close} aria-label={title}>
      <form method="dialog">
        <div className="modal-hd">
          <b>{title}</b>
          <LanguagePicker id="batch-language" />
          <button value="cancel" className="btn btn-ghost btn-sm" aria-label={t('关闭', 'Close')}>
            <Icon name="close" />
          </button>
        </div>
        <div className="modal-body">{children}</div>
        <div className="modal-ft">{footer}</div>
      </form>
    </dialog>
  );
}

function parseTargets(text: string, entries: Entry[]) {
  const found = new Set<string>();
  const problems: string[] = [];
  const tokens = new Set(text.split(/[\s，、,;；]+/).filter(Boolean));
  for (const token of tokens) {
    const [, prefix, raw] = token.match(/^(?:(map|hero|champion):)?(.*)$/i)!;
    const key = raw.toLowerCase();
    const matches = entries.filter((e) => {
      if (prefix && e.group !== (prefix.toLowerCase() === 'map' ? 'map' : 'champion')) return false;
      return (
        key === e.id.toLowerCase() ||
        (key !== '' && key === String(e.number ?? '')) ||
        (e.group === 'map' && key === e.id.slice(4))
      );
    });
    if (matches.length === 1) found.add(matches[0].id);
    else
      problems.push(
        token + (matches.length ? t('（编号有歧义）', ' (ambiguous ID)') : t('（未找到）', ' (not found)')),
      );
  }
  return { found, problems, names: entries.filter((e) => found.has(e.id)).map(entryName) };
}

export function PasteTargets({
  entries,
  add,
  dismiss,
}: {
  entries: Entry[];
  add: (ids: Set<string>) => void;
  dismiss: () => void;
}) {
  const [text, setText] = useState('');
  const { found, problems, names } = parseTargets(text, entries);
  const disabled = !found.size || !!problems.length;
  const separator = t('、', ', ');
  const count = formatNumber(names.length);
  return (
    <Dialog
      title={t('按 ID 添加对象', 'Add targets by ID')}
      dismiss={dismiss}
      apply={() => {
        if (!disabled) add(found);
      }}
      footer={
        <>
          <span className="batch-hint">{t('保留已选皮肤范围', 'Keeps your skin selection')}</span>
          <button value="apply" className="btn btn-primary" disabled={disabled}>
            {t('添加到已选', 'Add to selection')}
          </button>
        </>
      }
    >
      <span className="batch-hint">
        {t(
          '用空格、逗号或换行分隔。英雄编号和内部名只添加对应模式。编号重复时用 hero:11 或 map:11 区分。',
          'Separate IDs with spaces, commas or line breaks. Champion IDs and internal names add only the matching mode. Use hero:11 or map:11 if an ID matches both.',
        )}
      </span>
      <textarea
        className="input mono"
        rows={4}
        placeholder="Annie, Jade_Annie, map:11"
        aria-label={t('批量对象 ID', 'Batch target IDs')}
        value={text}
        onChange={(event) => setText(event.currentTarget.value)}
      />
      <div data-review="" role="status" className={'batch-hint' + (problems.length ? ' batch-error' : '')}>
        {text && t(`匹配 ${count} 项`, `${count} matched`) + (names.length ? ' · ' + names.join(separator) : '')}
        {!!problems.length && t('\n请修正 ', '\nCheck these IDs · ') + problems.join(separator)}
      </div>
    </Dialog>
  );
}

function TargetSummary({ item: { group, targets }, lobby }: { item: ObjectRange; lobby: boolean }) {
  const modes =
    group.length < 2
      ? ''
      : targets.length > 1
        ? t('含经典', 'Includes Classic')
        : targets[0].id === group[0].id
          ? t('仅普通模式', 'Standard only')
          : t('仅经典模式', 'Classic only');
  const scope =
    group[0].group !== 'champion' || lobby
      ? ''
      : targets.some((target) => target.skins)
        ? t('指定皮肤', 'Selected skins')
        : t('全部皮肤', 'All skins');
  return (
    <details>
      <summary>{[entryName(group[0]), modes, scope].filter(Boolean).join(' · ')}</summary>
      {targets.map(({ id, skins }) => {
        const mode = targetMode(group, id);
        const label =
          group[0].group !== 'champion' || lobby
            ? ''
            : skins
              ? t(' · 皮肤 ', ' · Skin IDs ') + skins.join(t('、', ', '))
              : t(' · 全部皮肤', ' · All skins');
        return (
          <div key={id} className="batch-hint">
            {(mode ? modeText(mode) + ' · ' : '') + id + label}
          </div>
        );
      })}
    </details>
  );
}

// 只看第一个目标的示例。它可能恰好没有匹配项，仍需允许其余已选目标正常提交。
function BatchPreview({ payload }: { payload: Extract<BatchPayload, { output: string }> }) {
  const { files, error } = useExportPreview(payload);
  if (error) {
    const reason = errorText(error);
    return (
      reason && (
        <div className="batch-error" role="alert">
          {t('无法预览路径 · ', 'Path preview unavailable · ') + reason}
          {error instanceof Error && 'requestId' in error && typeof error.requestId === 'string' && (
            <CopyNumber number={error.requestId} />
          )}
        </div>
      )
    );
  }
  return (
    <div className="batch-hint" role="status" id="batch-preview">
      {files && !files.length ? (
        t('首个对象没有匹配音频，暂无路径示例。', 'No matching audio in the first target to preview.')
      ) : (
        <>
          {t(
            '路径示例 · 中文自动命名',
            files && files.length > 1 ? 'Example paths · English names' : 'Example path · English names',
          )}
          {files ? (
            files.map((file) => (
              <div className="mono" key={file.suffix}>
                {fileLabel(payload.output, '', [file])}
              </div>
            ))
          ) : (
            <div className="mono">{fileLabel(payload.output, '')}</div>
          )}
        </>
      )}
    </div>
  );
}

export type Confirmation = { payload: BatchPayload; range: BatchRange };
type ConfirmProps = Confirmation & {
  library: string;
  label: string;
  busy: boolean;
  submit: () => void;
  dismiss: () => void;
};
export function ConfirmTask({ payload, range, library, label, busy, submit, dismiss }: ConfirmProps) {
  const title = t(
    '确认' + batchActionLabel(payload.action),
    {
      export: 'Confirm export',
      archive: 'Confirm archive',
      audit: 'Confirm audit',
    }[payload.action],
  );
  const isExport = 'format' in payload;
  const filter = payload.filter;
  const lobby = filter === 'category';
  return (
    <Dialog
      title={title}
      dismiss={dismiss}
      apply={submit}
      footer={
        <>
          <b>{t('共 ', '') + targetCount(range.selected.length)}</b>
          <button value="apply" data-submit-task="" className="btn btn-primary" disabled={busy}>
            {title}
          </button>
        </>
      }
    >
      <div>
        <b>{versionLabel(label)}</b>
      </div>
      {payload.action !== 'audit' && (
        <>
          <div>
            {t('音频内容', 'Audio')} ·{' '}
            {lobby
              ? t('仅英雄选人阶段的', 'Lobby only · ') + lobbyLabel('all')
              : filterLabels()[filter] + (payload.lobby ? t(' · 含', ' · Includes ') + lobbyLabel(filter) : '')}
          </div>
          {range.hasHero && (
            <div className="batch-hint">{scopeHint(payload.unique_only, lobby, range.includesMap)}</div>
          )}
        </>
      )}
      {range.failures
        .filter((f) => f.checked)
        .map((f) => (
          <div key={f.id} className="batch-error">
            {f.id} {t('音乐读取失败，本次不处理', 'was skipped because its music could not be read')} · {f.error()}
          </div>
        ))}
      <div className="batch-targets">
        {range.selected.map((item) => (
          <TargetSummary key={item.group[0].id} item={item} lobby={lobby} />
        ))}
      </div>
      {isExport && (
        <>
          <div>
            {formats[payload.format]}
            {payload.format !== 'wem' && ' · ' + samples[payload.sample_format]}
            {payload.group_type && t(' · 按类型', ' · By type')}
            {payload.group_event && t(' · 按事件', ' · By event')}
            {!payload.separate && (
              <div className="batch-hint">
                {t('本次所选范围内，相同的成品只导出一份。', 'Identical files in this batch are exported once.')}
              </div>
            )}
          </div>
          <CopyWarning options={payload} />
          <div>
            {t('导出到', 'Export to')}
            <div className="mono">{payload.output}</div>
            <BatchPreview payload={payload} />
          </div>
        </>
      )}
      {payload.action === 'audit' ? (
        <div className="batch-hint">
          {t(
            '只检查对应关系，不写入媒体库或导出文件。',
            'Checks event links without writing to the library or exporting files.',
          )}
        </div>
      ) : (
        <>
          <div>
            {isExport
              ? t('原件同时保留在媒体库', 'Originals also saved to the library')
              : batchActionLabel('archive')}
            <div className="mono">{library}</div>
          </div>
          <div className="batch-hint">
            {isExport && payload.hardlink
              ? t(
                  '原始文件与库内原件须在同一卷，共用一份数据。原地修改会影响原件。WAV 单独保存。',
                  'Hard links require the same drive as the library. In-place edits affect the original. WAV files are saved separately.',
                )
              : isExport
                ? t(
                    '媒体库保留原件，导出文件另占空间。',
                    'The library keeps the originals. Exports use additional space.',
                  )
                : t(
                    '相同内容只保存一份。可离线试听，之后按需导出。',
                    'Identical files are stored once. Listen offline or export them later.',
                  )}
          </div>
        </>
      )}
    </Dialog>
  );
}
