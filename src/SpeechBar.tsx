import { useEffect, useState } from 'react'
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
  const [speechHint, setSpeechHint] = useState('')
  const [allowEdge, setAllowEdge] = useState(false)
  const [projectEdge, setProjectEdge] = useState(false)
  const [edgeReason, setEdgeReason] = useState('')
  const [edgeAck, setEdgeAck] = useState(false)

  const loadSpeech = () =>
    api<{
      disable_external: boolean
      allow_edge_tts: boolean
      speech: {
        asr: { available: boolean; reason: string }
        tts_engine: string
        tts_engine_label: string
        project_edge_tts?: boolean
      }
    }>('models', { op: 'status', project })
      .then((hub) => {
        const missing = []
        if (!hub.speech.asr.available) missing.push(hub.speech.asr.reason || '语音识别不可用')
        if (hub.speech.tts_engine === 'none') missing.push(hub.speech.tts_engine_label || '语音合成不可用')
        setSpeechHint(
          missing.length
            ? missing.join('。') + '。访谈仍可手工录入文字。恢复：执行 python3 scripts/fetch-models.py --all。'
            : '',
        )
        setAllowEdge(Boolean(hub.allow_edge_tts && !hub.disable_external))
        setProjectEdge(Boolean(hub.speech.project_edge_tts))
      })
      .catch(() => setSpeechHint(''))

  useEffect(() => {
    void loadSpeech()
  }, [project])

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
        {speechHint && <div className="model-warn">{speechHint}</div>}
        {engine === 'edge-tts' && <div className="model-warn">文本会发送到外部服务</div>}
        {allowEdge && !projectEdge && (
          <div className="model-warn">
            <p>本项目尚未确认外部播报。确认前文本不会发送到外部服务。</p>
            <label>
              确认理由
              <input
                value={edgeReason}
                maxLength={200}
                onChange={(e) => setEdgeReason(e.target.value)}
                placeholder="不少于 4 个字"
              />
            </label>
            <label className="model-check">
              <input type="checkbox" checked={edgeAck} onChange={(e) => setEdgeAck(e.target.checked)} />
              确认本项目播报文本会发送到外部服务，并写入审计。
            </label>
            <button
              className="primary"
              disabled={busy || !edgeAck || edgeReason.trim().length < 4}
              onClick={() =>
                void api('models', {
                  op: 'confirmProjectEdgeTts',
                  project,
                  confirmed: true,
                  reason: edgeReason.trim(),
                })
                  .then(() => {
                    setEdgeAck(false)
                    setEdgeReason('')
                    message('已确认本项目外部播报')
                    return loadSpeech()
                  })
                  .catch((e) => message(e instanceof Error ? e.message : '确认外部播报失败'))
              }
            >
              确认本项目外部播报
            </button>
          </div>
        )}
        {allowEdge && projectEdge && (
          <div className="model-warn">
            本项目已确认外部播报。文本会发送到外部服务。
            <button
              disabled={busy}
              onClick={() =>
                void api('models', { op: 'revokeProjectEdgeTts', project })
                  .then(() => {
                    message('已关闭本项目外部播报')
                    return loadSpeech()
                  })
                  .catch((e) => message(e instanceof Error ? e.message : '关闭外部播报失败'))
              }
            >
              关闭本项目外部播报
            </button>
          </div>
        )}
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
