<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { BookOpen, Check, ChevronDown, ChevronRight, Circle, GraduationCap,
  LockKeyhole, Menu, Network, Route, X } from '@lucide/vue'
import { readJson } from './api'
import { progress } from './progress'
import type { Catalog, Mode } from './types'

const route = useRoute()
const catalog = ref<Catalog>()
const ready = ref(false)
const loadError = ref('')
const menuOpen = ref(false)
const menuButton = ref<HTMLButtonElement>()
const closeButton = ref<HTMLButtonElement>()
const desktop = window.matchMedia('(min-width: 901px)')
const expanded = ref<string[]>([])
const current = computed(() => catalog.value?.stages.flatMap(stage => stage.lessons)
  .find(lesson => lesson.id === route.params.id))
const stage = computed(() => catalog.value?.stages.find(item => item.id === current.value?.stage))
const available = computed(() => catalog.value?.stages.flatMap(item => item.lessons)
  .filter(lesson => lesson.available).length ?? 0)
const done = computed(() => catalog.value?.stages.flatMap(item => item.lessons)
  .filter(lesson => lesson.available && progress.completed.includes(lesson.id)).length ?? 0)
const currentMode = ref<Mode>('offline')
const liveCaption = computed(() => ['L14', 'L15', 'L25', 'L28'].includes(current.value?.id ?? '') ? '真实服务' : '真实模型')

async function load() {
  ready.value = false
  loadError.value = ''
  try {
    catalog.value = await readJson<Catalog>('/api/curriculum')
    ready.value = true
  } catch (error) {
    loadError.value = error instanceof Error ? error.message : '无法加载课程'
  }
}

function toggleStage(id: string) {
  expanded.value = expanded.value.includes(id) ? expanded.value.filter(item => item !== id)
    : [...expanded.value, id]
}

function closeMenu(restoreFocus = false) {
  if (!menuOpen.value) return
  menuOpen.value = false
  if (restoreFocus && !desktop.matches) nextTick(() => menuButton.value?.focus())
}

function openMenu() {
  menuOpen.value = true
  nextTick(() => closeButton.value?.focus())
}

function handleResize(event: MediaQueryListEvent) {
  if (event.matches) closeMenu()
}

watch(() => stage.value?.id, id => {
  if (id && !expanded.value.includes(id)) expanded.value = [...expanded.value, id]
}, { immediate: true })
watch(() => route.path, () => {
  closeMenu()
  currentMode.value = 'offline'
  document.title = `${current.value?.title ?? '课程路线'} · Agent 工程训练场`
})
watch(current, lesson => {
  if (lesson) document.title = `${lesson.title} · Agent 工程训练场`
})

onMounted(() => {
  void load()
  desktop.addEventListener('change', handleResize)
})
onBeforeUnmount(() => desktop.removeEventListener('change', handleResize))
</script>

<template>
  <a class="skip-link" href="#main-content">跳到主要内容</a>
  <div class="shell" @keydown.esc="closeMenu(true)">
    <button v-if="menuOpen" class="mobile-backdrop" type="button" aria-label="关闭课程菜单" @click="closeMenu(true)" />
    <aside id="course-sidebar" class="sidebar" :class="{ 'sidebar-open': menuOpen }" aria-label="课程导航">
      <RouterLink to="/lessons/L01" class="brand" @click="closeMenu()">
        <span class="brand-icon"><Network :size="21" :stroke-width="2.1" /></span>
        <span><strong>Agent 工程训练场</strong><small>研究报告 Agent</small></span>
      </RouterLink>
      <button ref="closeButton" class="icon-button mobile-close" aria-label="关闭课程菜单" type="button" @click="closeMenu(true)">
        <X :size="20" />
      </button>

      <nav class="side-nav" aria-label="课程阶段">
        <RouterLink to="/roadmap" class="roadmap-link" @click="closeMenu()">
          <Route :size="18" /> 课程路线 <ChevronRight :size="15" class="side-chevron" />
        </RouterLink>
        <p class="nav-label">课程目录</p>
        <div v-for="item in catalog?.stages" :key="item.id" class="stage-group">
          <button type="button" class="stage-toggle" :class="{ 'stage-current': stage?.id === item.id }"
            :aria-expanded="expanded.includes(item.id)" :aria-controls="`nav-stage-${item.id}`"
            @click="toggleStage(item.id)">
            <span class="stage-letter">{{ item.id }}</span>
            <span class="stage-title">{{ item.title }}</span>
            <ChevronDown :size="14" class="side-chevron" :class="{ 'is-expanded': expanded.includes(item.id) }" />
          </button>
          <ul v-if="expanded.includes(item.id)" :id="`nav-stage-${item.id}`" class="lesson-nav">
            <li v-for="lesson in item.lessons" :key="lesson.id">
              <RouterLink :to="`/lessons/${lesson.id}`" :title="lesson.title" @click="closeMenu()">
                <span class="mono lesson-number">{{ lesson.id }}</span><span>{{ lesson.title }}</span>
                <Check v-if="progress.completed.includes(lesson.id)" :size="14" aria-label="已完成" />
                <LockKeyhole v-else-if="!lesson.available" :size="12" aria-label="待实现" />
              </RouterLink>
            </li>
          </ul>
        </div>
      </nav>

      <div v-if="catalog" class="side-progress">
        <div class="progress-heading">
          <span><GraduationCap :size="17" /> 学习进度</span>
          <span class="mono">{{ done }} / {{ available }}</span>
        </div>
        <progress :value="done" :max="available || 1" aria-label="已开放课程的完成进度" />
        <small>每周 {{ catalog.weekly_hours.join('–') }} 小时 · {{ available }} 节已开放</small>
      </div>
    </aside>

    <div class="workspace" :inert="menuOpen">
      <header class="topbar">
        <div class="breadcrumb">
          <button ref="menuButton" type="button" class="icon-button mobile-menu" aria-label="打开课程菜单"
            aria-controls="course-sidebar" :aria-expanded="menuOpen" @click="openMenu"><Menu :size="22" /></button>
          <RouterLink to="/roadmap"><BookOpen :size="16" /><span>课程路线</span></RouterLink>
          <template v-if="stage">
            <ChevronRight :size="14" />
            <span class="breadcrumb-stage">阶段 {{ stage.id }}</span>
            <ChevronRight :size="14" />
            <strong>{{ current?.id }}</strong>
          </template>
        </div>
        <span v-if="ready" class="mode-chip" :class="{ 'mode-live': currentMode === 'live' }">
          <Circle :size="8" fill="currentColor" /> {{ currentMode === 'live' ? liveCaption : '离线演示' }}
        </span>
      </header>
      <main id="main-content" class="main-content" tabindex="-1">
        <div v-if="loadError" class="surface loading-panel" role="alert">
          <h1>课程暂时无法加载</h1>
          <p>{{ loadError }}</p><button type="button" class="primary-button" @click="load">重试</button>
        </div>
        <p v-else-if="!ready" class="loading-panel" role="status">正在加载课程…</p>
        <RouterView v-else v-slot="{ Component }">
          <component :is="Component" :key="route.path" :catalog="catalog"
            @mode-change="currentMode = $event" />
        </RouterView>
      </main>
    </div>
  </div>
</template>
