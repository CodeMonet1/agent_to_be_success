import { reactive } from 'vue'

const STORAGE = 'agent-engineering-lab:progress:v1'
interface Progress {
  checked: Record<string, number[]>
  completed: string[]
}

function readProgress(): Progress {
  try {
    const value = JSON.parse(localStorage.getItem(STORAGE) ?? 'null')
    if (value && value.checked && Array.isArray(value.completed)) return value
  } catch {
    // The current visit can still track progress when browser storage is unavailable.
  }
  return { checked: {}, completed: [] }
}

export const progress = reactive(readProgress())

export function setCheck(id: string, index: number, checked: boolean, total: number) {
  const selections = new Set(progress.checked[id] ?? [])
  if (checked) selections.add(index)
  else selections.delete(index)
  progress.checked[id] = [...selections]
  const completed = new Set(progress.completed)
  if (selections.size === total) completed.add(id)
  else completed.delete(id)
  progress.completed = [...completed]
  try {
    localStorage.setItem(STORAGE, JSON.stringify(progress))
  } catch {
    // Keep the in-memory checklist available.
  }
}
