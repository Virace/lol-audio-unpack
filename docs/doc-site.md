# 文档网站维护

[文档站](https://lau.oogoo.top/)沿用 V3 的 VitePress 主题，根路径展示 V4，顶部可以切换版本。网站使用 `docs/` 的 npm 依赖和主仓的配图，不需要工作台仓库或已安装的工作台页面。

## 本地预览

使用 Node.js 22.12 或更新版本。先在仓库根目录进入 `docs`，让 npm 使用项目内的缓存。

```powershell
cd docs
npm ci
npm run build
npm run preview
```

打开 <http://127.0.0.1:4173/>。端口被占用时可运行 `npm run preview -- --port 37481` 并打开终端显示的新地址。点 V3，确认下载指向 V3.11.1，打开「开始使用」应进入旧界面指南。切回 V4，确认下载、四张截图、更新日志和中英文指南。分别搜索「实体总览」和「媒体库」，检查搜索结果是否属于当前版本。

日常修改用 `npm run dev`，打开 <http://127.0.0.1:5173/>。两个服务都只绑定本机，按 Ctrl+C 停止。预览使用最近一次构建的静态文件。产物、缓存与发行信息保存在仓库 `.temp/.docs-site/`。

## 修改内容

- V4 中文首页在 `/`，英文首页在 `/en/`。项目介绍来自[中文 README](../README.md) 和[英文 README](../README.en.md)，详细页面复用 `docs/` 和 `docs/en/` 的 Markdown。站内链接在构建时转换，正文继续使用相对路径。
- 首页标题和功能简介见 `.vitepress/home.mts`，交互截图和性能对照见 `.vitepress/theme/`。两份 README 的明暗图标、网站的小图标和工作台截图都放在 `docs/images/`。调整数字时同步核对[两代实测](v3-v4.md)中的输入、版本与计时范围。
- V3 在 `/v3/`。归档资料来自 [d586368](https://github.com/Virace/lol-audio-unpack/tree/d5863683a9f432c986ae1f1a225f4ddb69090fc7)，旧程序源码链接固定到该提交。Cloudflare Pages 按 `public/_redirects` 把旧的 `/docs/*` 和 `/project` 入口转到 V3。本地 Vite 预览直接访问 `/v3/` 下的页面。
- 下载按钮和日志在构建时由 GitHub CLI 获取。按钮指向 LAU 对应版本的发行页，同一页可以同时保留原 `cli`、原 `full` 和[只更新工作台的完整版](development.md#仅更新完整版)。V4 包含公开预览版，V3 只列正式版，各保留最近五条，跳过草稿。当 V4 的下载指向预览版时，顶部显示「预览版」角标，首页提供 V3 稳定版入口。正式版接替后，下次构建会自动移除这两处提示。本地使用已登录的 `gh`，缓存一小时。获取失败时使用缓存或发行页链接。CI 每次重新获取，缺少任一版本时停止上传。

## 网站发布与回退

工作流 `.github/workflows/docs-deploy.yml` 读取 GitHub 当前默认分支的文档。预览阶段是 `v4-pre`，正式切回 `main` 时应保证该分支已包含双版本站点。Cloudflare Pages 沿用 `lau` 项目的 `main` 生产分支，凭证使用仓库现有的 Actions Secrets。

只更新网站时，推送文档后在 Actions 中单独运行 **docs-deploy**。关闭 `deploy` 只生成构建包。发布或编辑公开的 V4 版本、V3 正式版也会更新网站。文档推送无需打软件标签或运行 `release-build`。

每次构建先保存网站 ZIP、校验值、提交号与发行快照，再核对目标并上传。构建包在 Actions 保留 90 天。上线后核对首页、旧地址跳转、下载与搜索。需要回退时从 Pages 的部署记录恢复上一份生产部署。
