import { useState } from 'react'
import { api } from './domain'

type Props = {
  project: string
  message: (text: string) => void
  onText?: (text: string) => void
}

export function SpeechBar({ project, message, onText }: Props) {
  const [busy, setBusy] = useState(false)
  const [note, setNote] = useState('录音只在本机转写。默认使用离线语音合成，文本不会发送到外部服务。')
  const [engine, setEngine] = useState('')
  const [transcript, setTranscript] = useState('')

  const send = async (body: Record<string, unknown>) => {
    setBusy(true)
    try {
      return await api<Record<string, string>>('models', { project, ...body })
    } catch (e) {
      message(e instanceof Error ? e.message : '语音操作失败')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="model-desk">
      <section>
        <h2>访谈录音与播报</h2>
        <p>{note}</p>
        {engine === 'edge-tts' && <div className="model-warn">文本会发送到外部服务</div>}
        {transcript && (
          <label>
            本机转写结果
            <textarea rows={4} value={transcript} onChange={(e) => setTranscript(e.target.value)} />
          </label>
        )}
        <div className="model-actions">
          <label>
            上传合成或现场 WAV 录音
            <input
              type="file"
              accept="audio/wav,audio/webm,audio/ogg"
              disabled={busy}
              onChange={(e) => {
                const file = e.target.files?.[0]
                if (!file) return
                const reader = new FileReader()
                reader.onload = () => {
                  const raw = String(reader.result || '')
                  const audio = raw.includes(',') ? raw.split(',')[1] : raw
                  void send({ op: 'transcribe', audio, mime: file.type || 'audio/wav' }).then((result) => {
                    if (!result) return
                    setNote(result.notice)
                    setTranscript(result.text || '')
                    onText?.(result.text)
                    message('已在本机完成转写')
                  })
                }
                reader.readAsDataURL(file)
              }}
            />
          </label>
          <button
            className="primary"
            disabled={busy}
            onClick={() =>
              void send({ op: 'speak', text: '请复核合成口径说明。' }).then((result) => {
                if (!result) return
                setEngine(result.engine)
                setNote(result.notice + (result.fallback === 'true' || result.fallback ? '。已回退到离线引擎。' : ''))
                const blob = Uint8Array.from(atob(result.audio), (c) => c.charCodeAt(0))
                const url = URL.createObjectURL(new Blob([blob], { type: result.mime || 'audio/wav' }))
                const audio = new Audio(url)
                void audio.play()
              })
            }
          >
            播报合成提示
          </button>
        </div>
      </section>
    </div>
  )
}
