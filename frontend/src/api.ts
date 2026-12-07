import type { Mode, RunEvent } from './types'

async function assertOk(response: Response) {
  if (response.ok) return
  const body = await response.json().catch(() => null)
  const detail = body?.detail
  if (typeof detail === 'string') throw new Error(detail)
  if (Array.isArray(detail) && detail.length) {
    const field = detail[0].loc?.at(-1)
    throw new Error(field ? `请检查输入字段 ${field}（HTTP ${response.status}）` : '请检查实验输入')
  }
  throw new Error(`请求失败（HTTP ${response.status}）`)
}

export async function readJson<T>(path: string, signal?: AbortSignal): Promise<T> {
  const response = await fetch(path, { signal })
  await assertOk(response)
  return response.json()
}

export async function streamRun(
  lesson: string, mode: Mode, settings: Record<string, unknown>,
  signal: AbortSignal, onEvent: (event: RunEvent) => void,
) {
  const response = await fetch(`/api/lessons/${lesson}/runs`, {
    method: 'POST', signal,
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ mode, settings }),
  })
  await assertOk(response)
  if (!response.body) throw new Error('浏览器无法读取实验事件')
  const decoder = new TextDecoder()
  const reader = response.body.getReader()
  const sse = response.headers.get('content-type')?.includes('text/event-stream')
  let buffer = ''
  let finished = false
  function consume(text: string) {
    const event: RunEvent = JSON.parse(text)
    if (event.type === 'error') throw new Error(event.message)
    if (event.type === 'done') finished = true
    onEvent(event)
  }
  function consumeFrame(frame: string) {
    if (sse) {
      const data = frame.split(/\r?\n/).filter(line => line.startsWith('data:'))
        .map(line => line.slice(5).replace(/^ /, '')).join('\n')
      if (data) consume(data)
    } else if (frame.trim()) consume(frame)
  }
  const delimiter = sse ? /\r?\n\r?\n/ : /\r?\n/
  try {
    while (true) {
      const { value, done } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      const lines = buffer.split(delimiter)
      buffer = lines.pop() ?? ''
      for (const line of lines) consumeFrame(line)
    }
    buffer += decoder.decode()
    if (buffer.trim()) consumeFrame(buffer)
    if (!finished) throw new Error('实验流提前结束，请重试')
  } finally {
    await reader.cancel().catch(() => undefined)
    reader.releaseLock()
  }
}
