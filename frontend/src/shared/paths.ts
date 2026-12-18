// 路径属于本机服务。浏览器可能运行在另一种系统上。
export const directories = { desktop: false, separator: '/' };

export function cleanPath(value: string) {
  return value.trim().replace(/^"(.+)"$|^'(.+)'$/, '$1$2');
}

export function displayFolder(root: string, relative: string) {
  const { separator } = directories;
  const base = separator === '\\' ? root.replaceAll('/', '\\') : root;
  if (!relative) return base;
  return base + (base.endsWith(separator) ? '' : separator) + relative;
}
