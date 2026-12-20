<script setup lang="ts">
import { computed } from 'vue'
import { useData } from 'vitepress'
const { frontmatter, localeIndex } = useData()
const updatedOn = computed(() => {
  const date = frontmatter.value.release?.updatedAt || frontmatter.value.release?.publishedAt
  return date ? new Intl.DateTimeFormat('en-CA', {
    timeZone: 'Asia/Hong_Kong', year: 'numeric', month: '2-digit', day: '2-digit',
  }).format(new Date(date)) : ''
})
</script>

<template>
  <div v-if="frontmatter.release" class="release-info">
    <p v-if="frontmatter.release.prerelease" class="release-note">
      <template v-if="localeIndex === 'en'">
        V4 is in preview. For a stable release, use <a href="/v3/">V3</a>.
      </template>
      <template v-else>
        V4 仍在测试中，日常使用可选 <a href="/v3/">V3 稳定版</a>。
      </template>
    </p>
    <p v-if="localeIndex !== 'v3'" class="release-note">
      <template v-if="localeIndex === 'en'">
        Used V3? Build your V4 library in a new folder.
        <a href="/en/audio-and-output.html#v3-output">What to keep</a>
      </template>
      <template v-else>
        用过 V3？请在新目录重建媒体库。<a href="/audio-and-output.html#如何处理-v3-输出目录">旧文件怎么处理？</a>
      </template>
    </p>
    <span v-if="updatedOn">{{ localeIndex === 'en' ? 'Updated' : '更新于' }} {{ updatedOn }}</span>
    <span v-if="localeIndex === 'v3'">Windows x64</span>
    <span v-else>Windows x64 · Linux x86_64 · macOS arm64</span>
  </div>
</template>
