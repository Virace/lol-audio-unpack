import { readFileSync } from 'node:fs'
import path from 'node:path'
import { repoRoot } from './source.mts'
import type { ReleaseInfo } from './release.mts'

function releaseMeta({ tag, url, updatedAt, prerelease }: ReleaseInfo) {
  return { tag, url, updatedAt, prerelease }
}

export function legacyHome(release: ReleaseInfo) {
  const readme = readFileSync(path.join(repoRoot, 'docs/v3/README.md'), 'utf8')
  return {
    hero: {
      name: 'Lol Audio Unpack',
      text: '英雄联盟音频工具',
      tagline: readme.match(/<!-- project-summary -->\s*([\s\S]*?)\s*<!-- \/project-summary -->/)![1],
      actions: [
        { theme: 'brand', text: release.tag ? '下载 ' + release.tag : 'V3 发行记录', link: release.url },
        { theme: 'alt', text: '开始使用', link: '/v3/docs/gui/usage' },
      ],
    },
    features: [...readme.matchAll(/^- \*\*(.+?)\*\*：(.+)$/gm)]
      .map((match) => ({ title: match[1], details: match[2] })),
    release: releaseMeta(release),
  }
}

export function home(release: ReleaseInfo, en: boolean) {
  const base = en ? '/en/' : '/'
  const download = release.tag ? (en ? 'Download ' : '下载 ') + release.tag : (en ? 'Releases' : '发行记录')
  const features = en ? [
    ['Compare skins', 'Pick several skins and play the same ability side by side. Filter out sounds shared with the base skin.', 'workbench'],
    ['Keep a local library', 'Save favorites with their original audio. Listen offline or export a fresh WAV after the game updates.', 'audio-and-output'],
    ['Automate exports', 'Export whole champions or maps from the CLI. Save a patch and compare it with the next one.', 'cli-package'],
  ] : [
    ['几款皮肤，放在一起听', '勾选几款皮肤，同屏对照同一个技能。只想要新录的台词？批量导出时勾上「仅取独有音频」。', 'workbench'],
    ['游戏更新了，旧声音还在', '点爱心把原件存进媒体库。离开客户端也能查找、试听，再导一份适合剪辑的 WAV。', 'audio-and-output'],
    ['一条命令，收齐全套', '按英雄、皮肤或地图批量保存。更新前用 --collect 存一版，更新后用 --compare 看哪些声音变了。', 'cli-package'],
  ]
  return {
    pageClass: 'v4-home',
    hero: {
      name: 'Lol Audio Unpack V4',
      text: en ? 'Find a voice line.<br>Hear it instantly.' : '想听亚索开大？<br>搜「大招」就行。',
      tagline: en
        ? 'Search League of Legends voice lines, sound effects and music. Stream from your game client and export just the clips you want.'
        : '从英雄联盟客户端直接搜语音、音效和音乐。点开就能听，选中就能导出，无需提前解包。',
      actions: [
        { theme: 'brand', text: download, link: release.url },
        { theme: 'alt', text: en ? 'Get started' : '开始使用', link: base + 'workbench' },
      ],
    },
    features: features.map(([title, details, link]) => ({ title, details, link: base + link })),
    release: releaseMeta(release),
  }
}
