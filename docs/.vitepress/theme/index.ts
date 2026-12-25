// .vitepress/theme/index.ts
import DefaultTheme from 'vitepress/theme'
import { type Theme } from 'vitepress'
import PublicLayout from './PublicLayout.vue'
import LineFriendButton from './LineFriendButton.vue'
import './custom.css'

export default {
  extends: DefaultTheme,
  enhanceApp({ app }) {
    app.component('LineFriendButton', LineFriendButton)
  },
  Layout: PublicLayout
} satisfies Theme
