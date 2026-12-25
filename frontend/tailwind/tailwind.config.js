/**
 * 纸墨主题底座：默认色名整体重指向纸墨色阶，模板类名一律不动。
 * 色阶唯一定义处是 palette.json；本文件只做映射与形状（圆角/阴影/字体）。
 */
const path = require('path');

const palette = require('./palette.json');

// 相对仓库根的 glob，锚定在 config 文件位置上，不受运行目录影响
const repoGlob = (...seg) => path.join(__dirname, '..', '..', ...seg).replace(/\\/g, '/');

// 去掉 "cn" 说明字段，剩下的就是 50-950 色阶（yin 另有 DEFAULT）
function scale(name) {
  const shades = {};
  for (const [k, v] of Object.entries(palette[name])) {
    if (k !== 'cn') shades[k] = v;
  }
  return shades;
}

const yin = scale('yin');
const mo = scale('mo');
const zhong = scale('zhong');

module.exports = {
  content: [
    repoGlob('templates', '**', '*.html'),
    repoGlob('static', 'js', '**', '*.js'),
  ],
  theme: {
    extend: {
      colors: {
        // 主色：印（朱砂）
        brand: yin,
        indigo: yin,
        red: yin,
        rose: yin,
        // 紫→墨
        purple: mo,
        violet: mo,
        fuchsia: mo,
        pink: mo,
        // 蓝→黛；浅蓝/青→黛浅
        blue: scale('dai'),
        sky: scale('daiqian'),
        cyan: scale('daiqian'),
        // 绿→青
        teal: scale('qing'),
        emerald: scale('qing'),
        green: scale('qing'),
        lime: scale('qing'),
        // 暖黄→琥珀
        amber: scale('hupo'),
        yellow: scale('hupo'),
        orange: scale('hupo'),
        // 中性→暖灰；white→卡纸；black→墨
        slate: zhong,
        gray: zhong,
        zinc: zhong,
        neutral: zhong,
        stone: zhong,
        white: palette.bai.value,
        black: mo['950'],
      },
      borderRadius: {
        // 6-8px 小圆角：xl 及以上整体收小，rounded-full 不动
        sm: '0.125rem',
        DEFAULT: '0.25rem',
        md: '0.375rem',
        lg: '0.5rem',
        xl: '0.5rem',
        '2xl': '0.625rem',
        '3xl': '0.75rem',
      },
      boxShadow: {
        // 发丝边框、淡阴影：统一墨色、透明度整体调低
        sm: '0 1px 2px 0 rgba(23, 25, 29, 0.04)',
        DEFAULT: '0 1px 2px 0 rgba(23, 25, 29, 0.06)',
        md: '0 2px 4px -1px rgba(23, 25, 29, 0.06)',
        lg: '0 6px 10px -3px rgba(23, 25, 29, 0.08)',
        xl: '0 10px 16px -6px rgba(23, 25, 29, 0.10)',
        '2xl': '0 16px 28px -10px rgba(23, 25, 29, 0.12)',
        inner: 'inset 0 1px 1px rgba(23, 25, 29, 0.04)',
        none: 'none',
      },
      fontFamily: {
        sans: [
          '-apple-system',
          '"PingFang SC"',
          '"Microsoft YaHei"',
          '"Source Han Sans SC"',
          '"Noto Sans CJK SC"',
          '"Segoe UI"',
          'sans-serif',
        ],
        mono: [
          'ui-monospace',
          'SFMono-Regular',
          'Menlo',
          'Monaco',
          'Consolas',
          'monospace',
        ],
      },
    },
  },
  plugins: [],
};
