import type { DefaultTheme } from 'vitepress'

export const legacy: DefaultTheme.Config = {
  nav: [
    { text: '首页', link: '/v3/' },
    { text: '更新日志', link: '/v3/docs/changelog' },
    {
      text: '使用说明',
      items: [
        { text: '文档导航', link: '/v3/docs/README' },
        { text: '界面使用', link: '/v3/docs/gui/usage' },
        { text: '音频查找指南', link: '/v3/docs/gui/audio-search' },
        { text: '控制台使用', link: '/v3/docs/cli-package' },
        { text: '其他信息', link: '/v3/docs/audio-and-output' },
      ],
    },
    { text: 'API', link: '/v3/docs/API' },
    { text: '开发', link: '/v3/docs/development/README' },
  ],
  sidebar: [
    {
      text: '项目与导航',
      items: [
        { text: '项目介绍', link: '/v3/project' },
        { text: '更新日志', link: '/v3/docs/changelog' },
        { text: '文档导航', link: '/v3/docs/README' },
      ],
    },
    {
      text: '界面使用',
      items: [
        { text: '使用说明', link: '/v3/docs/gui/usage' },
        { text: '音频查找指南', link: '/v3/docs/gui/audio-search' },
      ],
    },
    {
      text: '控制台使用',
      items: [
        { text: '使用说明', link: '/v3/docs/cli-package' },
        { text: '音频筛选', link: '/v3/docs/cli-package#audio-types' },
        { text: '配置文件模式', link: '/v3/docs/api/cli_api#config-file' },
        { text: '完整参数', link: '/v3/docs/api/cli_api' },
      ],
    },
    {
      text: '其他信息',
      items: [
        { text: '音频文件与输出目录', link: '/v3/docs/audio-and-output' },
        { text: '本地游戏目录', link: '/v3/docs/api/prepared_source' },
        { text: '常见问题', link: '/v3/docs/faq' },
      ],
    },
    {
      text: 'API',
      collapsed: true,
      items: [
        { text: 'API 总览', link: '/v3/docs/API' },
        { text: 'Python API', link: '/v3/docs/api/python_api' },
        { text: '配置文件与设置', link: '/v3/docs/api/config_api#config-files' },
        { text: '运行上下文', link: '/v3/docs/api/config_api#app-context' },
        { text: '解包与事件映射', link: '/v3/docs/api/pipeline_api' },
        { text: '模块与数据结构', link: '/v3/docs/api/README' },
        { text: '资源库与索引', link: '/v3/docs/api/library_api' },
      ],
    },
    {
      text: '开发与构建',
      collapsed: true,
      items: [
        { text: '开发文档', link: '/v3/docs/development/README' },
        { text: '音频 ID 与内容实测', link: '/v3/docs/research/historical-wem' },
        { text: '事件名与范围实测', link: '/v3/docs/research/historical-events' },
        { text: '文档网站维护', link: '/v3/docs/development/doc-site' },
        { text: '控制台打包', link: '/v3/docs/development/cli-packaging' },
        { text: '基准与性能', link: '/v3/docs/api/benchmarking_and_performance' },
        { text: '界面数据准备', link: '/v3/docs/gui/shared_entity_data_refresh' },
        { text: '界面任务与导出', link: '/v3/docs/development/gui-tasks-and-exports' },
        { text: '本地源验证合同', link: '/v3/docs/development/prepared-source-contract' },
        { text: '日志治理', link: '/v3/docs/logging/README' },
      ],
    },
  ],
}
