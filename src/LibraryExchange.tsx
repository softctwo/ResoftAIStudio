import { useState, useRef, useEffect } from 'react'
import {
  ArrowDownToLine,
  ArrowUpFromLine,
  History as HistoryIcon,
  FolderSync,
  FileCheck2,
  FileUp,
  Search,
} from 'lucide-react'
import { requireLogin, useAccess } from './Access'
import { Overlay, Spinner } from './common'
import { api, saveBlob, formatTime } from './domain'
import type { Entry } from './Knowledge'
import { History, Review, type Plan, type Receipt } from './LibraryPacket'
import './quality.css'
import './libraryExchange.css'

const directions = [
  { label: '接收知识包', icon: ArrowDownToLine, right: 'share' },
  { label: '导出知识包', icon: ArrowUpFromLine, right: 'publish' },
  { label: '交换记录', icon: HistoryIcon, right: 'read' },
]
const exchange = <T,>(project: string, op: string, data: object = {}) =>
  api<T>('library', { project, op, ...data })

export default function LibraryExchange({
  project,
  entries,
  actor,
  close,
  reload,
}: {
  project: string
  entries: Entry[]
  actor: string
  close: () => void
  reload: () => void
}) {
  const access = useAccess()
  const [mode, setMode] = useState(access.can('share') ? 0 : 2)
  const [checked, review] = useState<Plan>()
  const [refs, pick] = useState<string[]>([])
  const [chosen, setChosen] = useState<string[]>([])
  const [history, list] = useState<Receipt[]>()
  const [encoded, bind] = useState('')
  const [q, search] = useState('')
  const [error, fail] = useState('')
  const [busy, wait] = useState(false)
  const [notice, say] = useState('')
  const [yes, agree] = useState(false)
  const file = useRef<HTMLInputElement>(null)
  const pane = useRef<HTMLDivElement>(null)
  const incoming = mode === 0
  const allowed = entries.filter((x) => x.own || x.adopted === x.version)
  const visible = allowed.filter((x) =>
    [x.title, x.kind, x.area].join('|').toLowerCase().includes(q.trim().toLowerCase()),
  )
  const selected = allowed.filter((v) => refs.includes(v.id)).map(({ id, version }) => ({ id, version }))
  const choose = (v: string[]) => {
    setChosen(v)
    agree(false)
  }
  const reset = (n: number) => {
    setMode(n)
    fail('')
    say('')
    review(undefined)
    agree(false)
    setChosen([])
    bind('')
    list(undefined)
  }
  useEffect(() => {
    pane.current?.closest('.dialog-body')?.scrollTo({ top: 0 })
  }, [mode, checked, error])
  useEffect(() => {
    if (mode !== 2) return
    let live = true
    exchange<Receipt[]>(project, 'history')
      .then((rows) => {
        if (live) list(rows)
      })
      .catch((e) => {
        if (live) fail(e.message)
      })
    return () => {
      live = false
    }
  }, [project, mode, notice])
  async function prepare(f?: File) {
    if (busy || (incoming && !f)) return
    wait(true)
    fail('')
    try {
      if (f) {
        if (!/\.json$/i.test(f.name) || f.size > 2 * 1024 * 1024)
          throw Error('请使用 2 MiB 以内的 RegPilot 知识包 JSON 文件')
        const data = await new Promise<string>((ok, no) => {
          const reader = new FileReader()
          reader.onload = () => ok(String(reader.result).split(',')[1])
          reader.onerror = () => no(Error('无法读取文件'))
          reader.readAsDataURL(f)
        })
        const result = await exchange<Plan>(project, 'inspect', { encoded: data })
        bind(data)
        review(result)
        choose([])
      } else {
        review(await exchange<Plan>(project, 'preview', { selected }))
        agree(false)
      }
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  async function transfer() {
    if (busy || !checked || !yes) return
    wait(true)
    fail('')
    try {
      const common = { token: checked.token, confirmed: yes, actor }
      let msg = ''
      if (incoming) {
        const result = await exchange<{ count: number; pending: boolean }>(project, 'receive', {
          ...common,
          encoded,
          origins: chosen,
        })
        msg = result.pending
          ? '已提交 ' + result.count + ' 条，请由另一位成员在共享复核中确认。'
          : '已接收 ' + result.count + ' 条，现可在公司知识库查看。'
        reload()
      } else {
        const r = await fetch('/api/library', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ ...common, op: 'export', project, selected }),
        })
        if (!r.ok) {
          if (r.status === 401) requireLogin()
          throw Error((await r.json()).error || '无法导出知识包')
        }
        saveBlob(await r.blob(), 'RegPilot-Library-' + checked.digest.slice(0, 12) + '.json')
        msg = '已生成 ' + selected.length + ' 条知识的交换文件。请仅通过获准的内部渠道交接。'
        pick([])
      }
      reset(2)
      say(msg)
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  return (
    <Overlay
      title={
        <>
          <FolderSync size={18} />
          离线知识交换
        </>
      }
      size="qa-wizard lx-dialog"
      onClose={() => {
        if (!busy) close()
      }}
      footer={
        <>
          <button
            className="secondary"
            disabled={busy}
            onClick={() => {
              if (checked) reset(mode)
              else close()
            }}
          >
            {checked ? '重新选择' : '完成'}
          </button>
          {checked ? (
            <button
              className="primary"
              disabled={busy || !yes || (incoming && !chosen.length)}
              onClick={transfer}
            >
              {busy ? <Spinner /> : <FileCheck2 size={15} />}
              {incoming ? (access.team ? '提交复核 ' : '确认接收 ') + chosen.length + ' 条' : '下载知识包'}
            </button>
          ) : mode === 1 ? (
            <button className="primary" disabled={busy || !selected.length} onClick={() => prepare()}>
              {busy && <Spinner />}预览选中 {selected.length} 条
            </button>
          ) : null}
        </>
      }
    >
      <div className="qa qa-stack" ref={pane}>
        <div className="qa-tabs">
          <div>
            {directions.map(
              ({ label, icon: Icon, right }, i) =>
                access.can(right) && (
                  <button
                    className={i === mode ? 'selected' : ''}
                    disabled={busy || i === mode}
                    key={label}
                    onClick={() => reset(i)}
                  >
                    <Icon size={15} />
                    {label}
                  </button>
                ),
            )}
          </div>
        </div>
        {error && (
          <div className="form-error" role="alert">
            {error}
          </div>
        )}
        {notice && (
          <div className="qa-note" role="status">
            {notice}
          </div>
        )}
        {mode === 2 ? (
          history ? (
            <History rows={history} />
          ) : (
            !error && <Spinner />
          )
        ) : checked ? (
          <>
            <Review plan={checked} incoming={incoming} chosen={chosen} choose={choose} />
            <div className="qa-warn">
              {incoming
                ? access.team
                  ? '确认后进入本项目的共享复核队列。另一位成员复核发布后，公司其他项目才能查看。'
                  : '确认后将发布到本机所有项目可见的公司知识库。请逐条核实正文和规则。'
                : '正文及规则可能包含客户信息。系统不附带客户字典、原始材料、工单、人员、研发排期及内部复核意见。文件为明文，请使用受控渠道。'}
            </div>
            <label className="qa-consent">
              <input
                type="checkbox"
                checked={yes}
                disabled={busy || (incoming && !chosen.length)}
                onChange={(e) => agree(e.target.checked)}
              />
              已核实来源、交换授权、适用范围及所选正文的脱敏结果
            </label>
          </>
        ) : incoming ? (
          <>
            <div
              className="lx-drop"
              onDragOver={(e) => e.preventDefault()}
              onDrop={(e) => {
                e.preventDefault()
                void prepare(e.dataTransfer.files[0])
              }}
            >
              <FileUp size={35} />
              <h2>选择另一套工作台导出的知识包</h2>
              <p>先检查摘要、脱敏内容与本地版本，预检不会写入知识库。</p>
              <input
                type="file"
                accept=".json"
                aria-label="选择知识包文件"
                ref={file}
                hidden
                onChange={(e) => {
                  void prepare(e.target.files?.[0])
                  e.target.value = ''
                }}
              />
              <button className="primary" disabled={busy} onClick={() => file.current?.click()}>
                {busy ? <Spinner /> : null}选择 JSON 文件
              </button>
              <small>可拖入文件 · 单包最多 32 条，2 MiB</small>
            </div>
            <div className="qa-note">
              支持解决方案、测试规则和产品需求。冲突项保留本地内容，已引用的知识保留原版快照。入库后的产品需求从待评估开始。
            </div>
          </>
        ) : (
          <>
            <div className="qa-bar">
              <div className="qa-search">
                <Search size={14} />
                <input value={q} onChange={(e) => search(e.target.value)} placeholder="标题、类型或模块" />
              </div>
              <div className="qa-line">
                <small>已选 {refs.length} / 32</small>
                <button className="link" disabled={!refs.length} onClick={() => pick([])}>
                  清空选择
                </button>
              </div>
            </div>
            <p>只展示本项目发布或已引用最新版本的条目。切换项目或更新引用后，可重新选择。</p>
            {!visible.length ? (
              <div className="qa-nothing">没有可选条目。可先在公司知识库引用已复核的最新版本。</div>
            ) : (
              <div className="qa-scroll">
                <table>
                  <thead>
                    <tr>
                      {['选择', '类型', '标题', '模块', '版本', '范围', '更新时间'].map((v) => (
                        <th key={v}>{v}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {visible.map((v) => (
                      <tr key={v.id}>
                        <td>
                          <input
                            type="checkbox"
                            checked={refs.includes(v.id)}
                            aria-label={'导出 ' + v.title}
                            disabled={busy || (!refs.includes(v.id) && refs.length >= 32)}
                            onChange={(e) =>
                              pick(e.target.checked ? [...refs, v.id] : refs.filter((id) => id !== v.id))
                            }
                          />
                        </td>
                        <td>{v.kind}</td>
                        <td>
                          <b>{v.title}</b>
                        </td>
                        <td>{v.area}</td>
                        <td>V{v.version}</td>
                        <td>{v.own ? '本项目发布' : '本项目已引用'}</td>
                        <td>{formatTime(v.updated)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </>
        )}
      </div>
    </Overlay>
  )
}
