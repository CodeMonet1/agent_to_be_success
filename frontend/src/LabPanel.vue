<script setup lang="ts">
import { computed, onBeforeUnmount, reactive, ref, watch } from 'vue'
import { Activity, Braces, CircleAlert, FlaskConical, History, LoaderCircle, Play,
  Square, Terminal, Timer, ToggleRight } from '@lucide/vue'
import { readJson, streamRun } from './api'
import type { Evidence, LabField, Mode, RunEvent, RunRecord, TraceStep } from './types'

const props = defineProps<{ lesson: string; description: string; liveEnabled: boolean;
  supportsModel: boolean; fields: LabField[] }>()
const emit = defineEmits<{ 'mode-change': [mode: Mode] }>()
const mode = ref<Mode>('offline')
const experiment = ref('compare')
const delayA = ref(420)
const delayB = ref(680)
const question = ref('如何判断一份研究草稿的引用是否可追溯？')
const temperature = ref(0.2)
const topP = ref(0.9)
const maxTokens = ref(160)
const fixture = ref('direct')
const customInputs = reactive<Record<string, string | number>>(Object.fromEntries(props.fields.map(field =>
  [field.name, field.default])))
const mediaReading = ref(false)
const mediaError = ref('')
const semantic = props.lesson === 'L14' || props.lesson === 'L15'
const tracing = props.lesson === 'L25'
const queue = props.lesson === 'L28'
const steps = ref<TraceStep[]>([])
const chunks = ref<Record<string, string>>({})
const evidence = ref<Evidence>()
const outcome = ref<RunRecord>()
const failure = ref('')
const cancelled = ref(false)
const previous = ref<RunRecord[]>()
const historyError = ref('')
const historyOpen = ref(false)
const running = ref(false)
let controller: AbortController | undefined
let historyController: AbortController | undefined
const scenarioName = computed(() => props.lesson === 'L01' ? '实验场景' : '验证场景')
const phase = computed(() => {
  if (running.value) return '运行中'
  if (failure.value || outcome.value?.result.status === 'failed') return '实验失败'
  if (cancelled.value) return '已停止'
  if (outcome.value) return '已结束'
  return '待运行'
})

function clearCurrent() {
  steps.value = []
  chunks.value = {}
  evidence.value = undefined
  outcome.value = undefined
  failure.value = ''
  cancelled.value = false
}

function show(run: RunRecord) {
  clearCurrent()
  steps.value = run.steps
  evidence.value = run.evidence
  outcome.value = run
}

function receive(event: RunEvent) {
  switch (event.type) {
    case 'step': steps.value.push(event); break
    case 'chunk': chunks.value[event.label] = (chunks.value[event.label] ?? '') + event.text; break
    case 'evidence': evidence.value = event; break
    case 'done': show(event.run); break
  }
}

function settings(): Record<string, unknown> {
  if (props.fields.length) return { ...customInputs }
  if (props.lesson === 'L01') return { scenario: experiment.value, delay_a: delayA.value, delay_b: delayB.value }
  if (props.lesson === 'L03') return { scenario: experiment.value, case: fixture.value }
  return { scenario: experiment.value, question: question.value, temperature: temperature.value,
    top_p: topP.value, max_tokens: maxTokens.value }
}

async function attach(event: Event, name: string) {
  const file = (event.target as HTMLInputElement).files?.[0]
  mediaError.value = ''
  delete customInputs.file_name
  customInputs[name] = ''
  if (!file) return
  if (file.size > 1_000_000) {
    mediaError.value = '请选择 1 MB 以内的资料。'
    return
  }
  mediaReading.value = true
  try {
    const bytes = new Uint8Array(await file.arrayBuffer())
    const groups = []
    for (let index = 0; index < bytes.length; index += 8192) {
      groups.push(String.fromCharCode(...bytes.subarray(index, index + 8192)))
    }
    customInputs.file_name = file.name
    customInputs[name] = btoa(groups.join(''))
  } catch {
    mediaError.value = '无法读取此文件。'
  } finally {
    mediaReading.value = false
  }
}

async function launch() {
  if (running.value || mediaReading.value || mediaError.value) return
  clearCurrent()
  const request = new AbortController()
  controller = request
  running.value = true
  try {
    await streamRun(props.lesson, mode.value, settings(), request.signal, receive)
    if (historyOpen.value) void fetchHistory()
  } catch (error) {
    if (request.signal.aborted) cancelled.value = true
    else failure.value = error instanceof Error ? error.message : '实验运行失败'
  } finally {
    running.value = false
    if (controller === request) controller = undefined
  }
}

async function fetchHistory() {
  historyController?.abort()
  const request = new AbortController()
  historyController = request
  previous.value = undefined
  historyError.value = ''
  try {
    previous.value = await readJson<RunRecord[]>(`/api/lessons/${props.lesson}/runs?mode=${mode.value}`, request.signal)
  } catch {
    if (!request.signal.aborted) historyError.value = '无法加载实验记录，请重试。'
  }
}

function toggleHistory() {
  historyOpen.value = !historyOpen.value
  if (historyOpen.value) void fetchHistory()
  else historyController?.abort()
}

const formatDate = new Intl.DateTimeFormat('zh-CN', {
  month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit',
})
watch(mode, value => {
  experiment.value = 'compare'
  for (const field of props.fields) customInputs[field.name] = field.default
  clearCurrent()
  if (historyOpen.value) void fetchHistory()
  emit('mode-change', value)
})
onBeforeUnmount(() => {
  controller?.abort()
  historyController?.abort()
})
</script>

<template>
  <section id="lab" class="surface lab-panel" aria-labelledby="lab-title">
    <div class="lab-heading">
      <span class="lab-icon"><FlaskConical :size="20" /></span>
      <div><h2 id="lab-title">运行实验</h2><p>在浏览器里验证本课机制</p></div>
      <button type="button" class="icon-button history-button" :aria-expanded="historyOpen"
        aria-controls="run-history" aria-label="实验历史" title="实验历史" @click="toggleHistory"><History :size="19" /></button>
    </div>
    <div v-if="historyOpen" id="run-history" class="run-history">
      <h3>{{ mode === 'live' ? '真实模型' : '离线' }}运行记录</h3>
      <p v-if="historyError" role="alert">{{ historyError }} <button class="text-button" type="button" @click="fetchHistory">重试</button></p>
      <p v-else-if="previous === undefined" role="status">正在读取…</p>
      <p v-else-if="previous.length === 0">还没有运行记录。</p>
      <ul v-else>
        <li v-for="run in previous" :key="run.id">
          <button class="history-item" type="button" :disabled="running" @click="show(run)">
            <span>{{ run.result.title }} · {{ run.result.status === 'failed' ? '失败' : '完成' }}</span>
            <time :datetime="run.created_at">{{ formatDate.format(new Date(run.created_at)) }}</time>
          </button>
        </li>
      </ul>
    </div>
    <form class="lab-form" @submit.prevent="launch">
      <p class="lab-description">{{ description }}</p>
      <fieldset class="settings" :disabled="running">
        <legend class="visually-hidden">实验参数</legend>
        <label v-if="supportsModel" class="field">
          <span>运行模式 <ToggleRight :size="14" /></span>
          <select v-model="mode">
            <option value="offline">离线演示 · {{ semantic ? '模拟哈希向量' : tracing ? '本地轨迹' : queue ? '本地任务租约' : '模拟模型' }}</option>
            <option value="live" :disabled="!liveEnabled">{{ semantic ? 'BGE + Qdrant' : tracing ? 'Langfuse' : queue ? 'Redis' : '真实模型' }}{{ liveEnabled ? '' : ' · 未配置' }}</option>
          </select>
        </label>
        <p v-if="mode === 'live'" class="mode-notice">
          {{ semantic ? '将加载本机 BGE 模型并访问配置的 Qdrant。' : tracing ? '将发送固定样例的阶段名称、耗时和数量。' :
            queue ? '将使用配置的 Redis 执行短期任务足迹和计数实验。' : '运行会向已配置的模型发送请求，可能产生费用。' }}
        </p>
        <label v-if="lesson === 'L03'" class="field">
          <span>固定样例</span>
          <select v-model="fixture">
            <option value="direct">明确证据</option><option value="insufficient">资料不足</option><option value="conflict">来源冲突</option>
          </select>
        </label>
        <label v-for="field in fields" :key="field.name" class="field">
          <span>{{ field.label }}</span>
          <select v-if="field.type === 'select'" v-model="customInputs[field.name]">
            <option v-for="(label, option) in field.options" :key="option" :value="option"
              :disabled="mode === 'live' && option !== 'compare'">{{ label }}</option>
          </select>
          <input v-else-if="field.type === 'number'" v-model.number="customInputs[field.name]" type="number" :min="field.min" :max="field.max" required />
          <input v-else-if="field.type === 'text'" v-model="customInputs[field.name]" type="text" :maxlength="field.max" />
          <input v-else type="file" :accept="field.accept" :disabled="mediaReading" @change="attach($event, field.name)" />
        </label>
        <label v-if="!fields.length" class="field">
          <span>{{ scenarioName }}</span>
          <select v-model="experiment">
            <template v-if="lesson === 'L01'">
              <option value="compare">串行 vs. 并发</option>
              <option value="timeout">触发超时</option>
              <option value="cancel">主动取消</option>
            </template>
            <template v-else-if="lesson === 'L02'">
              <option value="compare">基线 vs. 调整参数</option>
              <option value="over-budget">触发预算拦截</option>
            </template>
            <template v-else>
              <option value="compare">比较 v1 与 v2</option>
              <option value="repair" :disabled="mode === 'live'">首次失败后修复</option>
              <option value="exhausted" :disabled="mode === 'live'">修复耗尽</option>
            </template>
          </select>
        </label>
        <div v-if="lesson === 'L01'" class="field-grid">
          <label class="field">
            <span>资料 A 延迟 <Timer :size="14" /></span>
            <div class="input-unit"><input v-model.number="delayA" type="number" min="40" max="2000" required /><span>ms</span></div>
          </label>
          <label class="field">
            <span>资料 B 延迟 <Timer :size="14" /></span>
            <div class="input-unit"><input v-model.number="delayB" type="number" min="40" max="2000" required /><span>ms</span></div>
          </label>
        </div>
        <template v-if="lesson === 'L02'">
          <label class="field"><span>研究问题</span><textarea v-model="question" rows="3" maxlength="2000" required /></label>
          <div class="field-grid three-fields">
            <label class="field"><span>Temperature</span><input v-model.number="temperature" type="number" step="0.01" min="0" max="2" required /></label>
            <label class="field"><span>Top-p</span><input v-model.number="topP" type="number" step="0.01" min="0.01" max="1" required /></label>
            <label class="field"><span>输出 Token</span><input v-model.number="maxTokens" type="number" min="16" max="600" required /></label>
          </div>
        </template>
      </fieldset>
      <p v-if="mediaError" class="mode-notice" role="alert">{{ mediaError }}</p>
      <button v-if="!running" type="submit" class="primary-button run-button" :disabled="mediaReading || !!mediaError">
        <Play :size="16" fill="currentColor" />运行实验
      </button>
      <button v-else type="button" class="secondary-button run-button" @click="controller?.abort()"><Square :size="15" />停止接收</button>
    </form>

    <div class="console">
      <div class="console-header">
        <span><Terminal :size="17" /> 实验输出</span>
        <span class="console-state" role="status" :class="{ 'has-output': outcome, 'state-error': failure || outcome?.result.status === 'failed' }">
          <LoaderCircle v-if="running" class="spinning" :size="13" /><span v-else class="state-dot" /> {{ phase }}
        </span>
      </div>
      <div v-if="steps.length === 0 && !failure && !outcome" class="console-empty">
        <Activity :size="24" :stroke-width="1.6" /><p>{{ phase === '待运行' ? '运行后，查看执行轨迹与结果' : phase }}</p>
      </div>
      <ol v-if="steps.length" class="trace-list" aria-label="执行轨迹">
        <li v-for="(step, index) in steps" :key="index" :class="{ warning: step.tone === 'warning' }">
          <span class="trace-dot" /><div><strong>{{ step.title }}</strong><span>{{ step.detail }}</span></div>
        </li>
      </ol>
      <div v-if="failure" class="console-error" role="alert"><CircleAlert :size="16" />{{ failure }}</div>
      <div v-if="running && Object.keys(chunks).length" class="live-output">
        <div v-for="(value, label) in chunks" :key="label"><strong>{{ label }}</strong><pre>{{ value }}</pre></div>
      </div>
    </div>

    <details v-if="evidence" class="result-block">
      <summary><Braces :size="17" />问题与来源原文</summary>
      <p>{{ evidence.question }}</p>
      <dl class="evidence-list">
        <template v-for="(text, id) in evidence.sources" :key="id">
          <dt class="mono">{{ id }}</dt><dd>{{ text }}</dd>
        </template>
      </dl>
    </details>
    <section v-if="outcome" class="results" aria-label="实验结果">
      <div class="result-heading"><h3>{{ outcome.result.title }}</h3><span class="content-chip">{{ outcome.mode === 'live' ? '真实模型' : '离线演示' }}</span></div>
      <p v-if="outcome.model" class="result-note">模型 {{ outcome.model }}</p>
      <p class="result-note">{{ outcome.result.note }}</p>
      <div class="result-cases">
        <details v-for="entry in outcome.result.cases" :key="entry.label" class="result-block" :open="entry.label !== '逐样本结果'">
          <summary>{{ entry.label }}</summary>
          <dl class="metrics">
            <div v-for="(value, label) in entry.metrics" :key="label"><dt>{{ label }}</dt><dd>{{ value }}</dd></div>
          </dl>
          <details v-if="entry.prompt" class="output-details">
            <summary>查看 Prompt 和校验记录</summary>
            <pre>{{ entry.prompt }}</pre>
            <div v-for="attempt in entry.attempts" :key="attempt.attempt">
              <p>第 {{ attempt.attempt }} 次 · {{ attempt.error || '通过校验' }}</p><pre>{{ attempt.text }}</pre>
            </div>
          </details>
          <pre v-else-if="entry.output" class="case-output">{{ entry.output }}</pre>
        </details>
      </div>
    </section>
  </section>
</template>
