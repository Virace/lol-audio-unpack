import { useLayoutEffect, useRef, useState } from 'react';
import { api, clearLibraryPortraits } from '../shared/common';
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
  const [root, setRoot] = useState('');
  const [pending, setPending] = useState(false);

  async function connect() {
    if (ctx.blocked()) return problem(new Error('请等当前任务结束后再打开其他媒体库'));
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
        label="媒体库或存储目录"
        id="existing-library"
        value={root}
        onChange={setRoot}
        hint="含 library.json 的目录，或它的存储目录"
      />
      <p>以后将使用这里的媒体库和对应的默认导出目录。原目录中的文件会留在原处。收藏和设置仍由本机保存。</p>
      <DialogFooter>
        <button className="btn btn-sec" id="cancel-library" onClick={closeDialog}>
          取消
        </button>
        <button className="btn btn-primary" id="use-library" disabled={pending} onClick={connect}>
          打开媒体库
        </button>
      </DialogFooter>
    </>
  );
}

export function openLibrary(ctx: LibraryContext) {
  showDialog('打开已有媒体库', <LibraryDialog ctx={ctx} />);
}

const pages = [
  ['general', '工作台'],
  ['player', '播放器'],
  ['delivery', '存储与导出'],
] as const;
const themes = { clean: '清爽', hextech: '海克斯' };
const colorModes = { light: '浅色', dark: '深色', auto: '跟随系统' };
const sources = { game: '游戏目录', library: '媒体库', last: '上次使用' };
const levels = { error: '错误', warning: '警告', info: '信息', debug: '调试' };
const logNotes = {
  error: '仅记录失败和异常',
  warning: '包含任务冲突和部分完成',
  info: '记录任务起止和重要操作',
  debug: '额外记录请求耗时和处理阶段',
};
const savingModes = { off: '关闭', listen: '试听', browse: '浏览', both: '试听＋浏览' };

type Page = (typeof pages)[number][0];
type Diagnostics = { level: keyof typeof levels; issue?: string; folder: string };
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
    if (ctx.blocked() && value !== boot.custom) return problem(new Error('请等当前任务结束后再更改存储位置'));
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
      <nav aria-label="设置分类">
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
          label="外观"
          labels={themes}
          value={draft.theme}
          onChange={(theme) => setDraft({ ...draft, theme })}
        />
        {theme === 'clean' && (
          <>
            <Choice
              id="color-mode"
              label="颜色模式"
              labels={colorModes}
              value={color_mode}
              onChange={(color_mode) => setDraft({ ...draft, color_mode })}
            />
            {toggle('adaptive_color', 'adaptive-color', '跟随英雄和地图配色')}
          </>
        )}
        <Choice
          id="startup-source"
          label="启动时加载"
          labels={sources}
          value={draft.startup_source}
          onChange={(startup_source) => setDraft({ ...draft, startup_source })}
        />
        {toggle('recent', 'show-recent', '显示最近访问的 4 个对象')}
        {toggle('hide_base', 'hide-default', '默认隐藏与原皮共用的声音')}
        {toggle('ignore_revision', 'ignore-revision', '忽略游戏版本修订号')}
        {toggle('open_browser', 'open-browser', '下次启动时自动打开浏览器')}
        <div className="log-options">
          <Choice id="log-level" label="日志等级" labels={levels} value={level} onChange={setLevel} />
          <div className="line space">
            <small className="pref-note" id="log-note">
              {logNotes[level]}
            </small>
            {directories.desktop ? (
              <button id="open-logs" className="btn btn-sec btn-xs" onClick={openLogs}>
                打开日志目录
              </button>
            ) : (
              <small className="mono">{logs.folder}</small>
            )}
          </div>
          {logs.issue && <div className="error">{logs.issue}</div>}
        </div>
      </section>
      <section id="pref-player" hidden={page !== 'player'}>
        <OutputDevices />
        {toggle('region', 'enable-region', '显示 A/B 区间循环')}
      </section>
      <section id="pref-delivery" hidden={page !== 'delivery'}>
        <OutputField boot={boot} value={root} onChange={setRoot} output={output} />
        <button className="btn btn-sec btn-xs" id="switch-library" onClick={() => openLibrary(ctx)}>
          打开已有媒体库…
        </button>
        <div>
          <Choice
            id="auto-save"
            label="自动保存到媒体库"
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
            {draft.save_visible && '滚动列表也会保存原件，可能占用较多空间。'}
          </small>
        </div>
        <DeliveryFields values={delivery} onChange={setDelivery} />
        {directories.desktop && toggle('open_after_export', 'open-after-export', '导出完成后打开所在文件夹')}
        <div className="config-location">
          配置与收藏<small className="mono">{profileDirectory}</small>
        </div>
      </section>
      <DialogFooter>
        <button className="btn btn-sec" id="cancel-settings" onClick={closeDialog}>
          取消
        </button>
        <button className="btn btn-primary" ref={submit} id="save" disabled={invalid || pending} onClick={save}>
          {moving ? '保存并迁移' : '保存设置'}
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
    '设置',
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
