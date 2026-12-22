// 由 lau-dev 在指定的工作台目录中通过标准输入运行，使用该项目安装的 Vite。
import { build } from 'vite';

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
