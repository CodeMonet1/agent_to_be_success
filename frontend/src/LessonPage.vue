<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { ArrowDown, ArrowLeft, ArrowRight, BookOpen, Check, ChevronRight, ClipboardCheck, Clock3,
  CodeXml, ExternalLink, FileText, FlaskConical, GitBranch, ListChecks, LockKeyhole,
  MessageSquareText, Network, Target } from '@lucide/vue'
import { readJson } from './api'
import LabPanel from './LabPanel.vue'
import ReportWorkspace from './ReportWorkspace.vue'
import { progress, setCheck } from './progress'
import type { Catalog, LessonDetail, Mode } from './types'

const props = defineProps<{ catalog: Catalog }>()
defineEmits<{ 'mode-change': [mode: Mode] }>()
const route = useRoute()
const id = String(route.params.id)
const all = props.catalog.stages.flatMap(stage => stage.lessons)
const lesson = all.find(lesson => lesson.id === id)
const stage = props.catalog.stages.find(stage => stage.id === lesson?.stage)
const next = all[all.findIndex(item => item.id === id) + 1]
const previous = all[all.findIndex(item => item.id === id) - 1]
const detail = ref<LessonDetail>()
const error = ref('')
const loading = ref(false)
const section = ref('intro')
const controller = new AbortController()
const guide = computed(() => detail.value?.guide)
const timeLabel = computed(() => {
  const minutes = lesson?.minutes ?? 0
  const hours = Math.floor(minutes / 60)
  return `${hours} 小时${minutes % 60 ? ` ${minutes % 60} 分钟` : ''}`
})
const clues = [{ key: 'intro', name: '课程说明', icon: BookOpen },
  { key: 'practice', name: '练习与面试', icon: MessageSquareText },
  { key: 'verify', name: '验收清单', icon: ClipboardCheck }]
const diagramNames: Record<string, string[]> = {
  L01: ['请求', '资料 A', '资料 B', '结果'],
  L02: ['问题', '输入预算', '生成', 'Usage'],
  L03: ['证据', 'Prompt v1', 'Prompt v2', '校验'],
}
const names = diagramNames[id]

async function load() {
  if (!lesson?.available) return
  error.value = ''
  loading.value = true
  try {
    detail.value = await readJson<LessonDetail>(`/api/lessons/${id}`, controller.signal)
  } catch (cause) {
    if (!controller.signal.aborted) error.value = cause instanceof Error ? cause.message : '课程加载失败'
  } finally {
    loading.value = false
  }
}

function handleCheck(event: Event, index: number) {
  if (guide.value) setCheck(id, index, (event.target as HTMLInputElement).checked, guide.value.checklist.length)
}

function jumpToLab() {
  const lab = document.getElementById('lab')
  lab?.scrollIntoView()
  lab?.querySelector('select')?.focus({ preventScroll: true })
}

onMounted(load)
onBeforeUnmount(() => controller.abort())
</script>

<template>
  <div v-if="!lesson" class="surface loading-panel">
    <h1>课程不存在</h1><RouterLink to="/roadmap" class="text-button">返回课程路线 <ArrowRight :size="16" /></RouterLink>
  </div>
  <template v-else>
    <header class="lesson-hero">
      <div class="hero-copy">
        <div class="hero-context"><span class="hero-id mono">{{ lesson.id }}</span><span>阶段 {{ stage?.id }} · {{ stage?.title }}</span></div>
        <h1>{{ lesson.title }}</h1>
        <p v-if="guide">{{ guide.intro }}</p>
        <p v-else-if="!lesson.available">本课已列入学习路线，课程内容与实验待实现。</p>
        <div class="hero-meta">
          <span><Clock3 :size="15" /> {{ timeLabel }}</span>
          <span v-if="lesson.available"><FlaskConical :size="15" /> 可运行实验</span>
          <span v-else><LockKeyhole :size="15" /> 待实现</span>
        </div>
      </div>
      <div v-if="names" class="hero-diagram" aria-hidden="true">
        <div class="diagram-node diagram-start"><CodeXml :size="18" /><span>{{ names[0] }}</span></div>
        <div class="diagram-fork"></div>
        <div class="diagram-node diagram-top"><FileText :size="15" /><span>{{ names[1] }}</span></div>
        <div class="diagram-node diagram-bottom"><FileText :size="15" /><span>{{ names[2] }}</span></div>
        <div class="diagram-join"></div>
        <div class="diagram-node diagram-end"><Check :size="17" /><span>{{ names[3] }}</span></div>
      </div>
    </header>

    <div v-if="!lesson.available" class="surface planned-panel">
      <span class="section-icon"><LockKeyhole :size="21" /></span>
      <h2>课程待实现</h2>
      <p v-if="previous">前置课程 <RouterLink :to="`/lessons/${previous.id}`" class="text-button">{{ previous.id }} {{ previous.title }}</RouterLink></p>
      <RouterLink to="/roadmap" class="secondary-button">查看课程路线 <ArrowRight :size="16" /></RouterLink>
    </div>
    <p v-else-if="loading" class="loading-panel" role="status">正在加载课程说明…</p>
    <div v-else-if="error" class="surface loading-panel" role="alert">
      <p>{{ error }}</p><button type="button" class="primary-button" @click="load">重试</button>
    </div>

    <template v-if="guide">
      <nav class="lesson-toolbar" aria-label="本课内容">
        <div class="lesson-tabs">
          <button v-for="item in clues" :key="item.key" type="button" :aria-pressed="section === item.key"
            :class="{ selected: section === item.key }" @click="section = item.key">
            <component :is="item.icon" :size="17" /><span>{{ item.name }}</span>
          </button>
        </div>
        <button type="button" class="text-button jump-lab" @click="jumpToLab">实验 <ArrowDown :size="15" /></button>
      </nav>
      <div class="lesson-columns">
        <div class="lesson-body">
          <template v-if="section === 'intro'">
            <section class="surface lesson-card">
              <div class="section-heading"><span class="section-icon"><Target :size="20" /></span><h2>学习目标</h2></div>
              <ul class="objective-list">
                <li v-for="goal in guide.goals" :key="goal"><Check :size="17" aria-hidden="true" /><span>{{ goal }}</span></li>
              </ul>
              <div class="prerequisite"><BookOpen :size="15" /><span>前置课程</span>
                <RouterLink v-if="previous" :to="`/lessons/${previous.id}`">{{ previous.id }} {{ previous.title }}</RouterLink>
                <span v-else>无 · 有基础 Python 语法经验即可</span>
              </div>
            </section>
            <section class="surface lesson-card">
              <div class="section-heading"><span class="section-icon"><GitBranch :size="20" /></span><h2>执行流程</h2></div>
              <ol class="flow-list">
                <li v-for="(label, index) in guide.flow" :key="label">
                  <span>{{ label }}</span><ChevronRight v-if="index < guide.flow.length - 1" :size="15" aria-hidden="true" />
                </li>
              </ol>
            </section>
            <section class="surface lesson-card">
              <div class="section-heading"><span class="section-icon"><Network :size="20" /></span><h2>核心原理</h2></div>
              <p v-for="principle in guide.principles" :key="principle">{{ principle }}</p>
              <figure class="code-sample">
                <figcaption><CodeXml :size="15" /><span>{{ guide.code_file }}</span></figcaption>
                <pre tabindex="0" aria-label="关键代码，可横向滚动"><code>{{ guide.code }}</code></pre>
              </figure>
            </section>
            <section class="surface lesson-card">
              <div class="section-heading"><span class="section-icon"><FlaskConical :size="20" /></span><h2>失败案例与结果对照</h2></div>
              <p>{{ guide.failure }}</p><p>{{ guide.comparison }}</p>
            </section>
            <section class="surface lesson-card">
              <div class="section-heading"><span class="section-icon"><BookOpen :size="20" /></span><h2>参考文档</h2></div>
              <ul class="reference-list">
                <li v-for="reference in guide.references" :key="reference.url">
                  <a :href="reference.url" target="_blank" rel="noopener noreferrer">{{ reference.title }} <ExternalLink :size="14" /></a>
                </li>
              </ul>
              <div class="dependency-chips">
                <span v-for="(version, name) in detail?.dependencies" :key="name" class="content-chip mono">{{ name }} {{ version }}</span>
              </div>
            </section>
          </template>
          <template v-else-if="section === 'practice'">
            <section class="surface lesson-card">
              <div class="section-heading"><span class="section-icon"><CodeXml :size="20" /></span><h2>分级练习</h2></div>
              <ol class="prompt-list"><li v-for="exercise in guide.exercises" :key="exercise">{{ exercise }}</li></ol>
            </section>
            <section class="surface lesson-card">
              <div class="section-heading"><span class="section-icon"><MessageSquareText :size="20" /></span><h2>面试题与追问</h2></div>
              <ol class="prompt-list"><li v-for="question in guide.interview" :key="question">{{ question }}</li></ol>
            </section>
          </template>
          <section v-else class="surface lesson-card">
            <div class="section-heading"><span class="section-icon"><ListChecks :size="20" /></span><h2>验收清单</h2>
              <span class="content-chip">{{ progress.checked[id]?.length ?? 0 }} / {{ guide.checklist.length }}</span></div>
            <p>完成检查后逐项勾选。进度保存在当前浏览器。</p>
            <ul class="checklist">
              <li v-for="(item, index) in guide.checklist" :key="item">
                <label><input type="checkbox" :checked="progress.checked[id]?.includes(index)" @change="handleCheck($event, index)" />{{ item }}</label>
              </li>
            </ul>
          </section>
          <div class="lesson-pager">
            <RouterLink v-if="previous" :to="`/lessons/${previous.id}`"><ArrowLeft :size="16" /> 上一课</RouterLink>
            <RouterLink v-if="next" :to="`/lessons/${next.id}`">下一课 · {{ next.id }} <ArrowRight :size="16" /></RouterLink>
          </div>
        </div>
        <div v-if="detail" class="experiment-column">
          <ReportWorkspace v-if="id === 'L32'" />
          <LabPanel :lesson="id" :description="guide.lab" :fields="detail.fields"
            :supports-model="detail.supports_model" :live-enabled="detail.live_enabled" @mode-change="$emit('mode-change', $event)" />
        </div>
      </div>
    </template>
  </template>
</template>
