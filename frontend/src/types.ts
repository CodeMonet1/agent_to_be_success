export type Mode = 'offline' | 'live'

export interface Lesson {
  id: string
  title: string
  stage: string
  minutes: number
  prerequisites: string[]
  available: boolean
}

export interface Stage {
  id: string
  title: string
  lessons: Lesson[]
}

export interface Catalog {
  title: string
  weekly_hours: [number, number]
  stages: Stage[]
}

export interface Guide {
  intro: string
  goals: string[]
  principles: string[]
  flow: string[]
  lab: string
  code_file: string
  code: string
  failure: string
  comparison: string
  exercises: string[]
  interview: string[]
  checklist: string[]
  references: { title: string; url: string }[]
}

export interface LessonDetail {
  lesson: Lesson
  guide: Guide | null
  dependencies: Record<string, string>
  fields: LabField[]
  supports_model: boolean
  live_enabled: boolean
}

export type LabField =
  | { type: 'select'; name: string; label: string; default: string; options: Record<string, string> }
  | { type: 'number'; name: string; label: string; default: number; min: number; max: number }
  | { type: 'text'; name: string; label: string; default: string; max: number }
  | { type: 'file'; name: string; label: string; default: string; accept: string }

export interface TraceStep {
  type: 'step'
  title: string
  detail: string
  tone: 'normal' | 'warning'
}

export interface Evidence {
  type: 'evidence'
  question: string
  sources: Record<string, string>
}

export interface ExperimentCase {
  label: string
  metrics: Record<string, string | number>
  output?: string
  prompt?: string
  attempts?: { attempt: number; text: string; error: string }[]
}

export interface RunRecord {
  id: string
  lesson: string
  mode: Mode
  created_at: string
  model: string | null
  settings: Record<string, unknown>
  steps: TraceStep[]
  evidence?: Evidence
  result: {
    title: string
    status: 'completed' | 'failed'
    cases: ExperimentCase[]
    note: string
  }
}

export type RunEvent = TraceStep | Evidence
  | { type: 'start'; mode: Mode; id: string }
  | { type: 'chunk'; label: string; text: string }
  | { type: 'done'; run: RunRecord }
  | { type: 'error'; message: string }
