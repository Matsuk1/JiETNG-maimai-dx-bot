<script setup lang="ts">
import { useData } from 'vitepress'
const { lang, page } = useData()
</script>

<template>
  <header>
    <a href="/player/guide" target="_self">
      <svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M15 5l-7 7 7 7"/></svg>
      {{ lang.startsWith('zh') ? '使用指南' : lang.startsWith('ja') ? '使い方' : 'User guide' }}
    </a>
    <a href="/" target="_self">JiETNG</a>
  </header>
  <main id="VPContent">
    <section v-if="page.isNotFound"><h1>404</h1><a href="/" target="_self">JiETNG</a></section>
    <Content v-else class="vp-doc" />
  </main>
</template>

<style scoped>
header { position:sticky; top:0; display:flex; justify-content:space-between; align-items:center; height:57px; padding:0 18px; background:var(--vp-c-bg-elv); border-bottom:1px solid var(--vp-c-divider); z-index:5 }
header a { display:flex; gap:6px; align-items:center; color:var(--vp-c-brand-1); font-size:14px; font-weight:600 }
header a:last-child { color:var(--vp-c-text-1); font-weight:800; font-size:20px }
main { max-width:800px; margin:auto; padding:32px 18px 64px; overflow-wrap:anywhere }
</style>
