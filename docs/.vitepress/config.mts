import { defineConfig } from 'vitepress'

const siteUrl = 'https://jietng.org'
const siteDescription = 'JiETNG は国内版 JP と海外版 INTL に対応したスコア管理サービスです。B50、Best 50、Recent 50、DX Rating、レート内訳、ブックマークレット取り込みに対応。'

// https://vitepress.dev/reference/site-config
export default defineConfig({
  title: "JiETNG",
  description: siteDescription,
  titleTemplate: ':title | JiETNG',

  cleanUrls: true,
  appearance: false,
  // Browser routes live in the same site but are rendered by the player service.
  ignoreDeadLinks: [/^\/player\//, /\/guide\/getting-started$/],

  // 排除文件
  srcExclude: [
    '**/README.md', '**/guide/**', '**/commands/**', '**/features/**', '**/demo.md',
    '**/bookmarklet.md', '**/developer-api.md', '**/more/privacy.md', '**/more/faq.md', '**/more/support.md',
    '**/development/**', '**/channels-v3.md', '**/simai-note-audit.md', '**/ai-score-recognition.md'
  ],

  // 日文をルートに、簡体字中国語を /zh/ に配置する。
  rewrites: (id) => {
    if (id.startsWith('ja/')) return id.slice(3)
    if (id.startsWith('en/')) return id
    return `zh/${id}`
  },

  base: '/',

  // Sitemap 配置（用于 SEO）
  sitemap: {
    hostname: siteUrl
  },

  // Markdown 配置
  markdown: {
    headers: { level: [2] },
    theme: {
      light: 'github-light',
      dark: 'github-dark'
    }
  },

  locales: {
    root: { label: '日本語', lang: 'ja' },
    zh: { label: '简体中文', lang: 'zh-CN' },
    en: { label: 'English', lang: 'en' }
  },
  head: [
    ['link', { rel: 'stylesheet', href: '/static/page-title.css?v=1' }],
    ['link', { rel: 'icon', type: 'image/png', href: '/static/pics/logo.png' }],
    ['meta', { name: 'color-scheme', content: 'light dark' }],
    ['meta', { name: 'theme-color', media: '(prefers-color-scheme: light)', content: '#ffffff' }],
    ['meta', { name: 'theme-color', media: '(prefers-color-scheme: dark)', content: '#1c1e21' }],
    ['meta', { name: 'google-site-verification', content: '7wQ3HIU-rk6iSNe441mvYPgkZwuotIB3PlOx6r3xOm8' }]
  ]
})
