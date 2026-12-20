import { defineConfig } from 'vite';
export default defineConfig({
  base: './',
  build: {
    outDir: '../lol_audio_unpack/web/dist',
    // 本机服务只提供 dist 顶层的页面、脚本、样式和 SVG。
    assetsDir: '',
    emptyOutDir: true,
    target: 'es2022',
    rolldownOptions: {
      // 单机浏览器运行，依赖中的 React Server Components 指令不参与构建。
      checks: { moduleLevelDirective: false },
      output: {
        entryFileNames: 'workbench.js',
        chunkFileNames: '[name].js',
        assetFileNames: '[name][extname]',
        codeSplitting: {
          groups: [
            { name: 'react', test: /node_modules[\\/](react|react-dom|scheduler)[\\/]/ },
            { name: 'messages', test: /lol_audio_unpack[\\/](i18n|lookup)[\\/].*\.json$/ },
          ],
        },
      },
    },
  },
});
