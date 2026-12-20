import { useLayoutEffect, useRef, useState } from 'react';
import { api, clearLibraryPortraits } from '../shared/common';
import { t, useLanguage } from '../shared/i18n';
import { localizedMessage } from '../shared/http';
import { cleanPath, directories } from '../shared/paths';
import { closeDialog, DialogFooter, PathField, problem, showDialog } from '../shared/dialog';
import { DeliveryFields, deliveryPreferences } from '../delivery/DeliveryFields';
import { OutputDevices } from '../player/OutputDevices';
import { commitPreferences, settings } from './preferences';
import { appearance } from '../shell/Studio';
import { Segments } from '../shared/Segments';
import { migrationView, OutputField, useOutput, type Boot } from './setup';
import type { TaskContext } from '../tasks/task-types';

type LibraryContext = Pick<TaskContext, 'blocked'>;
type SettingsContext = LibraryContext &
  Pick<TaskContext, 'openFolder'> & {
    refresh: (page: Page) => void;
  };

function LibraryDialog({ ctx }: { ctx: LibraryContext }) {
  useLanguage();
  const [root, setRoot] = useState('');
  const [pending, setPending] = useState(false);

  async function connect() {
    if (ctx.blocked())
      return problem(
        new Error(
          t(
            '请等当前任务结束后再打开其他媒体库',
            'Wait for the current task to finish before opening another library.',
          ),
        ),
      );
    setPending(true);
    try {
      await api('setup', { action: 'library', root: cleanPath(root) });
      // 跨库切换后旧的播放凭据和选择都应作废。仅本次刷新强制进入媒体库。
      history.replaceState({ openLibrary: true }, '');
      location.reload();
    } catch (error) {
      setPending(false);
      problem(error);
    }
  }

  return (
    <>
      <PathField
        label={t('媒体库或存储目录', 'Library or storage folder')}
        id="existing-library"
        value={root}
        onChange={setRoot}
        hint={t(
          '含 library.json 的目录，或它的存储目录',
          'Folder containing library.json, or its parent storage folder',
        )}
      />
      <p>
        {t(
          '以后将使用这里的媒体库和对应的默认导出目录。原目录中的文件会留在原处。收藏和设置仍由本机保存。',
          'This sets the library and its default export folder. Files in the previous location stay there. Favorites and settings remain on this computer.',
        )}
      </p>
      <DialogFooter>
        <button className="btn btn-sec" id="cancel-library" onClick={closeDialog}>
          {t('取消', 'Cancel')}
        </button>
        <button className="btn btn-primary" id="use-library" disabled={pending} onClick={connect}>
          {t('打开媒体库', 'Open library')}
        </button>
      </DialogFooter>
    </>
  );
}

export function openLibrary(ctx: LibraryContext) {
  showDialog(() => t('打开已有媒体库', 'Open existing library'), <LibraryDialog ctx={ctx} />);
}

type Page = 'general' | 'player' | 'delivery';
type Diagnostics = {
  level: 'error' | 'warning' | 'info' | 'debug';
  issue?: string;
  issue_type?: string;
  folder: string;
};
type ChoiceProps<K extends string> = {
  id: string;
  label: string;
  labels: Record<K, string>;
  value: K;
  onChange: (value: K) => void;
};

function Choice<K extends string>({ id, label, labels, value, onChange }: ChoiceProps<K>) {
  return (
    <div className="pref-choice">
      <span>{label}</span>
      <div className="seg" id={id} role="group" aria-label={label} data-value={value}>
        <Segments options={Object.entries(labels) as [K, string][]} value={value} onChange={onChange} />
      </div>
    </div>
  );
}

// 仅提交设置窗口负责的选项。输出设备即时生效，播放和布局也可在窗口打开期间独立改变。
function editablePreferences() {
  const {
    theme,
    color_mode,
    startup_source,
    adaptive_color,
    recent,
    hide_base,
    ignore_revision,
    open_browser,
    region,
    open_after_export,
    save_visible,
    save_preview,
  } = settings;
  return {
    theme,
    color_mode,
    startup_source,
    adaptive_color,
    recent,
    hide_base,
    ignore_revision,
    open_browser,
    region,
    open_after_export,
    save_visible,
    save_preview,
  };
}

type Draft = ReturnType<typeof editablePreferences>;
type Toggle = { [K in keyof Draft]: Draft[K] extends boolean ? K : never }[keyof Draft];

type Props = {
  ctx: SettingsContext;
  boot: Boot;
  logs: Diagnostics;
  profileDirectory: string;
  initialPage: Page;
  onSaved: () => void;
};

function SettingsDialog({ ctx, boot, logs, profileDirectory, initialPage, onSaved }: Props) {
  useLanguage();
  const pages = [
    ['general', t('工作台', 'Workbench')],
    ['player', t('播放器', 'Player')],
    ['delivery', t('存储与导出', 'Storage & export')],
  ] as const;
  const themes = { clean: t('清爽', 'Clean'), hextech: t('海克斯', 'Hextech') };
  const colorModes = { light: t('浅色', 'Light'), dark: t('深色', 'Dark'), auto: t('跟随系统', 'System') };
  const sources = {
    game: t('游戏目录', 'Game'),
    library: t('媒体库', 'Library'),
    last: t('上次使用', 'Last used'),
  };
  const levels = {
    error: t('错误', 'Error'),
    warning: t('警告', 'Warning'),
    info: t('信息', 'Info'),
    debug: t('调试', 'Debug'),
  };
  const logNotes = {
    error: t('仅记录失败和异常', 'Failures and exceptions only'),
    warning: t('包含任务冲突和部分完成', 'Includes task conflicts and partial results'),
    info: t('记录任务起止和重要操作', 'Records task start and finish times and key actions'),
    debug: t('额外记录请求耗时和处理阶段', 'Adds request timings and processing stages'),
  };
  const savingModes = {
    off: t('关闭', 'Off'),
    listen: t('试听', 'Playback'),
    browse: t('浏览', 'Browsing'),
    both: t('试听＋浏览', 'Both'),
  };
  const [root, setRoot] = useState(boot.custom);
  const output = useOutput(boot, root);
  const { value, invalid, moving } = output;
  const [page, setPage] = useState<Page>(invalid || boot.outputError ? 'delivery' : initialPage);
  const [draft, setDraft] = useState(editablePreferences);
  const [delivery, setDelivery] = useState(deliveryPreferences);
  const [level, setLevel] = useState(logs.level);
  const [pending, setPending] = useState(false);
  const submit = useRef<HTMLButtonElement>(null);
  const { theme, color_mode, adaptive_color } = draft;
  useLayoutEffect(() => {
    appearance({ theme, color_mode, adaptive_color });
  }, [theme, color_mode, adaptive_color]);
  // 取消、Esc、关闭或被其他弹窗替换时都恢复到最后一次保存的外观。
  useLayoutEffect(() => () => appearance(settings), []);
  const saving = draft.save_visible
    ? draft.save_preview
      ? 'both'
      : 'browse'
    : draft.save_preview
      ? 'listen'
      : 'off';

  function toggle(key: Toggle, id: string, label: string) {
    return (
      <label className="pref-option">
        <span>{label}</span>
        <input
          type="checkbox"
          role="switch"
          id={id}
          checked={draft[key]}
          onChange={(event) => setDraft({ ...draft, [key]: event.target.checked })}
        />
      </label>
    );
  }

  async function openLogs() {
    try {
      const info = await api('diagnostics', { prepare: true });
      await ctx.openFolder(info.folder);
    } catch (error) {
      problem(error);
    }
  }

  async function save() {
    if (ctx.blocked() && value !== boot.custom)
      return problem(
        new Error(
          t('请等当前任务结束后再更改存储位置', 'Wait for the current task to finish before changing storage.'),
        ),
      );
    setPending(true);
    try {
      if (level !== logs.level) await api('diagnostics', { level });
      await commitPreferences({ ...draft, ...delivery });
      if (!submit.current) appearance(settings);
      if (value !== boot.custom || boot.outputError) {
        const result = await api('setup', { action: 'output', root: value });
        if (result.moving) return migrationView(() => ctx.refresh('delivery'));
        if (settings.library !== result.paths.library) clearLibraryPortraits();
        Object.assign(settings, result.paths);
      }
      if (submit.current) closeDialog();
      onSaved();
    } catch (error) {
      setPending(false);
      problem(error);
    }
  }

  return (
    <div className="preferences">
      <nav aria-label={t('设置分类', 'Settings categories')}>
        <Segments
          options={pages}
          value={page}
          attribute="page"
          onChange={setPage}
          getControls={(key) => 'pref-' + key}
        />
      </nav>
      <section id="pref-general" hidden={page !== 'general'}>
        <Choice
          id="theme"
          label={t('外观', 'Theme')}
          labels={themes}
          value={draft.theme}
          onChange={(theme) => setDraft({ ...draft, theme })}
        />
        {theme === 'clean' && (
          <>
            <Choice
              id="color-mode"
              label={t('颜色模式', 'Color mode')}
              labels={colorModes}
              value={color_mode}
              onChange={(color_mode) => setDraft({ ...draft, color_mode })}
            />
            {toggle('adaptive_color', 'adaptive-color', t('跟随英雄和地图配色', 'Use champion and map colors'))}
          </>
        )}
        <Choice
          id="startup-source"
          label={t('启动时加载', 'Start with')}
          labels={sources}
          value={draft.startup_source}
          onChange={(startup_source) => setDraft({ ...draft, startup_source })}
        />
        {toggle('recent', 'show-recent', t('显示最近访问的 4 个对象', 'Show the four most recent entries'))}
        {toggle(
          'hide_base',
          'hide-default',
          t('默认隐藏与原皮共用的声音', 'Hide sounds shared with the base skin by default'),
        )}
        {toggle('ignore_revision', 'ignore-revision', t('忽略游戏版本修订号', 'Hide game revision numbers'))}
        {toggle(
          'open_browser',
          'open-browser',
          t('下次启动时自动打开浏览器', 'Open the browser automatically on startup'),
        )}
        <div className="log-options">
          <Choice
            id="log-level"
            label={t('日志等级', 'Log level')}
            labels={levels}
            value={level}
            onChange={setLevel}
          />
          <div className="line space">
            <small className="pref-note" id="log-note">
              {logNotes[level]}
            </small>
            {directories.desktop ? (
              <button id="open-logs" className="btn btn-sec btn-xs" onClick={openLogs}>
                {t('打开日志目录', 'Open log folder')}
              </button>
            ) : (
              <small className="mono">{logs.folder}</small>
            )}
          </div>
          {logs.issue && (
            <div className="error">
              {logs.issue_type
                ? localizedMessage('diagnostics_unavailable', logs.issue, { kind: logs.issue_type })
                : logs.issue}
            </div>
          )}
        </div>
      </section>
      <section id="pref-player" hidden={page !== 'player'}>
        <OutputDevices />
        {toggle('region', 'enable-region', t('显示 A/B 区间循环', 'Show A/B looping controls'))}
      </section>
      <section id="pref-delivery" hidden={page !== 'delivery'}>
        <OutputField boot={boot} value={root} onChange={setRoot} output={output} />
        <button className="btn btn-sec btn-xs" id="switch-library" onClick={() => openLibrary(ctx)}>
          {t('打开已有媒体库…', 'Open existing library…')}
        </button>
        <div>
          <Choice
            id="auto-save"
            label={t('自动保存到媒体库', 'Save originals to the library')}
            labels={savingModes}
            value={saving}
            onChange={(mode) =>
              setDraft({
                ...draft,
                save_visible: mode === 'browse' || mode === 'both',
                save_preview: mode === 'listen' || mode === 'both',
              })
            }
          />
          <small className="pref-note" id="auto-note">
            {draft.save_visible &&
              t(
                '滚动列表也会保存原件，可能占用较多空间。',
                'Scrolling the list will also save originals and may use more disk space.',
              )}
          </small>
        </div>
        <DeliveryFields values={delivery} onChange={setDelivery} />
        {directories.desktop &&
          toggle(
            'open_after_export',
            'open-after-export',
            t('导出完成后打开所在文件夹', 'Open the containing folder after export'),
          )}
        <div className="config-location">
          {t('配置与收藏', 'Settings and favorites')}
          <small className="mono">{profileDirectory}</small>
        </div>
      </section>
      <DialogFooter>
        <button className="btn btn-sec" id="cancel-settings" onClick={closeDialog}>
          {t('取消', 'Cancel')}
        </button>
        <button className="btn btn-primary" ref={submit} id="save" disabled={invalid || pending} onClick={save}>
          {moving ? t('保存并迁移', 'Save and move') : t('保存设置', 'Save settings')}
        </button>
      </DialogFooter>
    </div>
  );
}

export function openSettings(
  ctx: SettingsContext,
  boot: Boot,
  logs: Diagnostics,
  profileDirectory: string,
  page: Page,
  onSaved: () => void,
) {
  showDialog(
    () => t('设置', 'Settings'),
    <SettingsDialog
      ctx={ctx}
      boot={boot}
      logs={logs}
      profileDirectory={profileDirectory}
      initialPage={page}
      onSaved={onSaved}
    />,
  );
}
