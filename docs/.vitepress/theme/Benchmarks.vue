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
        <dt>{{ en ? 'Export and conversion speedup' : '批量导出和转码速度' }}</dt>
        <dd>6.8<small> ×</small></dd>
        <dd>{{ en ? '1,407 WEMs and 642 WAVs in 5.16 s, down from 35.03 s' : '1,407 份 WEM 和 642 份 WAV，35.03 秒降到 5.16 秒' }}</dd>
      </div>
      <div>
        <dt>{{ en ? 'Time saved on a full export' : '整库导出节省时间' }}</dt>
        <dd>16 <small>{{ en ? 'min' : '分' }}</small> 48 <small>{{ en ? 's' : '秒' }}</small></dd>
        <dd>{{ en ? '24:21 to 7:33, with 4,658 more files' : '24 分 21 秒降到 7 分 33 秒，多保留 4,658 份' }}</dd>
      </div>
    </dl>
    <p>{{ en ? 'Windows 11 · CN 16.24 · Batch results compare V3.11.1 with V4 pre.2 from source in new folders. Portable startup and full export were measured on earlier V4 builds.' : 'Windows 11 同机实测，国服 16.24。批量导出和转码对比 V3.11.1 与 V4 pre.2 源码版，均从新目录开始。便携版启动和整库导出为早期 V4 实测。' }}</p>
  </section>
</template>
