export type Template = {
  id: string
  name: string
  protocol: string
  base_url: string
  local: boolean
  external: boolean
  custom: boolean
  docs: string
  verified: string
  default_model: string
  plans: { id: string; name: string; base_url: string; note: string }[]
}

export type Provider = {
  id: string
  template: string
  name: string
  protocol: string
  base_url: string
  model: string
  local: boolean
  external: boolean
  plan: string
  has_secret: boolean
  enabled: boolean
  notice: string
  headers?: Record<string, string>
}

export type Hub = {
  disable_external: boolean
  allow_edge_tts: boolean
  providers: Provider[]
  routes: Record<string, { primary: string; fallbacks: string[] }>
  templates: Template[]
  catalog: Record<string, { id: string; name: string; purpose: string; license: string; ram_mb?: number; bytes?: number }[]>
  local: { available: boolean; model: string; reason: string }
  speech: {
    asr: { available: boolean; reason: string; engine: string }
    asr_timeout?: number
    asr_job_timeout?: number
    asr_segment_seconds?: number
    audio_limit?: number
    ffmpeg?: boolean
    ffmpeg_guide?: string
    formats?: { id: string; label: string; needs_ffmpeg: boolean; extensions: string[]; mimes: string[] }[]
    tts: { available: boolean; reason: string }
    tts_engine: string
    tts_engine_label: string
    edge_notice: string
    allow_edge_tts: boolean
    project_edge_tts?: boolean
  }
  keychain: { backend: string; ready: boolean }
  status: { available: boolean; model: string; reason: string; external?: boolean }
}

export const capabilities = [
  ['chat', '对话'],
  ['interpret', '口径解读'],
  ['query', '问数'],
  ['asr', '语音识别'],
  ['tts', '语音合成'],
] as const

export const builtinLabels: Record<string, string> = {
  'builtin-llama': '内置 llama.cpp 小模型',
  ollama: '本机 Ollama',
  lmstudio: '本机 LM Studio',
  llamacpp: '本机 llama.cpp server',
  'funasr-local': '本机 FunASR',
  'sherpa-tts': '离线中文合成',
  'edge-tts': 'edge-tts（文本会发送到外部服务）',
}

export const keychainLabels: Record<string, string> = {
  memory: '内存密钥链',
  macos: 'macOS 钥匙串',
  linux: 'Linux Secret Service',
  windows: 'Windows 凭据管理器',
  none: '不可用',
}
