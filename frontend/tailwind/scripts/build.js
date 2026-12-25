/* 编译纸墨主题产物到 static/css/tailwind.css（压缩 + 固定头注释） */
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

fs.mkdirSync(path.dirname(out), { recursive: true });
fs.writeFileSync(out, HEADER + fs.readFileSync(tmp, 'utf8'));
fs.unlinkSync(tmp);
console.log('built:', out, fs.statSync(out).size, 'bytes');
