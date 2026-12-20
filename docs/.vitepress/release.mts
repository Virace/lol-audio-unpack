import { mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import path from 'node:path'
import { execFileSync } from 'node:child_process'
import { repo, siteRoot } from './source.mts'

export interface ReleaseNotes {
  tag: string
  name: string
  publishedAt: string
  updatedAt: string
  url: string
  body: string
  prerelease: boolean
}

interface GitHubRelease {
  tag_name: string
  name: string | null
  published_at: string
  updated_at: string
  html_url: string
  body: string | null
  draft: boolean
  prerelease: boolean
}

export interface ReleaseInfo {
  tag?: string
  updatedAt?: string
  prerelease?: boolean
  url: string
  releases: ReleaseNotes[]
}

interface Snapshot {
  fetchedAt: string
  v3: ReleaseInfo
  v4: ReleaseInfo
}

const cacheFile = path.join(siteRoot, 'release.json')

function select(items: GitHubRelease[], major: 'v3' | 'v4'): ReleaseInfo {
  const releases = items
    .filter(r => !r.draft && r.published_at && r.tag_name.startsWith(major + '.') &&
      (major === 'v4' || !r.prerelease))
    .sort((a, b) => Date.parse(b.published_at) - Date.parse(a.published_at))
    .slice(0, 5)
    .map(r => ({
      tag: r.tag_name, name: r.name || r.tag_name, url: r.html_url,
      publishedAt: r.published_at, updatedAt: r.updated_at,
      body: r.body || '', prerelease: r.prerelease,
    }))
  const latest = releases[0]
  return {
    tag: latest?.tag, updatedAt: latest?.updatedAt, prerelease: latest?.prerelease,
    url: latest?.url ?? repo + '/releases', releases,
  }
}

/** 两代共用一次公开发行记录快照，避免预览版下载落到 V3 的 latest。 */
export function loadRelease(): Snapshot {
  const ci = process.env.CI === 'true'
  let cached: Snapshot | undefined
  try {
    const data: Snapshot = JSON.parse(readFileSync(cacheFile, 'utf8'))
    if (data.v3 && data.v4) cached = data
    if (!ci && cached && Date.now() - Date.parse(cached.fetchedAt) < 3_600_000) return cached
  } catch { /* 首次构建或缓存损坏时重新获取。 */ }

  try {
    const raw = execFileSync('gh', ['api', '--paginate', '--slurp',
      'repos/Virace/lol-audio-unpack/releases?per_page=100'], {
      encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'], timeout: 30_000, maxBuffer: 8 * 1024 * 1024,
    })
    const items: GitHubRelease[] = JSON.parse(raw).flat()
    const snapshot = { fetchedAt: new Date().toISOString(), v3: select(items, 'v3'), v4: select(items, 'v4') }
    if (!snapshot.v3.tag || !snapshot.v4.tag) throw new Error('缺少 V3 或 V4 发行记录')
    mkdirSync(siteRoot, { recursive: true })
    writeFileSync(cacheFile, JSON.stringify(snapshot, null, 2) + '\n')
    return snapshot
  } catch (error) {
    if (ci) throw error
    console.warn('[docs] 获取发行记录失败，使用本地缓存或发行页入口。')
    return cached ?? { fetchedAt: '', v3: select([], 'v3'), v4: select([], 'v4') }
  }
}
