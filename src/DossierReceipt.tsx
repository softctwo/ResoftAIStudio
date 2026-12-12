import { useState } from 'react'
import { Overlay, Spinner } from './common'
import { today } from './domain'
import { request, reference, type Detail } from './dossier'

export function DossierReceipt({
  project,
  actor,
  d,
  close,
  saved,
}: {
  project: string
  actor: string
  d: Detail
  close: () => void
  saved: (id: string) => void
}) {
  const [form, set] = useState({
    decision: '已签收',
    reference: '',
    unit: '',
    received: today(),
    note: '',
    file_sha: '',
    category: '产品问题',
    owner: '',
    due: '',
  })
  const [yes, confirm] = useState(false)
  const [busy, wait] = useState(false)
  const [error, fail] = useState('')
  const action = form.decision !== '已签收'
  const update = (key: keyof typeof form, value: string) => {
    set((v) => ({ ...v, [key]: value }))
    confirm(false)
    fail('')
  }
  const bind = (key: keyof typeof form) => ({
    value: form[key],
    onChange: (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>) =>
      update(key, e.target.value),
  })
  async function fingerprint(f?: File) {
    update('file_sha', '')
    if (!f) return
    wait(true)
    try {
      if (f.size > 64 * 1024 * 1024) throw Error('超过 64 MiB，请手填 SHA-256 或登记档案编号')
      if (!globalThis.crypto?.subtle) throw Error('浏览器不支持本地校验，请手填 SHA-256 或登记档案编号')
      const hash = await crypto.subtle.digest('SHA-256', await f.arrayBuffer())
      update('file_sha', Array.from(new Uint8Array(hash), (v) => v.toString(16).padStart(2, '0')).join(''))
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  async function submit() {
    wait(true)
    fail('')
    try {
      await request(project, 'receipt', { actor, ...reference(d), ...form, confirmed: yes })
      saved(d.id)
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  return (
    <Overlay
      title={'登记客户回执 · 交接单 #' + d.number}
      onClose={() => !busy && close()}
      size="qa-suggest"
      footer={
        <>
          <button className="secondary" disabled={busy} onClick={close}>
            取消
          </button>
          <button
            className="primary"
            disabled={
              busy ||
              !yes ||
              !form.reference.trim() ||
              !form.unit.trim() ||
              !form.received ||
              !form.note.trim() ||
              (action && (!form.due || !form.owner.trim()))
            }
            onClick={submit}
          >
            {busy && <Spinner />}
            {action ? '登记并生成问题单' : '确认登记'}
          </button>
        </>
      }
    >
      <div className="qa qa-stack">
        <div className="qa-note">
          已导出的客户摘要 · {d.info.stage}　{d.info.title}
          <p>按原件登记。签字原件留在项目档案中，每份交接单仅可登记一次。</p>
        </div>
        <div className="ds-pair">
          <label>
            回执结论
            <select {...bind('decision')}>
              {['已签收', '附条件签收', '退回整改'].map((k) => (
                <option key={k}>{k}</option>
              ))}
            </select>
          </label>
          <label>
            回执日期
            <input type="date" max={today()} {...bind('received')} />
          </label>
          <label>
            接收部门
            <input {...bind('unit')} maxLength={60} />
          </label>
          <label>
            回执编号或档案索引
            <input {...bind('reference')} maxLength={90} />
          </label>
        </div>
        <label>
          回执意见
          <textarea
            {...bind('note')}
            rows={3}
            maxLength={800}
            placeholder="按原件记录意见，避免写入签名、电话和账号等信息"
          />
        </label>
        {action && (
          <div className="qa-warn qa-stack">
            <b>同步创建{form.decision === '退回整改' ? '高' : '中'}优先级问题，并更新台账基线。</b>
            <div className="ds-pair">
              <label>
                问题类别
                <select {...bind('category')}>
                  {['产品问题', '数据问题', '实施问题', '口径问题'].map((k) => (
                    <option key={k}>{k}</option>
                  ))}
                </select>
              </label>
              <label>
                整改责任人
                <input {...bind('owner')} maxLength={40} />
              </label>
              <label>
                计划完成日
                <input type="date" min={form.received} {...bind('due')} />
              </label>
            </div>
          </div>
        )}
        <details>
          <summary>原件 SHA-256（选填）</summary>
          <p>选择原件后在本机计算，不上传文件。</p>
          <input
            type="file"
            aria-label="计算原件指纹"
            disabled={busy}
            onChange={(e) => {
              void fingerprint(e.target.files?.[0])
              e.target.value = ''
            }}
          />
          <input aria-label="文件指纹" placeholder="64 位十六进制" {...bind('file_sha')} maxLength={64} />
        </details>
        <label className="qa-consent">
          <input type="checkbox" checked={yes} onChange={(e) => confirm(e.target.checked)} />
          已核对摘要编号、原始回执与归档位置，确认登记内容一致。
        </label>
        {error && (
          <div className="qa-warn" role="alert">
            {error}
          </div>
        )}
      </div>
    </Overlay>
  )
}
