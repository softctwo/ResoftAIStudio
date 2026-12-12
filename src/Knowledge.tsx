import { useState, useEffect } from 'react'
import {
  BookMarked,
  BookOpenCheck,
  ChevronRight,
  FileCheck2,
  Link2,
  Plus,
  RefreshCcw,
  ShieldCheck,
} from 'lucide-react'
import { Overlay, Filter, Spinner } from './common'
import { DataGrid } from './DataGrid'
import { formatTime, api, type Ticket, type State } from './domain'

type Entry = {
  id: string
  kind: string
  title: string
  area: string
  status: string
  release: string
  context: string
  solution: string
  acceptance: string
  rules: string
  ticket?: string
  task?: string
  own: boolean
  version: number
  adopted: number
  uses: number
  updated: number
  snapshot?: Entry
  history: { title: string; status: string; release: string; time: number }[]
}
export type Publish = Partial<Entry>
const stages = ['待评估', '已排期', '研发中', '待验收', '已验收']
const glossary = ['解决方案', '测试规则', '产品需求']
const apiCall = (project: string, values: object) => api<Entry[]>('knowledge', { ...values, project })
export function PublishForm({
  state,
  item,
  saved,
  close,
}: {
  state: State
  item: Publish
  saved: () => void
  close: () => void
}) {
  const [draft, set] = useState<Publish>({
    kind: '解决方案',
    title: '',
    context: '',
    solution: '',
    area: '',
    acceptance: '',
    release: '',
    rules: 'id,field,check,arg,message\nR01,account_id,required,,账号必填',
    ...item,
    status: item.status || (item.kind === '产品需求' ? '待评估' : '已发布'),
  })
  const [ok, confirm] = useState(false)
  const [busy, wait] = useState(false)
  const [error, fail] = useState('')
  const product = draft.kind === '产品需求'
  const input = (
    key: 'title' | 'area' | 'context' | 'solution' | 'acceptance' | 'release',
    label: string,
    placeholder: string,
    rows = 0,
  ) => (
    <label className="field">
      <b>{label}</b>
      {rows ? (
        <textarea
          rows={rows}
          value={draft[key]}
          placeholder={placeholder}
          onChange={(e) => set({ ...draft, [key]: e.target.value })}
        />
      ) : (
        <input
          value={draft[key]}
          placeholder={placeholder}
          onChange={(e) => set({ ...draft, [key]: e.target.value })}
        />
      )}
    </label>
  )
  const submit = async () => {
    try {
      wait(true)
      fail('')
      await apiCall(state.project, { ...draft, op: 'publish', confirmed: ok })
      saved()
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  return (
    <Overlay
      title={draft.id ? '更新公司条目' : '发布至公司知识库'}
      onClose={close}
      size="wide"
      footer={
        <>
          <button className="secondary" onClick={close}>
            取消
          </button>
          <button className="primary" disabled={!ok || busy} onClick={submit}>
            {busy ? <Spinner /> : <BookOpenCheck size={16} />}确认发布
          </button>
        </>
      }
    >
      <div className="hint">
        <ShieldCheck size={16} />
        在同一服务端的项目组之间共享下列内容。原任务和问题证据仅在来源项目内关联，请移除客户名称、真实字段样值和环境信息。
      </div>
      <div className="rp-half">
        <label className="field">
          <b>条目类型</b>
          <select
            disabled={!!draft.id}
            value={draft.kind}
            onChange={(e) =>
              set({
                ...draft,
                kind: e.target.value,
                status: e.target.value === '产品需求' ? '待评估' : '已发布',
              })
            }
          >
            {glossary.map((v) => (
              <option key={v}>{v}</option>
            ))}
          </select>
        </label>
        {input('area', '适用模块', '如 G01、客户信息、跨制度校验')}
      </div>
      {input('title', '标题', product ? '提炼可供研发评估的共性需求' : '用一句话概括适用的问题')}
      {product && (
        <div className="rp-half">
          <label className="field">
            <b>研发状态</b>
            <select value={draft.status} onChange={(e) => set({ ...draft, status: e.target.value })}>
              {stages.map((v) => (
                <option key={v}>{v}</option>
              ))}
            </select>
          </label>
          {input('release', '目标版本', '如 2.1.0')}
        </div>
      )}
      {input('context', product ? '业务背景与影响' : '适用场景', '描述脱敏后的业务条件、问题现象和影响面', 2)}
      {input('solution', product ? '需求描述' : '处理方法', '明确规则、边界与处理步骤', 3)}
      {draft.kind === '测试规则' && (
        <DataGrid
          label="可复用测试规则"
          value={draft.rules || ''}
          onChange={(rules) => set({ ...draft, rules })}
        />
      )}
      {input('acceptance', '验收标准', '可重复的验证方法和期望结果', 2)}
      <label className="mp-option">
        <input type="checkbox" checked={ok} onChange={(e) => confirm(e.target.checked)} />
        我已检查并脱敏以上内容，可供其他项目组使用。
      </label>
      {error && <div className="form-error">{error}</div>}
    </Overlay>
  )
}
export function Library({
  state,
  edit,
  open,
  source,
  apply,
  product,
  message,
}: {
  state: State
  edit: (item: Publish) => void
  open: (id: string) => void
  source: (item: Ticket) => void
  apply: (rules: string) => void
  product: boolean
  message: (s: string) => void
}) {
  const [q, search] = useState('')
  const [group, filter] = useState('')
  const [entries, set] = useState<Entry[]>()
  const [id, choose] = useState('')
  const [local, copy] = useState(false)
  const [error, fail] = useState('')
  const load = async (body = {}) => {
    try {
      set(await apiCall(state.project, body))
      fail('')
    } catch (e) {
      fail((e as Error).message)
    }
  }
  useEffect(() => {
    void load()
  }, [state.project])
  const list = (entries || []).filter(
    (r) =>
      (product ? r.kind === '产品需求' : true) &&
      (!group || (group === '本项目已引用' ? r.adopted : group === r.kind || group === r.status)) &&
      [r.title, r.area, r.context, r.acceptance, r.solution, r.release]
        .join(' ')
        .toLowerCase()
        .includes(q.trim().toLowerCase()),
  )
  const target = list.find((r) => r.id === id) || list[0]
  const view = local && target?.snapshot ? target.snapshot : target
  async function origin() {
    try {
      const r = await api<Ticket>('case-detail', { project: state.project, id: target.ticket })
      source(r)
    } catch (e) {
      fail((e as Error).message)
    }
  }
  return (
    <div className="rp-library">
      <div className="rp-title">
        <div>
          <h1>{product ? '产品需求池' : '公司知识库'}</h1>
          <small>
            {product
              ? '按模块跟踪需求、目标版本和验收依据。'
              : '共享已脱敏的实施经验和规则。项目引用保留版本快照。'}
          </small>
        </div>
        <button className="primary" onClick={() => edit({ kind: product ? '产品需求' : '解决方案' })}>
          <Plus size={16} />
          {product ? '登记需求' : '发布知识'}
        </button>
      </div>
      <div className="rp-bar">
        <Filter value={q} change={search} placeholder="搜索标题、模块、方案或版本" />
        <select value={group} onChange={(e) => filter(e.target.value)}>
          <option value="">全部{product ? '进度' : '类型'}</option>
          {(product ? stages : [...glossary, '本项目已引用']).map((v) => (
            <option key={v}>{v}</option>
          ))}
        </select>
        <button className="icon-btn" title="刷新" onClick={() => void load()}>
          <RefreshCcw size={16} />
        </button>
        <small>共 {list.length} 项</small>
      </div>
      {error && <div className="form-error">{error}</div>}
      {!entries && !error ? (
        <Spinner />
      ) : !target ? (
        <div className="rp-none card">
          <BookMarked size={36} />
          <h3>{q || group ? '没有符合条件的条目' : product ? '暂无已登记的研发需求' : '暂无已共享的知识'}</h3>
          <p>
            {product
              ? '从问题台账选择「转为产品需求」，可关联问题证据。'
              : '在问题台账沉淀解决方案，或在这里编写可复用的测试规则。'}
          </p>
        </div>
      ) : (
        <div className="rp-library-split card">
          <div>
            {list.map((x) => (
              <button
                key={x.id}
                className={x.id === target.id ? 'on' : ''}
                onClick={() => {
                  choose(x.id)
                  copy(false)
                }}
              >
                <small>
                  {x.area}　·　{product ? x.status : x.kind}
                </small>
                <strong>{x.title}</strong>
                <small>
                  V{x.version}　{formatTime(x.updated)}
                  {x.adopted ? '　已引用' : ''}
                </small>
              </button>
            ))}
          </div>
          <article>
            <div className="rp-title">
              <h2>{view.title}</h2>
              {target.own && (
                <button className="secondary" onClick={() => edit(target)}>
                  编辑条目
                </button>
              )}
            </div>
            <p className="sub">
              {view.area}　·　{view.kind}　·　{view.status}　{view.release}　·　{target.uses} 个项目引用
            </p>
            <div className="rp-buttons">
              <button
                className="secondary"
                disabled={target.adopted === target.version}
                onClick={async () => {
                  try {
                    set(await apiCall(state.project, { op: 'adopt', id: target.id, version: target.version }))
                    message('已将此版本引用到当前项目')
                  } catch (e) {
                    fail((e as Error).message)
                  }
                }}
              >
                <Link2 size={16} />
                {target.adopted === target.version
                  ? '已引用此版本'
                  : target.adopted
                    ? '更新项目引用'
                    : '引用到本项目'}
              </button>
              {target.adopted && target.adopted !== target.version ? (
                <button className="link" onClick={() => copy(!local)}>
                  {local ? '查看最新版' : '查看引用版 V' + target.adopted}
                </button>
              ) : null}
              {target.task && (
                <button className="link" onClick={() => open(target.task!)}>
                  来源任务
                  <ChevronRight size={14} />
                </button>
              )}
              {target.ticket && (
                <button className="link" onClick={() => void origin()}>
                  来源问题
                  <ChevronRight size={14} />
                </button>
              )}
            </div>
            {[
              ['业务场景', view.context],
              [view.kind === '产品需求' ? '需求描述' : '实施方法', view.solution],
              ['验收标准', view.acceptance],
            ].map(([title, text]) => (
              <section key={title}>
                <h3>{title}</h3>
                <p>{text}</p>
              </section>
            ))}
            {view.rules && (
              <>
                <DataGrid label="规则" value={view.rules} />
                <button className="primary" onClick={() => apply(view.rules)}>
                  <FileCheck2 size={16} />
                  带入数据测试
                </button>
              </>
            )}
            {view.history?.length > 0 && (
              <section>
                <h3>变更记录</h3>
                {view.history.map((x, i) => (
                  <small key={i}>
                    {formatTime(x.time)}　V{i + 1}　{x.title} · {x.status}　{x.release}
                  </small>
                ))}
              </section>
            )}
          </article>
        </div>
      )}
    </div>
  )
}
