import path from 'node:path'
import { createRequire } from 'node:module'
import { defineConfigWithTheme, type DefaultTheme } from 'vitepress'
import { icon, repo, repoRoot, siteRoot, sitePath, sourceExcludes, sourceLinks } from './source.mts'
import { home, legacyHome } from './home.mts'
import { loadRelease } from './release.mts'
import { renderChangelog } from './changelog.mts'
import { legacy } from './legacy.mts'
import { navigation } from './navigation.mts'

const require = createRequire(import.meta.url)
const { v3, v4 } = loadRelease()
const changelogs = new Map([
  ['v3/docs/changelog.md', await renderChangelog(v3)],
  ['changelog.md', await renderChangelog(v4)],
])
const brandIcon = icon('frontend/public/orbit-hextech-small.svg')
const v3Icon = icon('docs/v3/docs/images/app_icon.svg')

export default defineConfigWithTheme<DefaultTheme.Config & { v4Preview?: string }>({
  lang: 'zh-CN',
  title: 'Lol Audio Unpack',
  description: '英雄联盟音频工具的使用说明与 API 文档。',
  // 构建项目在 docs/，源码目录保留仓库路径，README 无需复制或搬迁。
  srcDir: '..',
  srcExclude: sourceExcludes,
  rewrites: sitePath,
  locales: {
    root: { label: 'V4 简体中文', lang: 'zh-CN', themeConfig: navigation(false) },
    en: {
      label: 'V4 English', lang: 'en',
      description: 'Find and export League of Legends audio.',
      themeConfig: {
        ...navigation(true), outline: { level: [2, 3], label: 'On this page' },
        sidebarMenuLabel: 'Menu', returnToTopLabel: 'Back to top', skipToContentLabel: 'Skip to content',
        docFooter: { prev: 'Previous', next: 'Next' }, langMenuLabel: 'Language and version',
        darkModeSwitchLabel: 'Appearance', darkModeSwitchTitle: 'Switch to dark mode',
        lightModeSwitchTitle: 'Switch to light mode',
      },
    },
    v3: {
      label: 'V3 简体中文', lang: 'zh-CN', title: 'Lol Audio Unpack V3',
      themeConfig: { ...legacy, logo: v3Icon, siteTitle: 'Lol Audio Unpack' },
    },
  },
  outDir: path.join(siteRoot, 'dist'),
  cacheDir: path.join(siteRoot, 'cache'),
  useWebFonts: false,
  head: [['link', { rel: 'icon', href: brandIcon, type: 'image/svg+xml' }]],
  markdown: {
    config(md) {
      sourceLinks(md)
      md.core.ruler.before('normalize', 'release-notes', (state) => {
        const changelog = changelogs.get(state.env.relativePath)
        if (changelog) {
          state.src = state.src.replace('<!-- release-notes -->', changelog)
        }
      })
    },
  },
  transformPageData(page) {
    if (page.frontmatter.layout !== 'home') return
    Object.assign(page.frontmatter, page.relativePath === 'v3/index.md'
      ? legacyHome(v3) : home(v4, page.relativePath === 'en/index.md'))
  },
  vite: {
    publicDir: path.join(repoRoot, 'docs/public'),
    cacheDir: path.join(siteRoot, 'vite-cache'),
    server: {
      fs: { allow: [repoRoot] },
      watch: { ignored: ['**/.temp/**', '**/.venv/**'] },
    },
    plugins: [{
      name: 'docs:readme-home',
      handleHotUpdate({ file, server }) {
        if (file === path.join(repoRoot, 'docs/v3/README.md')) server.restart()
      },
    }, {
      name: 'docs:dependency-resolution',
      enforce: 'post',
      config(config) {
        // Vite 的嵌套预构建请求以源码根目录解析，改由 docs/ 包定位依赖入口。
        const include = config.optimizeDeps?.include
        if (include) {
          config.optimizeDeps!.include = include.map((id) => id.startsWith('vitepress > ')
            ? require.resolve(id.slice('vitepress > '.length))
            : id)
        }
      },
    }],
    // 根 README 位于 Node 子项目之外，Vue 始终从 docs/ 的依赖解析。
    resolve: {
      alias: [
        { find: 'vue/server-renderer', replacement: require.resolve('@vue/server-renderer/dist/server-renderer.esm-bundler.js') },
        { find: 'vue', replacement: require.resolve('vue/dist/vue.runtime.esm-bundler.js') },
      ],
    },
  },
  themeConfig: {
    v4Preview: v4.prerelease ? v4.tag : undefined,
    logo: { src: brandIcon, alt: '' },
    i18nRouting: false,
    langMenuLabel: '语言与版本',
    outline: { level: [2, 3], label: '本页目录' },
    sidebarMenuLabel: '文档目录',
    returnToTopLabel: '回到顶部',
    skipToContentLabel: '跳到正文',
    darkModeSwitchLabel: '主题',
    darkModeSwitchTitle: '切换为深色主题',
    lightModeSwitchTitle: '切换为浅色主题',
    docFooter: { prev: '上一页', next: '下一页' },
    socialLinks: [{ icon: 'github', link: repo }],
    search: {
      provider: 'local',
      options: {
        miniSearch: {
          options: {
            tokenize: (text) => Array.from(new Intl.Segmenter('zh', { granularity: 'word' }).segment(text))
              .filter((part) => part.isWordLike)
              .map((part) => part.segment),
          },
        },
        locales: {
          en: {
            translations: {
              button: { buttonText: 'Search', buttonAriaLabel: 'Search documentation' },
              modal: {
                noResultsText: 'No results found', resetButtonTitle: 'Clear search',
                displayDetails: 'Show details',
                footer: { selectText: 'Select', navigateText: 'Navigate', closeText: 'Close' },
              },
            },
          },
        },
        translations: {
          button: { buttonText: '搜索文档', buttonAriaLabel: '搜索文档' },
          modal: {
            noResultsText: '没有找到相关内容',
            resetButtonTitle: '清空搜索',
            displayDetails: '显示详细内容',
            footer: { selectText: '选择', navigateText: '切换', closeText: '关闭' },
          },
        },
      },
    },
  },
})
