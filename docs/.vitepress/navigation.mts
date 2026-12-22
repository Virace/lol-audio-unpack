import type { DefaultTheme } from 'vitepress'

export function navigation(en: boolean): DefaultTheme.Config {
  const base = en ? '/en/' : '/'
  const link = (zh: string, english: string, page: string) =>
    ({ text: en ? english : zh, link: base + page })
  const guides = [
    link('文档目录', 'All guides', 'guide'),
    link('本机声音工作台', 'Audio workbench', 'workbench'),
    link('命令行入门', 'CLI quick start', 'cli-package'),
    link('媒体库与导出', 'Library and exports', 'audio-and-output'),
  ]
  const api = [
    link('命令行参数', 'CLI reference', 'api/cli_api'),
    link('Python API', 'Python API', 'api/python_api'),
  ]
  const changelog = { text: en ? 'Release notes (中文)' : '更新日志', link: '/changelog' }
  const comparison = { text: en ? 'V3 vs. V4 (中文)' : 'V3 与 V4 对比', link: '/v3-v4' }
  const versions = [
    changelog, comparison,
    { text: en ? 'Benchmarks (中文)' : '性能实测', link: '/performance-comparison' },
  ]
  const development = link('开发环境与构建', 'Development and packaging', 'development')
  const dev = [
    development,
    { text: '文档网站维护', link: '/doc-site' },
    { text: '从亚索大招到一条语音', link: '/HOW_IT_WORKS' },
    { text: '应用架构', link: '/architecture' },
    { text: '复测性能', link: '/performance' },
  ]
  return {
    nav: [
      { text: en ? 'Guides' : '使用指南', items: en ? [...guides, development] : guides },
      comparison, changelog,
      { text: 'API', items: api },
      ...en ? [] : [{ text: '开发', items: dev }],
    ],
    sidebar: [
      { text: en ? 'Getting started' : '开始使用', items: [link('项目介绍与下载', 'Overview and downloads', 'overview'), ...guides] },
      { text: en ? 'Versions and benchmarks' : '版本与实测', items: versions },
      { text: 'API', items: api },
      { text: en ? 'Development' : '开发与构建', items: en ? [development] : dev },
    ],
  }
}
