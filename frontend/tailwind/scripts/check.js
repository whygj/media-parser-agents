/* 校验入库产物是最新的：重新编译并与 static/css/tailwind.css 逐字节比较，不一致则退出码 1 */
const { execFileSync } = require('child_process');
const fs = require('fs');
const path = require('path');

const here = __dirname;
const root = path.join(here, '..');
const tmp = path.join(root, '.build-tmp.css');
const out = path.join(root, '..', '..', 'static', 'css', 'tailwind.css');
const cli = require.resolve('tailwindcss/lib/cli.js');
const HEADER =
  '/*! 纸墨主题产物：由 frontend/tailwind 的 npm run build 生成，请勿手改；改过样式或模板类名后在 frontend/tailwind 里重新编译并提交。 */\n';

execFileSync(
  process.execPath,
  [
    cli,
    '-c', path.join(root, 'tailwind.config.js'),
    '-i', path.join(root, 'in.css'),
    '-o', tmp,
    '--minify',
  ],
  { stdio: 'inherit' }
);

const fresh = HEADER + fs.readFileSync(tmp, 'utf8');
fs.unlinkSync(tmp);

if (!fs.existsSync(out)) {
  console.error('check failed: 入库产物不存在，先跑 npm run build');
  process.exit(1);
}
// Windows 上 autocrlf 可能把检出换成了 CRLF：只比内容，不比行尾
const normalize = (text) => text.replace(/\r\n/g, '\n');
const committed = normalize(fs.readFileSync(out, 'utf8'));
if (committed !== normalize(fresh)) {
  console.error('check failed: 入库的 static/css/tailwind.css 已过期，跑 npm run build 后重新提交');
  process.exit(1);
}
console.log('check ok: 入库产物与重新编译结果一致，', committed.length, 'bytes');
