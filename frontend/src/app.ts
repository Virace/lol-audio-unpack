import { ServiceDisconnected, errorText, type ErrorRecord } from './shared/http';
import { languagePreference, setLanguage, t } from './shared/i18n';
import { namingNote, restoreLanguage } from './shared/LanguagePicker';
import { directories } from './shared/paths';
import type { Task } from './tasks/task-types';
import type { Source } from './shared/game-source';
import type { SelectionItem } from './shared/track-types';
import type { ExportFormat } from './delivery/formats';
import type { Boot } from './settings/setup';
import { closeDialog } from './shared/dialog';
import { appearance } from './shell/Studio';
import { $, api, problem, setPortraitSource, toast } from './shared/common';
import { chooseClient, migrationView } from './settings/setup';
import { openLibrary, openSettings } from './settings/SettingsDialog';
import { quickWav, deliver } from './delivery/ExportDialog';
import { renderShell } from './shell/Shell';
import { changePage, mode, searchMode, type Mode } from './shared/navigation';
import { taskController } from './tasks/task-controller';
import { mountBatch, leaveBatch, showHistory } from './batch/batch';
import { mountFind, showFavorites, gameEntry, resumeGame } from './find/find';
import { playSourceDial } from './shell/source-dial';
import { settings, loadSettings, persist } from './settings/preferences';
import { setFavorites, archiveFavorites, refreshLibrary, prepareLibrary, libraryEntry } from './library/favorites';
import { revealChange } from './shared/interaction';
import './shared/controls';

let connecting = false;
let message: ErrorRecord | undefined;
let boot: Boot & { moving?: boolean }, profileDirectory: string;
const host = {
  source: null as Source | null,
  task: null as Task | null,
  settings,
  api,
  toast,
  choose,
  pick,
  openFolder,
  openGameSource: connectGame,
  openLibrarySource,
  quickWav: (tracks: SelectionItem[]): Promise<void> => quickWav(ctx, tracks),
  deliver: (tracks: SelectionItem[], format: ExportFormat, picked?: boolean, favorites?: boolean): void =>
    deliver(ctx, tracks, format, picked, favorites),
  save,
  history: () => {
    if (mode !== 'batch') switchMode('batch');
    showHistory();
  },
  showLibrary: () => enterLibrary(),
  refresh: preferences,
};
const tasks = taskController(host, () => mode === 'batch');
const ctx = Object.assign(host, tasks.commands);

function render() {
  renderShell({
    mode,
    source: ctx.source,
    connecting,
    message,
    save,
    choose,
    preferences,
    openLibrary: () => openLibrary(ctx),
    openGameSource: connectGame,
    openLibrarySource,
    openFind,
    openBatch,
    retry: () => (mode === 'welcome' ? init() : tasks.poll()),
  });
}

function save(changes: Partial<typeof settings> = {}) {
  Object.assign(settings, changes);
  document.body.classList.toggle('dense', settings.dense);
  render();
  return persist();
}
async function pick(kind: string): Promise<string> {
  try {
    return await api('pick', { kind });
  } catch (error) {
    problem(error);
    return '';
  }
}

async function openFolder(path: string, file?: string) {
  try {
    await api('folder', { path, file });
  } catch (error) {
    problem(error);
  }
}

function switchMode(next: Exclude<Mode, 'welcome'>, manual = false) {
  const previous = mode;
  const sourceChanged = next !== searchMode;
  changePage(next);
  if (previous === 'batch' && next !== 'batch') leaveBatch();
  const batch = next === 'batch';
  const local = next === 'favorites';
  render();
  $('welcome').hidden = true;
  $('find').hidden = batch;
  $('batch').hidden = !batch;
  if (batch) {
    refreshLibrary();
    mountBatch($('batch'), ctx);
  } else {
    const loaded = showFavorites(local, sourceChanged);
    if (local) {
      Promise.resolve(loaded).then((ok) => {
        if (!ok || mode !== next) return;
        if (manual) playSourceDial('library');
        persist({ last_source: 'library' }).catch(() => {});
      });
    } else {
      window.dispatchEvent(new Event('resume-find'));
      persist({ last_source: 'game' }).catch(() => {});
    }
  }
  if (previous !== next && (previous === 'batch' || batch)) revealChange(batch ? $('batch') : $('find'));
  tasks.render();
}

function enterLibrary(manual = false) {
  if (mode === 'favorites') return;
  const changed = searchMode !== 'favorites';
  if (changed) prepareLibrary(manual && mode === 'find' ? gameEntry() : null);
  switchMode('favorites', manual && changed);
}

function attach(source: Source) {
  closeDialog();
  ctx.source = source;
  setPortraitSource(source);
  archiveFavorites();
  if (mode === 'batch') {
    switchMode('batch');
    return;
  }
  enterGame();
}

let mountedGame: Source | null;
function enterGame() {
  const changed = mode === 'favorites';
  const target = changed ? libraryEntry() : null;
  if (mountedGame !== ctx.source) {
    mountedGame = ctx.source;
    mountFind(ctx, target);
  } else if (changed) resumeGame(target);
  switchMode('find');
  if (changed) playSourceDial('game');
}

async function applySetup(path: string, locale: string, root?: string) {
  const result = await api('setup', { action: root === undefined ? 'client' : 'onboard', path, locale, root });
  if (result.moving) {
    migrationView(() => preferences('delivery'));
    return;
  }
  const same =
    ctx.source?.scope.client === path &&
    ctx.source?.scope.locale === locale &&
    result.source?.source_stamp === ctx.source?.source_stamp &&
    result.source?.label === ctx.source?.label;
  Object.assign(settings, result.paths);
  closeDialog();
  if (!same) attach(result.source);
  else if (mode === 'favorites') enterGame();
}

let pendingSource = 0;
async function choose(): Promise<void> {
  const token = ++pendingSource;
  try {
    const info = await api('init');
    if (token !== pendingSource) return;
    boot = info;
    if (boot.moving) return migrationView(() => preferences('delivery'));
    if (!boot.onboarding && boot.outputError) return preferences('delivery');
    chooseClient(boot, applySetup);
  } catch (error) {
    if (token === pendingSource) problem(error);
  }
}

async function connectGame() {
  if (mode === 'find' || connecting) return;
  if (ctx.source) return enterGame();
  if (!boot.gamePath || !boot.locale) return choose();
  const token = ++pendingSource;
  connecting = true;
  render();
  try {
    const source = await api('open', { path: boot.gamePath, locale: boot.locale });
    if (token === pendingSource) attach(source);
  } catch (error) {
    if (token !== pendingSource || error instanceof ServiceDisconnected) return;
    toast(
      errorText(
        error,
        t('原客户端不可用，请重新选择。', 'The previous client is unavailable. Choose another client. '),
      ),
    );
    await choose();
  } finally {
    connecting = false;
    render();
  }
}

async function preferences(page: 'general' | 'player' | 'delivery' = 'general'): Promise<void> {
  if (!ctx.source && !profileDirectory) return;
  let logs;
  try {
    [boot, logs] = await Promise.all([api('init', { discover: false }), api('diagnostics')]);
  } catch (error) {
    return problem(error);
  }
  if (boot.moving) return migrationView(() => preferences('delivery'));
  openSettings(ctx, boot, logs, profileDirectory, page, () => {
    render();
    window.dispatchEvent(new Event('preferences'));
    if (mode === 'welcome') return init();
    if (mode === 'batch') switchMode(mode);
    if (mode === 'favorites') refreshLibrary();
  });
}
function openLibrarySource() {
  ++pendingSource;
  enterLibrary(true);
}
function openFind() {
  if (mode !== 'batch') return;
  ++pendingSource;
  if (searchMode === 'favorites' || !ctx.source) enterLibrary();
  else enterGame();
}
function openBatch() {
  if (mode === 'batch' || mode === 'welcome') return;
  ++pendingSource;
  switchMode('batch');
}
async function init(): Promise<void> {
  message = undefined;
  render();
  try {
    boot = await api('init', { discover: false });
    if (boot.moving) return migrationView(() => preferences('delivery'));
    Object.assign(directories, boot.directories);
    const profile = await api('profile');
    profileDirectory = profile.directory;
    const { ui_language, ...savedSettings } = profile.settings;
    restoreLanguage(ui_language);
    loadSettings(savedSettings);
    appearance(settings);
    setFavorites(profile.favorites);
    save();
    window.dispatchEvent(new Event('profile-loaded'));
    Object.assign(settings, boot.paths);
    tasks.showTask(boot.task, false);
    const opened = history.state?.openLibrary;
    if (opened) history.replaceState(null, '');
    const preferred = settings.startup_source === 'last' ? settings.last_source : settings.startup_source;
    if (boot.outputError) {
      $('welcome').hidden = false;
      message = boot.output_error ?? { error: boot.outputError };
      render();
      if (!boot.onboarding) return preferences('delivery');
      return;
    }
    if (!opened && boot.explicitGame && (!boot.locale || boot.onboarding)) {
      $('welcome').hidden = false;
      return choose();
    }
    if (!opened && (boot.explicitGame || preferred === 'game') && boot.gamePath && boot.locale) {
      try {
        const source = await api('open', { path: boot.gamePath, locale: boot.locale });
        return attach(source);
      } catch (error) {
        if (error instanceof ServiceDisconnected) throw error;
        toast(
          errorText(
            error,
            t('客户端打开失败，仍可使用媒体库。', 'Could not open the client. You can still use the library. '),
          ),
        );
      }
    }
    mountFind(ctx);
    if (opened || preferred === 'library' || boot.stored || profile.favorites.length) return enterLibrary();
    $('welcome').hidden = false;
  } catch (error) {
    if (error instanceof ServiceDisconnected) return;
    $('welcome').hidden = false;
    problem(error);
  } finally {
    delete document.documentElement.dataset.startup;
  }
}

window.addEventListener('languagechange', () => {
  if (languagePreference() === 'auto' && setLanguage('auto')) toast(namingNote());
});
window.addEventListener('language-save-error', (event) => toast((event as CustomEvent<string>).detail));

init();
