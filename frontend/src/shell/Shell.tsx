import { Icon } from '../shared/Icon';
import { createRoot } from 'react-dom/client';
import { createPortal, flushSync } from 'react-dom';
import { useOnline } from '../shared/http';
import { directories } from '../shared/paths';
import { useTaskBlocked } from '../tasks/ExportButton';
import { Tools } from './Studio';
import { settings, versionLabel } from '../settings/preferences';
import { Segments } from '../shared/Segments';
import { showDialog } from '../shared/dialog';
import type { Mode } from '../shared/navigation';

function guide() {
  showDialog(
    '音频检索与导出',
    <>
      <div>
        <b>音频检索</b>
        <p>
          滚动英雄名单或靠近名单右缘，点浮出的首字母跳转。悬停大类或点击旁边的箭头展开筛选，例如“互动
          <Icon name="chevronRight" size={13} />
          对话”。选中原皮时，“大厅”分组列出英雄的选用语音、禁用语音和选人音效。选“音乐”也能听到未关联事件的音乐。使用列表右侧的目录跳转。也能直接搜“初遇
          亚索”“对话 基兰”“大招”或原始事件名。关联对象有多个时选任意一个即可。没识别的可在“其他”里找。用
          id:238018645 可搜指定音频。
        </p>
      </div>
      <div>
        <b>试听与收藏</b>
        <p>
          点“仅看已选”查看跨英雄、皮肤和地图的完整清单，返回后保留原来的查找条件。拖动分栏后可点“恢复布局”。点声音试听，用上下方向键切换，空格暂停或继续。播放器可切换播放顺序，在设置中可开启
          A/B 区间循环。点爱心保存原件并加入“我的收藏”。取消收藏仍保留原件。
        </p>
      </div>
      <div>
        <b>切换来源</b>
        <p>
          右上角选“游戏目录”读取客户端，选“媒体库”查看本地已保存的声音。切换时保留可用的对象并清空搜索。可在“设置
          <Icon name="chevronRight" size={13} />
          工作台”选择启动来源。本地使用无需安装游戏。
        </p>
      </div>
      <div>
        <b>本地媒体库</b>
        <p>
          左栏首项是“我的收藏”。选择“全部已保存”跨对象搜索，按版本和语言筛选。“选择全部结果”可一次勾选多页。相同原件只存一份。默认浏览、试听不入库，可在“设置
          <Icon name="chevronRight" size={13} />
          存储与导出”选择自动保存范围。
        </p>
      </div>
      <div>
        <b>普通与经典</b>
        <p>
          同一款皮肤只列一次。点“展开模式”查看两种模式的不同声音，也可以切换模式或输入完整皮肤 ID
          单独选择。版本中有经典模式时，批量勾选整位英雄会一并选上。只想取当前列表时，用“全选结果”。批量页可以直接选择对象与皮肤，选中普通和经典时按一位英雄计算进度。
        </p>
      </div>
      <div>
        <b>批量处理</b>
        <p>
          选“音乐”后，中栏自动列出有音乐的英雄和皮肤，以及地图和公共资源。切换音频内容会保留原来的勾选。批量入库和音频导出默认包含相应的选人音频，可勾选“仅取独有音频”。相同成品默认只导出一份。任务运行时可继续试听和选声音，右键可单条另存到独立目录。点击取消后需要确认。事件检查只读。
        </p>
      </div>
      <div>
        <b>导出</b>
        <p>
          右下角默认导出当前声音，有勾选时只导出清单内的声音。右键已勾选的声音可快速导出整份清单为
          WAV。“导出此条…”只导出当前行。游戏目录和媒体库各自保留勾选。默认按音频类型分目录。
          {directories.desktop && (
            <>
              可在“设置
              <Icon name="chevronRight" size={13} />
              存储与导出”开启导出后打开所在文件夹。
            </>
          )}
          另存只更改本次文件的去向，从游戏导出的原件仍保留在媒体库。到“批量处理
          <Icon name="chevronRight" size={13} />
          任务记录”查看当时的选择、结果或重新执行。
        </p>
      </div>
      <div>
        <b>节省空间</b>
        <p>
          高级设置里的硬链接只适用于同一卷上的原始音频。两个文件名共用一份数据，删除导出文件不影响原件，原地修改会同时改动原件。用于剪辑时建议保持关闭。
        </p>
      </div>
    </>,
  );
}

type ShellProps = {
  mode: Mode;
  connecting: boolean;
  message?: string;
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
        <nav className="seg" aria-label="工作模式">
          <Segments
            options={[
              ['find', '音频检索'],
              ['batch', '批量处理'],
            ]}
            getId={(key) => key + '-tab'}
            value={batch ? 'batch' : 'find'}
            onChange={(key) => (key === 'batch' ? openBatch() : openFind())}
          />
        </nav>
      </div>
      <div className="tb-group">
        <div id="sources" className="seg" role="group" aria-label="音频来源" hidden={batch || welcome}>
          <Segments
            options={[
              ['game', '游戏目录'],
              ['library', '媒体库'],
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
          title={blocked ? '请等待当前任务结束' : source ? source.label + ' · ' + source.scope.client : ''}
        >
          <span className="dot"></span>
          <span id="source-label">{source ? versionLabel(source.label) : '选择客户端'}</span>
          <Icon name="chevronDown" />
        </button>
        <div id="appearance">
          <Tools dense={settings.dense} save={save} />
        </div>
        <button className="btn btn-ghost btn-sm" id="guide" onClick={guide}>
          帮助
        </button>
        <button className="btn btn-sec btn-sm" id="settings" onClick={() => preferences()}>
          <Icon name="settings" />
          设置
        </button>
      </div>
      {createPortal(
        <div className="onboard-card">
          <h2>选择音频来源</h2>
          <p>{message || '从游戏客户端读取声音，或直接打开已保存的本地媒体库。'}</p>
          <button className="btn btn-primary" id="choose" onClick={choose}>
            设置客户端
          </button>{' '}
          <button className="btn btn-sec" id="open-library" onClick={openLibrary}>
            打开已有媒体库
          </button>
        </div>,
        document.getElementById('welcome')!,
      )}
      {createPortal(
        <div id="offline" role="status" className="disconnect-bar" hidden={connected}>
          本机服务未连接，请检查启动窗口。
          <button id="reconnect" onClick={retry}>
            重新连接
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
