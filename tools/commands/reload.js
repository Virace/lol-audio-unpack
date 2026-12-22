// 浏览器保持原端口。后端重启期间短暂失联，等新进程就绪再刷新。
const revision = document.currentScript.dataset.revision;
async function checkRevision() {
  try {
    const response = await fetch('/__lau_revision', { cache: 'no-store' });
    if (response.ok && (await response.text()) !== revision) {
      location.reload();
      return;
    }
  } catch {
    // 本机服务正在重启。
  }
  setTimeout(checkRevision, 1000);
}
checkRevision();
