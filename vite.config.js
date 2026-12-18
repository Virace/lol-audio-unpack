import { defineConfig } from 'vite';
export default defineConfig({
  root: 'lol_audio_unpack/web/static',
  base: './',
  build: {
    outDir: '../dist',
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
          groups: [{ name: 'react', test: /node_modules[\\/](react|react-dom|scheduler)[\\/]/ }],
        },
      },
    },
  },
});
