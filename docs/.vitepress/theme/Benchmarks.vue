<script setup lang="ts">
import { computed } from 'vue'
import { useData } from 'vitepress'
const { localeIndex } = useData()
const en = computed(() => localeIndex.value === 'en')
</script>

<template>
  <section v-if="localeIndex !== 'v3'" class="results">
    <div class="results-heading">
      <h2>{{ en ? 'V3 vs. V4 in numbers' : 'V4 比 V3 快多少？' }}</h2>
      <a href="/v3-v4.html">{{ en ? 'Full results (中文)' : '查看完整对比' }} →</a>
    </div>
    <dl>
      <div>
        <dt>{{ en ? 'First audio from startup' : '启动到收到首段语音' }}</dt>
        <dd>0.29 <small>{{ en ? 's' : '秒' }}</small></dd>
        <dd>{{ en ? 'Yasuo R, before browser and device latency' : '亚索大招，不含浏览器和声卡延迟' }}</dd>
      </div>
      <div>
        <dt>{{ en ? 'Faster batch export' : '四位英雄全皮肤导出速度' }}</dt>
        <dd>7.5<small> ×</small></dd>
        <dd>{{ en ? '1,407 WEM files in 2.91 s, down from 21.78 s' : '1,407 份 WEM，21.78 秒降到 2.91 秒' }}</dd>
      </div>
      <div>
        <dt>{{ en ? 'Time saved on a full export' : '整库导出节省时间' }}</dt>
        <dd>16 <small>{{ en ? 'min' : '分' }}</small> 48 <small>{{ en ? 's' : '秒' }}</small></dd>
        <dd>{{ en ? '24:21 to 7:33, with 4,658 more files' : '24 分 21 秒降到 7 分 33 秒，多保留 4,658 份' }}</dd>
      </div>
    </dl>
    <p>{{ en ? 'Windows 11 · CN 16.24 · Portable workbench startup. Export times compare V3.11.1 and a V4 development build in new folders.' : 'Windows 11 同机实测，国服 16.24。首段语音使用便携版工作台，导出对比 V3.11.1 与 V4 开发版，均从新目录开始。' }}</p>
  </section>
</template>
