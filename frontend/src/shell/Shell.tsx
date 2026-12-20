import { Icon } from '../shared/Icon';
import { createRoot } from 'react-dom/client';
import { createPortal, flushSync } from 'react-dom';
import { useOnline, errorWithId, type ErrorRecord } from '../shared/http';
import { t, useLanguage } from '../shared/i18n';
import { LanguagePicker, namingNote } from '../shared/LanguagePicker';
import { sourceLabel } from '../shared/track-labels';
import { directories } from '../shared/paths';
import { useTaskBlocked } from '../tasks/ExportButton';
import { Tools } from './Studio';
import { settings, versionLabel } from '../settings/preferences';
import { Segments } from '../shared/Segments';
import { showDialog } from '../shared/dialog';
import type { Mode } from '../shared/navigation';

function Guide() {
  useLanguage();
  const sections = [
    [
      t('音频检索', 'Find sounds'),
      t(
        '滚动英雄名单或靠近名单右缘，点首字母跳转。悬停大类或点旁边的箭头展开筛选。选中原皮时，“大厅”列出选用语音、禁用语音和选人音效。“音乐”还会显示未关联事件的音乐。可用列表右侧的目录跳转。',
        'Scroll the roster or move to its right edge to jump by letter. Hover over a group or use its arrow to see filters. With the base skin selected, Lobby includes pick and ban lines and champion select effects. Music includes tracks without an event. Use the index on the right to jump between groups.',
      ),
    ],
    [
      t('中英文搜索', 'Search in either language'),
      t(
        '试试“大招 语音”、“ultimate voice”、“初遇 亚索”、原始事件名或 id:238018645。有多个关联对象时选任意一个即可。没识别的事件可在“其他”里找。技能和皮肤名称来自本地游戏资料。',
        'Try “ultimate voice”, “大招 语音”, “first encounter Yasuo”, an original event name or id:238018645. You can select any related subject. Look under Other for unrecognized events. Ability and skin names come from local game data.',
      ),
    ],
    [
      t('试听与收藏', 'Preview and save favorites'),
      t(
        '点“仅看已选”查看跨对象清单，返回后保留查找条件。点声音试听，上下方向键切换，空格暂停或继续。播放器可切换播放顺序，设置中可开启 A/B 区间循环。点爱心保存原件并收藏。取消收藏仍保留原件。',
        'Show selected to review your list across champions, skins and maps, then return to the same filters. Click a sound to play it. Use the up and down arrows to change tracks and Space to pause or resume. Change the play order in the player or enable A/B looping in Settings. The heart saves an original to the library. Removing the favorite keeps that copy.',
      ),
    ],
    [
      t('切换来源', 'Switch sources'),
      t(
        '右上角选“游戏目录”读取客户端，选“媒体库”查看已保存的声音。切换来源时保留可用的对象并清空搜索。可在“设置 → 工作台”选择启动来源。本地使用无需安装游戏。',
        'Choose Game to read a client or Library to use saved sounds without the game installed. Switching sources keeps the current champion or map when available and clears the search. Choose a startup source in Settings → Workbench.',
      ),
    ],
    [
      t('本地媒体库', 'Local library'),
      t(
        '在左栏选择“我的收藏”或“全部已保存”，可按版本和音频语言筛选。“选择全部结果”可一次勾选多页。相同原件只存一份。默认浏览、试听不入库。可在“设置 → 存储与导出”开启自动保存。',
        'Use Favorites or All saved in the left panel. Filter by version and audio language. Select all results to include every page. Identical originals are stored once. Browsing and playback only save originals when enabled in Settings → Storage & export.',
      ),
    ],
    [
      t('普通与经典', 'Standard and Classic'),
      t(
        '同一款皮肤只列一次。点“展开模式”查看两种模式的声音，也可以切换模式或输入完整皮肤 ID 单独选择。批量勾选整位英雄会一并选上可用的经典模式。只想取当前列表时用“全选结果”。进度按一位英雄计算。',
        'Each skin appears once. Expand modes to compare both sets of sounds, switch modes, or enter a full skin ID. Selecting a whole champion for a batch includes Classic when available. Use Select all results for just the current list. Progress counts both modes as one champion.',
      ),
    ],
    [
      t('批量处理', 'Batch processing'),
      t(
        '选择“音乐”会列出有音乐的英雄和皮肤，以及地图和公共资源。切换音频内容会保留勾选。默认包含相应的选人音频，可勾选“仅取独有音频”。任务运行时能继续试听和勾选，右键可单条另存到独立目录。取消需确认。事件检查只读。',
        'Music lists champions and skins with music, plus maps and common assets. Switching audio types keeps your selection. Batches include applicable champion select audio by default. You can limit them to unique audio. While a task runs, keep listening or right-click to save one track in a separate folder. Cancellation requires confirmation. Event checks are read-only.',
      ),
    ],
    [
      t('导出与重跑', 'Export and rerun'),
      t(
        '右下角默认导出当前声音，有勾选时只导出清单。右键已勾选的声音可快速导出整份清单为 WAV。“导出此条…”只导出当前行。游戏目录和媒体库各自保留勾选。同一批相同成品默认只导出一份。另存只更改本次去向，游戏原件仍保留在媒体库。到“批量处理 → 任务记录”查看当时的选择、结果或重新执行。重试与重跑沿用原任务命名语言。',
        'Export uses checked sounds, or the current track if nothing is checked. Right-click a checked track to export your list as WAV or choose a single track. Game and Library have separate lists. Identical outputs in one batch are merged by default. Save as changes this destination only. Game originals stay in your library. In Batch → Task history, inspect earlier selections and results or rerun them. Retries and reruns keep the original naming language.',
      ),
    ],
    [t('语言与命名', 'Language and file names'), namingNote()],
    [
      t('节省空间', 'Save space'),
      t(
        '硬链接只适用于同一卷上的原始音频。两个文件名共用一份数据，删除导出文件不影响原件，原地修改会同时改动原件。用于剪辑时建议保持关闭。',
        'Hard links work for originals on the same volume. Both names point to the same data. Deleting an exported link leaves the original intact, but editing it in place changes the original too. Keep this option off for editing.',
      ),
    ],
  ];
  if (directories.desktop)
    sections.push([
      t('打开目录', 'Open folders'),
      t(
        '可在“设置 → 存储与导出”开启导出后打开所在文件夹。',
        'Open the containing folder after export from Settings → Storage & export.',
      ),
    ]);
  return (
    <>
      {sections.map(([title, body]) => (
        <div key={title}>
          <b>{title}</b>
          <p>{body}</p>
        </div>
      ))}
    </>
  );
}

function guide() {
  showDialog(() => t('音频检索与导出', 'Find and export sounds'), <Guide />);
}

type ShellProps = {
  mode: Mode;
  connecting: boolean;
  message?: ErrorRecord;
  source: { scope: { client: string }; label: string } | null;
  choose: () => void;
  preferences: () => void;
  openLibrary: () => void;
  retry: () => void;
  openFind: () => void;
  openBatch: () => void;
  openGameSource: () => void;
  openLibrarySource: () => void;
  save: (changes: Partial<typeof settings>) => void;
};

function Header({
  mode,
  source,
  connecting,
  message,
  choose,
  preferences,
  openLibrary,
  retry,
  openFind,
  openBatch,
  openGameSource,
  openLibrarySource,
  save,
}: ShellProps) {
  useLanguage();
  const blocked = useTaskBlocked();
  const connected = useOnline();
  const local = mode === 'favorites',
    batch = mode === 'batch',
    welcome = mode === 'welcome';
  return (
    <>
      <div className="tb-group">
        <span className="brand-logo" role="img" aria-label="LoL Audio Unpack" />
        <b className="brand">LoL Audio Unpack</b>
        <nav className="seg" aria-label={t('工作模式', 'Workspace')}>
          <Segments
            options={[
              ['find', t('音频检索', 'Find sounds')],
              ['batch', t('批量处理', 'Batch')],
            ]}
            getId={(key) => key + '-tab'}
            value={batch ? 'batch' : 'find'}
            onChange={(key) => (key === 'batch' ? openBatch() : openFind())}
          />
        </nav>
      </div>
      <div className="tb-group">
        <div
          id="sources"
          className="seg"
          role="group"
          aria-label={t('音频来源', 'Audio source')}
          hidden={batch || welcome}
        >
          <Segments
            options={[
              ['game', t('游戏目录', 'Game')],
              ['library', t('媒体库', 'Library')],
            ]}
            getId={(key) => key + '-source'}
            value={local ? 'library' : 'game'}
            isDisabled={(key) => key === 'game' && connecting}
            onChange={(key) => (key === 'game' ? openGameSource() : openLibrarySource())}
          />
        </div>
        <div id="library-filters" hidden={!local}></div>
        <button
          className="src-btn"
          id="source"
          hidden={local || welcome}
          disabled={blocked}
          onClick={choose}
          title={
            blocked
              ? t('请等待当前任务结束', 'Wait for the current task to finish')
              : source
                ? sourceLabel(source.label) + ' · ' + source.scope.client
                : ''
          }
        >
          <span className="dot"></span>
          <span id="source-label">
            {source ? versionLabel(sourceLabel(source.label)) : t('选择客户端', 'Choose client')}
          </span>
          <Icon name="chevronDown" />
        </button>
        <LanguagePicker id="language" />
        <div id="appearance">
          <Tools dense={settings.dense} save={save} />
        </div>
        <button className="btn btn-ghost btn-sm" id="guide" onClick={guide}>
          {t('帮助', 'Help')}
        </button>
        <button
          className="btn btn-sec btn-sm"
          id="settings"
          aria-label={t('设置', 'Settings')}
          onClick={() => preferences()}
        >
          <Icon name="settings" />
          <span>{t('设置', 'Settings')}</span>
        </button>
      </div>
      {createPortal(
        <div className="onboard-card">
          <h2>{t('选择音频来源', 'Choose an audio source')}</h2>
          <p>
            {message
              ? errorWithId(message)
              : t(
                  '从游戏客户端读取声音，或直接打开已保存的本地媒体库。',
                  'Read sounds from your game client or open a saved library on this computer.',
                )}
          </p>
          <button className="btn btn-primary" id="choose" onClick={choose}>
            {t('设置客户端', 'Set up client')}
          </button>{' '}
          <button className="btn btn-sec" id="open-library" onClick={openLibrary}>
            {t('打开已有媒体库', 'Open existing library')}
          </button>
        </div>,
        document.getElementById('welcome')!,
      )}
      {createPortal(
        <div id="offline" role="status" className="disconnect-bar" hidden={connected}>
          {t('本机服务未连接，请检查启动窗口。', 'Disconnected. Check that lau-web is running.')}
          <button id="reconnect" onClick={retry}>
            {t('重新连接', 'Reconnect')}
          </button>
        </div>,
        document.getElementById('connection')!,
      )}
    </>
  );
}
const header = createRoot(document.querySelector('.topbar')!);
export function renderShell(props: ShellProps) {
  if (!document.getElementById('library-filters')) flushSync(() => header.render(<Header {...props} />));
  else header.render(<Header {...props} />);
}
