<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { Check, Download, FileCheck2, Save } from '@lucide/vue'

interface Report {
  id: string
  question: string
  body: string
  version: number
  mode: 'offline' | 'live'
  state: 'pending' | 'approved' | 'rejected' | 'cancelled' | 'revision_exhausted'
  evidence: { citation: number; name: string; location: string; version: string; text: string }[]
}

const states = { pending: '待审批', approved: '已批准', rejected: '已拒绝', cancelled: '已取消',
  revision_exhausted: '修订次数已用尽' }
const report = ref<Report>()
const sources = ref<string[]>([])
const selected = ref<string[]>([])
const question = ref('怎样交付可追溯的研究报告？')
const edit = ref('')
const status = ref('')
const error = ref('')
const busy = ref(false)
const liveEnabled = ref(false)
const mode = ref<Report['mode']>('offline')
const tokenKey = 'agent-engineering-lab:research-token'
const reportKey = 'agent-engineering-lab:report'
let token = ''
let requestId = crypto.randomUUID()

async function api(path: string, method = 'GET', body?: unknown) {
  const isForm = body instanceof FormData
  const response = await fetch(`/api/reports${path}`, {
    method,
    headers: isForm ? { Authorization: `Bearer ${token}` } :
      { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
    body: isForm ? body : body ? JSON.stringify(body) : undefined,
  })
  if (!response.ok) {
    const detail = await response.json()
    throw new Error(typeof detail.detail === 'string' ? detail.detail : '请检查提交的内容')
  }
  return response
}

function show(item: Report) {
  report.value = item
  edit.value = item.body
  localStorage.setItem(reportKey, item.id)
}

async function run(action: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  status.value = ''
  try { await action() }
  catch (cause) { error.value = cause instanceof Error ? cause.message : '任务操作失败' }
  finally { busy.value = false }
}

async function load() {
  token = localStorage.getItem(tokenKey) ?? ''
  if (!token) {
    const session = await (await api('/session', 'POST')).json()
    token = session.token
    localStorage.setItem(tokenKey, token)
  }
  sources.value = await (await api('/sources')).json()
  liveEnabled.value = (await (await api('/capabilities')).json()).live_enabled
  selected.value = sources.value.slice(0, 2)
  const reportId = localStorage.getItem(reportKey)
  if (reportId) show(await (await api(`/${reportId}`)).json())
}

function create() {
  void run(async () => {
    show(await (await api('', 'POST', {
      question: question.value, sources: selected.value, request_id: requestId, mode: mode.value,
    })).json())
    requestId = crypto.randomUUID()
    status.value = '草稿已生成，等待审批。'
  })
}

function upload(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  void run(async () => {
    try {
      if (file.size > 1_000_000) throw new Error('请选择 1 MB 以内的资料。')
      const data = new FormData()
      data.append('file', file)
      const uploaded = await (await api('/sources', 'POST', data)).json()
      sources.value = await (await api('/sources')).json()
      if (!selected.value.includes(uploaded.name) && selected.value.length < 5) selected.value.push(uploaded.name)
      status.value = `${uploaded.name} 已接入，共 ${uploaded.chunks} 个片段。`
    } finally {
      input.value = ''
    }
  })
}

function update(action: 'edit' | 'approve' | 'reject' | 'cancel') {
  const current = report.value
  if (!current) return
  void run(async () => {
    const url = `/${current.id}`
    const response = action === 'edit' ? await api(`${url}/draft`, 'PUT', { version: current.version, text: edit.value })
      : action === 'cancel' ? await api(`${url}/cancel`, 'POST')
        : await api(`${url}/decision`, 'POST', { version: current.version, approved: action === 'approve' })
    show(await response.json())
    status.value = action === 'edit' ? '修订已处理。' : '任务状态已更新。'
  })
}

function download() {
  if (!report.value) return
  const { id, version } = report.value
  void run(async () => {
    const text = await (await api(`/${id}/export`)).text()
    const link = document.createElement('a')
    link.href = URL.createObjectURL(new Blob([text], { type: 'text/markdown;charset=utf-8' }))
    link.download = `research-${id.slice(0, 8)}-v${version}.md`
    link.click()
    setTimeout(() => URL.revokeObjectURL(link.href), 1000)
    status.value = '已导出批准版本。'
  })
}

function reset() {
  report.value = undefined
  error.value = ''
  status.value = ''
  localStorage.removeItem(reportKey)
}

onMounted(() => run(load))
</script>

<template>
  <section class="surface lab-panel report-workspace" aria-labelledby="report-workspace-title">
    <div class="lab-heading">
      <span class="lab-icon"><FileCheck2 :size="20" /></span>
      <div><h2 id="report-workspace-title">研究报告工作台</h2><p>选择资料、核对证据并审批草稿</p></div>
    </div>
    <form v-if="!report" class="lab-form" @submit.prevent="create">
      <label class="field"><span>研究问题</span><textarea v-model="question" maxlength="500" rows="3" required /></label>
      <label v-if="liveEnabled" class="field"><span>生成模式</span>
        <select v-model="mode"><option value="offline">离线草稿</option><option value="live">真实模型 · 可能计费</option></select>
      </label>
      <p v-if="mode === 'live'" class="mode-notice">问题和入选证据片段会发送给配置的模型服务。</p>
      <fieldset class="settings" :disabled="busy">
        <legend>选用资料</legend>
        <label v-for="name in sources" :key="name" class="report-source">
          <input v-model="selected" type="checkbox" :value="name"
            :disabled="selected.length >= 5 && !selected.includes(name)" />{{ name }}
        </label>
      </fieldset>
      <label class="field"><span>上传我的资料（选填）</span>
        <input type="file" accept=".md,.txt,.pdf" :disabled="busy" @change="upload" />
      </label>
      <button type="submit" class="primary-button" :disabled="busy || !selected.length">
        {{ mode === 'offline' ? '生成离线草稿' : '使用真实模型生成' }}
      </button>
    </form>
    <div v-else class="lab-form">
      <div class="result-heading"><strong>稿件 v{{ report.version }}</strong><span class="content-chip">{{ states[report.state] }}</span></div>
      <p class="result-note">{{ report.mode === 'live' ? '真实模型生成' : '离线草稿' }}</p>
      <label class="field"><span>草稿正文</span>
        <textarea v-model="edit" :readonly="report.state !== 'pending'" maxlength="8000" rows="10" />
      </label>
      <details class="result-block">
        <summary>查看来源原文（{{ report.evidence.length }}）</summary>
        <dl class="evidence-list">
          <template v-for="source of report.evidence" :key="source.citation">
            <dt><strong>[{{ source.citation }}] {{ source.name }}</strong> · {{ source.location }}</dt>
            <dd>{{ source.text }}</dd>
          </template>
        </dl>
      </details>
      <div v-if="report.state === 'pending'" class="report-actions">
        <button type="button" class="secondary-button" :disabled="busy || edit === report.body" @click="update('edit')"><Save :size="16" />保存修订</button>
        <button type="button" class="primary-button" :disabled="busy || edit !== report.body" @click="update('approve')"><Check :size="16" />批准当前稿</button>
        <button type="button" class="text-button" :disabled="busy" @click="update('reject')">拒绝</button>
        <button type="button" class="text-button" :disabled="busy" @click="update('cancel')">取消任务</button>
      </div>
      <div v-else class="report-actions">
        <button v-if="report.state === 'approved'" type="button" class="primary-button" :disabled="busy" @click="download">
          <Download :size="16" />导出批准稿
        </button>
        <button type="button" class="secondary-button" :disabled="busy" @click="reset">新建研究任务</button>
      </div>
    </div>
    <p v-if="status" class="result-note" role="status">{{ status }}</p>
    <p v-if="error" class="mode-notice" role="alert">{{ error }}</p>
  </section>
</template>
