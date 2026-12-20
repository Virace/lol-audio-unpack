<script setup lang="ts">
import { useData, useRouter } from 'vitepress'
const { localeIndex, theme } = useData<{ v4Preview?: string }>()
const router = useRouter()

// 版本链接保留原生的新标签页操作。普通点击由路由更新内容，顶栏留在原位。
function switchVersion(event: MouseEvent) {
  if (event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return
  const href = (event.currentTarget as HTMLAnchorElement).href
  event.preventDefault()
  if (href === location.href) return
  if (!document.startViewTransition || matchMedia('(prefers-reduced-motion: reduce)').matches) {
    return router.go(href)
  }
  document.startViewTransition(() => router.go(href))
}
</script>

<template>
  <nav class="editions" :class="{ legacy: localeIndex === 'v3' }"
    :aria-label="localeIndex === 'en' ? 'Version' : '版本切换'">
    <a :href="localeIndex === 'en' ? '/en/' : '/'" target="_self" @click="switchVersion"
      :aria-current="localeIndex !== 'v3' ? 'true' : undefined">
      V4
      <small v-if="theme.v4Preview" :title="theme.v4Preview">
        {{ localeIndex === 'en' ? 'Preview' : '预览版' }}
      </small>
    </a>
    <a href="/v3/" target="_self" @click="switchVersion"
      :aria-current="localeIndex === 'v3' ? 'true' : undefined">V3</a>
  </nav>
</template>
