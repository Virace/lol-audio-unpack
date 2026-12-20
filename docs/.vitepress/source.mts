import { readFileSync, readdirSync } from 'node:fs'
import { execFileSync } from 'node:child_process'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import type { MarkdownOptions } from 'vitepress'

export const repoRoot = fileURLToPath(new URL('../../', import.meta.url))
export const siteRoot = path.join(repoRoot, '.temp', '.docs-site')
export const repo = 'https://github.com/Virace/lol-audio-unpack'
export const icon = (file: string) => 'data:image/svg+xml;base64,' +
  readFileSync(path.join(repoRoot, file)).toString('base64')

function resolveRef() {
  try {
    return execFileSync('git', ['rev-parse', 'HEAD'], { cwd: repoRoot, encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] }).trim()
  } catch {
    console.warn('[docs] 无法读取 Git 提交，源码链接使用默认分支。')
    return 'HEAD'
  }
}

const ref = resolveRef()
const rootFiles = new Set(['README.md', 'README.en.md', 'HOW_IT_WORKS.md'])
export const sourceExcludes = readdirSync(repoRoot)
  .filter((name) => !rootFiles.has(name) && name !== 'docs')
  .map((name) => name + '{,/**}')
  .concat(['docs/.vitepress/**', 'docs/node_modules/**', 'docs/public/**'])

// V4 在根路径和 /en/，保留旧站 /docs/* 供 Pages 重定向到 /v3/docs/*。
export function sitePath(file: string) {
  switch (file) {
    case 'README.md': return 'overview.md'
    case 'README.en.md': return 'en/overview.md'
    case 'docs/README.md': return 'guide.md'
    case 'docs/en/README.md': return 'en/guide.md'
    case 'docs/v3/README.md': return 'v3/project.md'
    case 'docs/v3/docs/index.md': return 'v3/index.md'
    default: return file.replace(/^docs\//, '')
  }
}

/** 用改写前的真实文件位置解析仓库相对链接，保留 GitHub 原文和锚点。 */
export const sourceLinks: NonNullable<MarkdownOptions['config']> = (md) => {
  md.core.ruler.after('inline', 'repository-links', (state) => {
    if (!state.env.realPath) return
    const source = path.relative(repoRoot, state.env.realPath).split(path.sep).join('/')
    for (const block of state.tokens) {
      for (const token of block.children || []) {
        if (token.type !== 'link_open') continue
        const href = token.attrGet('href')
        if (!href || /^(?:[a-z][\w+.-]*:|\/|#)/i.test(href)) continue
        const url = new URL(href, 'https://docs.invalid/' + source)
        const file = decodeURIComponent(url.pathname).slice(1)
        const page = rootFiles.has(file) || (file.startsWith('docs/') && file.endsWith('.md'))
        const target = page ? '/' + sitePath(file) : repo + '/blob/' + ref + '/' + file
        token.attrSet('href', target + url.search + url.hash)
      }
    }
  })
}
