// 使用显式指定的工作台目录和该项目安装的 Vite。
import { createRequire } from 'node:module';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

process.chdir(process.env.LAU_WORKBENCH);
const require = createRequire(resolve('package.json'));
const { build } = await import(pathToFileURL(require.resolve('vite')));
const result = await build({
  configLoader: 'native',
  logLevel: 'warn',
  build: { write: false },
});
const files = result.output.map((item) => {
  const content = item.type === 'chunk' ? item.code : item.source;
  return [item.fileName, Buffer.from(content).toString('base64')];
});
process.stdout.write(JSON.stringify(files));
