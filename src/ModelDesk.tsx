import { useEffect, useState } from 'react'
import { Cpu, ShieldOff } from 'lucide-react'
import { api } from './domain'
import { builtinLabels, capabilities, keychainLabels, type Hub, type Provider, type Template } from './model'
import './model.css'

type Props = { message: (text: string) => void }

const emptyDraft = {
  template: 'openai-compat',
  id: '',
  name: '',
  base_url: '',
  model: '',
  plan: '',
  headers: '',
  secret: '',
}

export default function ModelDesk({ message }: Props) {
  const [hub, setHub] = useState<Hub>()
  const [draft, setDraft] = useState(emptyDraft)
  const [busy, setBusy] = useState(false)
  const [preview, setPreview] = useState('')
  const [enableReason, setEnableReason] = useState('')
  const [enableAck, setEnableAck] = useState(false)
  const [edgeReason, setEdgeReason] = useState('')
  const [edgeAck, setEdgeAck] = useState(false)

  useEffect(() => {
    if (!hub) return
    const next = hub.templates.find((item) => item.id === draft.template)
    if (next && !draft.id) {
      setDraft((old) => ({
        ...old,
        id: next.id,
        name: next.name,
        base_url: old.base_url || next.base_url,
        model: old.model || next.default_model,
      }))
    }
  }, [hub])

  const load = () =>
    api<Hub>('models', { op: 'status' })
      .then(setHub)
      .catch((e) => message(e.message))

  useEffect(() => {
    void load()
  }, [])

  const run = async (body: Record<string, unknown>) => {
    setBusy(true)
    try {
      const next = await api<Hub>('models', body)
      if (next.providers) setHub(next)
      return next
    } catch (e) {
      message(e instanceof Error ? e.message : '模型操作失败')
    } finally {
      setBusy(false)
    }
  }

  if (!hub) return <p>正在读取模型配置…</p>
  const template = hub.templates.find((item) => item.id === draft.template)

  return (
    <div className="model-desk">
      <section>
        <h2>
          <Cpu size={16} /> 模型与语音
        </h2>
        <p>
          当前对话模型：{hub.status.available ? hub.status.model : '未就绪。' + hub.status.reason}。密钥保存在
          {keychainLabels[hub.keychain.backend] || hub.keychain.backend}
          ，配置文件不写明文。
        </p>
        {!hub.status.available && (
          <div className="model-warn">
            无对话模型时，规划、复核建议和问数退回内置规则，实施工具仍可运行。恢复：执行 python3
            scripts/fetch-models.py --all，或启动本机 Ollama / LM Studio / llama.cpp server，或在下方添加可用供应商。
          </div>
        )}
        {hub.disable_external && <div className="model-warn">管理员已禁用全部外部模型。外部请求会被跳过，并回退到本机模型。</div>}
        {hub.status.external && <div className="model-warn">当前默认对话模型会把文本发送到外部服务。</div>}
        <p>
          语音识别：{hub.speech.asr.available ? 'FunASR 本机可用' : hub.speech.asr.reason}。语音合成：
          {hub.speech.tts_engine_label}
          {hub.speech.edge_notice ? `。${hub.speech.edge_notice}` : '。默认离线合成，文本不离开本机。'}
        </p>
        <p>
          支持格式：{(hub.speech.formats || []).map((item) => item.label).join('、') || 'WAV'}
          。WAV 可直接转写；其余格式需要本机 ffmpeg。
        </p>
        {!hub.speech.ffmpeg && hub.speech.ffmpeg_guide && (
          <div className="model-warn">
            <pre>{hub.speech.ffmpeg_guide}</pre>
          </div>
        )}
        {(!hub.speech.asr.available || hub.speech.tts_engine === 'none') && (
          <div className="model-warn">
            语音识别或合成不可用时，访谈仍可手工录入文字。恢复：执行 python3 scripts/fetch-models.py --all，或用
            --import-pack 导入已校验的离线包。
          </div>
        )}
        <div className="model-actions">
          {hub.disable_external ? (
            <div className="model-actions">
              <label>
                启用理由
                <input
                  value={enableReason}
                  maxLength={200}
                  onChange={(e) => setEnableReason(e.target.value)}
                  placeholder="不少于 4 个字"
                />
              </label>
              <label className="model-check">
                <input type="checkbox" checked={enableAck} onChange={(e) => setEnableAck(e.target.checked)} />
                确认打开外部模型后，项目文本会发送到外部服务，并写入审计。
              </label>
              <button
                className="primary"
                disabled={busy || !enableAck || enableReason.trim().length < 4}
                onClick={() =>
                  void run({
                    op: 'disableExternal',
                    disable: false,
                    confirmed: true,
                    reason: enableReason.trim(),
                  })
                }
              >
                <ShieldOff size={15} />
                恢复外部模型
              </button>
            </div>
          ) : (
            <button
              className="primary"
              disabled={busy}
              onClick={() => void run({ op: 'disableExternal', disable: true })}
            >
              <ShieldOff size={15} />
              一键禁用所有外部模型
            </button>
          )}
          {hub.allow_edge_tts ? (
            <button
              disabled={busy}
              onClick={() => void run({ op: 'allowEdgeTts', allow: false })}
            >
              关闭 edge-tts
            </button>
          ) : (
            <div>
              <p>允许 edge-tts 前须确认：合成文本会发送到外部服务。各项目仍须单独确认后才会外发。</p>
              <label>
                启用理由
                <input
                  value={edgeReason}
                  maxLength={200}
                  onChange={(e) => setEdgeReason(e.target.value)}
                  placeholder="不少于 4 个字"
                />
              </label>
              <label className="model-check">
                <input type="checkbox" checked={edgeAck} onChange={(e) => setEdgeAck(e.target.checked)} />
                确认允许 edge-tts 后，项目文本会发送到外部服务，并写入审计。
              </label>
              <button
                className="primary"
                disabled={busy || hub.disable_external || !edgeAck || edgeReason.trim().length < 4}
                onClick={() =>
                  void run({
                    op: 'allowEdgeTts',
                    allow: true,
                    confirmed: true,
                    reason: edgeReason.trim(),
                  }).then((next) => {
                    if (!next) return
                    setEdgeAck(false)
                    setEdgeReason('')
                  })
                }
              >
                允许 edge-tts
              </button>
            </div>
          )}
        </div>
      </section>

      <section>
        <h2>内置模型</h2>
        <div className="model-grid">
          {(['llm', 'asr', 'tts'] as const).flatMap((kind) =>
            (hub.catalog[kind] || []).map((item) => (
              <div key={item.id}>
                <strong>{item.name}</strong> · {item.purpose} · 许可 {item.license}
              </div>
            )),
          )}
        </div>
        <p>权重不随源码分发。安装：`python3 scripts/fetch-models.py --all`，离线现场用 `--import-pack`。</p>
      </section>

      <section>
        <h2>添加供应商</h2>
        <div className="model-row">
          <label>
            模板
            <select
              value={draft.template}
              onChange={(e) => {
                const next = hub.templates.find((item) => item.id === e.target.value) as Template
                setDraft({
                  ...draft,
                  template: e.target.value,
                  id: next?.id || '',
                  name: next?.name || '',
                  base_url: next?.base_url || '',
                  model: next?.default_model || '',
                  plan: '',
                })
              }}
            >
              {hub.templates
                .filter((item) => item.id !== 'builtin-llama')
                .map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.name}
                  </option>
                ))}
            </select>
          </label>
          <label>
            标识
            <input value={draft.id} onChange={(e) => setDraft({ ...draft, id: e.target.value })} />
          </label>
          <label>
            Base URL
            <input value={draft.base_url} onChange={(e) => setDraft({ ...draft, base_url: e.target.value })} />
          </label>
          <label>
            模型名
            <input value={draft.model} onChange={(e) => setDraft({ ...draft, model: e.target.value })} />
          </label>
        </div>
        {template?.plans?.length ? (
          <label>
            套餐端点
            <select
              value={draft.plan}
              onChange={(e) => {
                const plan = template.plans.find((item) => item.id === e.target.value)
                setDraft({ ...draft, plan: e.target.value, base_url: plan?.base_url || template.base_url })
              }}
            >
              <option value="">按量或默认端点</option>
              {template.plans.map((plan) => (
                <option key={plan.id} value={plan.id}>
                  {plan.name}
                </option>
              ))}
            </select>
          </label>
        ) : null}
        {template?.plans.find((item) => item.id === draft.plan)?.note && (
          <div className="model-warn">{template.plans.find((item) => item.id === draft.plan)?.note}</div>
        )}
        {template && <p>{template.verified}。{template.docs}</p>}
        {template?.external && <div className="model-warn">该模型会把文本发送到外部服务。</div>}
        <label>
          自定义请求头（JSON，不要填写密钥）
          <textarea
            rows={2}
            value={draft.headers}
            onChange={(e) => setDraft({ ...draft, headers: e.target.value })}
          />
        </label>
        <label>
          API Key（写入系统密钥链）
          <input
            type="password"
            value={draft.secret}
            onChange={(e) => setDraft({ ...draft, secret: e.target.value })}
          />
        </label>
        <div className="model-actions">
          <button
            className="primary"
            disabled={busy}
            onClick={() => {
              let headers = {}
              if (draft.headers.trim()) {
                try {
                  headers = JSON.parse(draft.headers)
                } catch {
                  message('请求头必须是 JSON 对象')
                  return
                }
              }
              const provider = {
                id: draft.id || draft.template,
                template: draft.template,
                name: draft.name || template?.name,
                base_url: draft.base_url,
                model: draft.model,
                plan: draft.plan,
                headers,
                protocol: template?.protocol,
                local: template?.local,
                external: template?.external,
              }
              const previous = hub.providers.find((item) => item.id === provider.id)
              const providers = [
                ...hub.providers.filter((item) => item.id !== provider.id),
                { ...provider, has_secret: Boolean(previous?.has_secret) },
              ]
              void run({ op: 'save', providers }).then(async (saved) => {
                if (saved && draft.secret) {
                  await run({ op: 'secret', id: provider.id, secret: draft.secret })
                  setDraft({ ...draft, secret: '' })
                }
              })
            }}
          >
            保存供应商
          </button>
        </div>
      </section>

      <section>
        <h2>已保存的供应商</h2>
        {hub.providers.length === 0 && (
          <p>尚未添加外部或本机兼容供应商。保存后可在本列表测试连接。未配置时优先使用内置小模型或本机 Ollama。</p>
        )}
        {hub.providers.map((item: Provider) => (
          <div key={item.id} className="model-grid">
            <div>
              <strong>{item.name}</strong> · {item.model} · {item.base_url}
            </div>
            <div className={item.external ? 'model-warn' : 'model-ok'}>{item.notice}</div>
            <div className="model-actions">
              <button
                disabled={busy}
                onClick={() =>
                  void api<{ preview: string; notice: string }>('models', { op: 'test', id: item.id })
                    .then((result) => setPreview(item.name + '：' + result.preview + '。' + result.notice))
                    .catch((e) => {
                      const text = e instanceof Error ? e.message : '测试连接失败'
                      setPreview(item.name + '：' + text)
                      message(text)
                    })
                }
              >
                测试连接
              </button>
              <span>{item.has_secret ? '密钥已保存' : item.local ? '本机无需密钥' : '尚未保存密钥'}</span>
            </div>
          </div>
        ))}
        {preview && <p>{preview}</p>}
      </section>

      <section>
        <h2>按能力选择默认模型</h2>
        {capabilities.map(([key, label]) => {
          const route = hub.routes[key] || { primary: '', fallbacks: [] }
          const options = [
            ...new Set(
              key === 'asr'
                ? ['funasr-local']
                : key === 'tts'
                  ? ['sherpa-tts', ...(hub.allow_edge_tts && !hub.disable_external ? ['edge-tts'] : [])]
                  : ['builtin-llama', 'ollama', 'lmstudio', 'llamacpp', ...hub.providers.map((item) => item.id)],
            ),
          ]
          const nameOf = (id: string) =>
            builtinLabels[id] || hub.providers.find((item) => item.id === id)?.name || id
          return (
            <div className="model-row" key={key}>
              <strong>{label}</strong>
              <select
                value={route.primary}
                onChange={(e) =>
                  void run({
                    op: 'save',
                    routes: { ...hub.routes, [key]: { ...route, primary: e.target.value } },
                  })
                }
              >
                {options.map((id) => (
                  <option key={id} value={id}>
                    {nameOf(id)}
                  </option>
                ))}
              </select>
              <select
                value={route.fallbacks[0] || ''}
                onChange={(e) =>
                  void run({
                    op: 'save',
                    routes: {
                      ...hub.routes,
                      [key]: { ...route, fallbacks: e.target.value ? [e.target.value] : [] },
                    },
                  })
                }
              >
                <option value="">无备选</option>
                {options.map((id) => (
                  <option key={id} value={id}>
                    失败后切换到 {nameOf(id)}
                  </option>
                ))}
              </select>
            </div>
          )
        })}
        <p>主模型失败时按备选顺序切换，备选可以退回内置本地小模型。外部模型在管理员禁用后会被跳过。</p>
      </section>
    </div>
  )
}
