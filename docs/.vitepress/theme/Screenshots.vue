<script setup lang="ts">
import { computed, ref } from 'vue'
import { useData } from 'vitepress'
import legacy from '../../v3/docs/images/app_icon.svg'
import hextech from '../../images/workbench-hextech.png'
import skins from '../../images/workbench-skins.png'
import batch from '../../images/workbench-batch.png'
import light from '../../images/workbench.png'

const { localeIndex } = useData()
const en = computed(() => localeIndex.value === 'en')
const shots = [
  { src: hextech, zh: '技能试听', en: 'Preview' },
  { src: skins, zh: '皮肤对照', en: 'Skins' },
  { src: batch, zh: '批量导出', en: 'Export' },
  { src: light, zh: '清爽主题', en: 'Light theme' },
]
const selected = ref(0)
const shot = computed(() => shots[selected.value])
</script>

<template>
  <img v-if="localeIndex === 'v3'" class="image-src" :src="legacy" alt="Lol Audio Unpack V3">
  <figure v-else class="screens">
    <a :href="shot.src" target="_blank" rel="noopener" :title="en ? 'View full size' : '查看原图'">
      <img :key="shot.src" :src="shot.src" :alt="en ? 'Audio workbench · ' + shot.en : '本机声音工作台 · ' + shot.zh" fetchpriority="high">
    </a>
    <figcaption>
      <button v-for="(item, index) in shots" :key="item.src" type="button"
        :aria-pressed="selected === index" @click="selected = index">{{ en ? item.en : item.zh }}</button>
    </figcaption>
  </figure>
</template>
