<script setup lang="ts">
import { computed } from 'vue'
import { ArrowRight, BookOpen, Check, Clock3, FlaskConical, LockKeyhole, Route } from '@lucide/vue'
import { progress } from './progress'
import type { Catalog } from './types'

const props = defineProps<{ catalog: Catalog }>()
const lessons = computed(() => props.catalog.stages.flatMap(stage => stage.lessons))
const available = computed(() => lessons.value.filter(lesson => lesson.available))
const next = computed(() => available.value.find(lesson => !progress.completed.includes(lesson.id)) ?? available.value[0])
</script>

<template>
  <header class="lesson-hero roadmap-hero">
    <div class="hero-copy">
      <div class="hero-context"><Route :size="17" /><span>Python Agent 应用工程</span></div>
      <h1>课程路线</h1>
      <p>从写出第一个异步接口开始，逐步完成可溯源、可审批的研究报告 Agent。</p>
      <div class="hero-meta">
        <span><BookOpen :size="16" /> {{ catalog.stages.length }} 个阶段 · {{ lessons.length }} 节课</span>
        <span><Clock3 :size="16" /> 每周 {{ catalog.weekly_hours.join('–') }} 小时</span>
      </div>
    </div>
    <RouterLink v-if="next" :to="`/lessons/${next.id}`" class="hero-button">继续学习 {{ next.id }} <ArrowRight :size="17" /></RouterLink>
  </header>
  <div class="roadmap-heading"><h2>全部课程</h2><span class="content-chip">{{ available.length }} / {{ lessons.length }} 节已开放</span></div>
  <div class="roadmap-grid">
    <section v-for="stage in catalog.stages" :key="stage.id" class="surface stage-card">
      <h3><span class="section-icon mono">{{ stage.id }}</span>{{ stage.title }}</h3>
      <ul>
        <li v-for="lesson in stage.lessons" :key="lesson.id">
          <RouterLink :to="`/lessons/${lesson.id}`">
            <span class="mono">{{ lesson.id }}</span><span class="roadmap-lesson-title">{{ lesson.title }}</span>
            <span v-if="progress.completed.includes(lesson.id)" class="roadmap-available"><Check :size="14" /> 已完成</span>
            <span v-else-if="lesson.available" class="roadmap-available"><FlaskConical :size="14" /> 可运行</span>
            <span v-else><LockKeyhole :size="13" /> 待实现</span>
          </RouterLink>
        </li>
      </ul>
    </section>
  </div>
</template>
