import { ReuseTrial, type Exercise } from './ReuseTrial'
import { useState, useEffect, lazy, Suspense } from 'react'
import {
  BookMarked,
  Landmark,
  LibraryBig,
  BookOpenCheck,
  ChevronRight,
  FileCheck2,
  FolderSync,
  Link2,
  Plus,
  RefreshCcw,
  ShieldCheck,
} from 'lucide-react'
import { Overlay, Filter, Spinner } from './common'
import { DataGrid } from './DataGrid'
import { Propose, ReviewQueue, Versions, collab, memberName } from './Sharing'
import { useAccess } from './Access'
import { formatTime, api, type Ticket, type State } from './domain'

const Exchange = lazy(() => import('./LibraryExchange'))
export type PrivateStudy = {
  report: string
  revision: number
  cause: string
  edition: number
  method: string
}
export type Entry = {
  exercise?: Exercise
  investigations?: PrivateStudy[]
  investigation?: { id: string; version: number; cause: string }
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
  diagnosisId?: string
  diagnosisVersion?: number
  diagnosisCount?: number
  own: boolean
  version: number
  adopted: number
  uses: number
  updated: number
  snapshot?: Entry
  history: { title: string; status: string; release: string; time: number }[]
}
export type Publish = Partial<Entry>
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
  saved: (kind: string, notice: string) => void
  close: () => void
}) {
  const session = useAccess()
  const [queued, queue] = useState(session.team)
  const [draft, set] = useState<Publish>({
    kind: '解决方案',
    title: '',
    context: '',
    solution: '',
    area: '',
    acceptance: '',
    release: '',
    rules: 'id,field,check,arg,message\nR01,account_id,required,,账号必填',
    ...Object.fromEntries(
      (
        [
          'id',
          'version',
          'ticket',
          'task',
          'diagnosisId',
          'diagnosisVersion',
          'diagnosisCount',
          'kind',
          'title',
          'context',
          'area',
          'solution',
          'acceptance',
          'rules',
          'release',
        ] as const
      )
        .filter((k) => item[k] !== undefined)
        .map((k) => [k, item[k]]),
    ),
    status: item.status || (item.kind === '产品需求' ? '待评估' : '已发布'),
  })
  const [ok, confirm] = useState(false)
  const [busy, wait] = useState(false)
  const [error, fail] = useState('')
  const [words, setWords] = useState('')
  const [hits, setHits] = useState<{ kind: string; snippet: string; hard: boolean }[]>([])
  const [reason, setReason] = useState('')
  const [exempt, setExempt] = useState(false)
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
          onChange={(e) => {
            set({ ...draft, [key]: e.target.value })
            confirm(false)
          }}
        />
      ) : (
        <input
          value={draft[key]}
          placeholder={placeholder}
          onChange={(e) => {
            set({ ...draft, [key]: e.target.value })
            confirm(false)
          }}
        />
      )}
    </label>
  )
  const scanBody = {
    ...draft,
    actor: session.name || memberName(),
    confirmed: ok,
    screenExempt: exempt,
    screenReason: reason,
  }
  const scan = async (save = false) => {
    const payload = save
      ? { saveWords: true, words: words.split(/[\n,，]/).map((item) => item.trim()).filter(Boolean) }
      : { ...scanBody, preview: true }
    return queued || session.team
      ? collab<{ hits?: { kind: string; snippet: string; hard: boolean }[]; words: string[] }>(
          state.project,
          'submit',
          payload,
        )
      : api<{ hits?: { kind: string; snippet: string; hard: boolean }[]; words: string[] }>('knowledge', {
          ...payload,
          project: state.project,
          op: 'publish',
        })
  }
  useEffect(() => {
    void scan()
      .then((result) => setWords((result.words || []).join('\n')))
      .catch(() => undefined)
  }, [])
  const submit = async () => {
    try {
      wait(true)
      fail('')
      const preview = await scan()
      setHits(preview.hits || [])
      if ((preview.hits || []).length && !(exempt && reason.trim().length >= 4 && preview.hits!.every((item) => !item.hard))) {
        fail('共享前请先处理命中片段。硬命中须脱敏；其余命中可填写误报理由后放行。')
        return
      }
      if (queued)
        await collab(state.project, 'submit', scanBody)
      else await apiCall(state.project, { ...scanBody, op: 'publish' })
      saved(draft.kind || '', queued ? '已提交本项目复核，尚未共享' : '已发布至内部知识库')
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  return (
    <Overlay
      title={draft.id ? '更新公司条目' : product ? '登记产品需求' : '发布至交付经验库'}
      onClose={close}
      size="wide"
      footer={
        <>
          <button className="secondary" onClick={close}>
            取消
          </button>
          <button className="primary" disabled={!session.can('share') || !ok || busy} onClick={submit}>
            {busy ? <Spinner /> : <BookOpenCheck size={16} />}
            {queued ? '提交复核' : '确认发布'}
          </button>
        </>
      }
    >
      <div className="hint">
        <ShieldCheck size={16} />
        在同一服务端的项目组之间共享下列内容。原任务和问题证据仅在来源项目内关联，请移除客户名称、真实字段样值和环境信息。
      </div>
      {draft.diagnosisId && (
        <div className="hint">
          <ShieldCheck size={16} />
          复盘 V{draft.diagnosisVersion} · 关联 {draft.diagnosisCount}{' '}
          条问题。本稿仅使用通用指引生成，请补充可复用的脱敏步骤与复测依据。
        </div>
      )}
      <Propose
        state={state}
        draft={draft}
        apply={(v) => {
          set({ ...draft, ...v })
          confirm(false)
        }}
        linked={() => saved('产品需求', '已关联现有需求，原始证据保留在本项目')}
      />
      <div className="rp-half">
        <label className="field">
          <b>条目类型</b>
          <select
            disabled={!!draft.id || !!draft.diagnosisId}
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
      {product && <small>新需求进入待评估阶段，负责组、优先级、目标版本和回访在产品需求池维护。</small>}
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
      {!session.team && (
        <label className="mp-option">
          <input type="checkbox" checked={queued} onChange={(e) => queue(e.target.checked)} />
          先提交项目复核，由另一位成员确认后再共享
        </label>
      )}
      <label className="field">
        <b>项目禁止词</b>
        <textarea
          rows={2}
          value={words}
          placeholder="每行一个客户简称或账号片段，仅本项目共享前使用"
          onChange={(e) => setWords(e.target.value)}
        />
      </label>
      <div className="rp-buttons">
        <button
          className="secondary"
          type="button"
          disabled={busy}
          onClick={() =>
            void scan(true)
              .then((result) => {
                setWords((result.words || []).join('\n'))
                fail('')
              })
              .catch((e: Error) => fail(e.message))
          }
        >
          保存禁止词
        </button>
        <button
          className="secondary"
          type="button"
          disabled={busy}
          onClick={() =>
            void scan()
              .then((result) => {
                setHits(result.hits || [])
                setWords((result.words || []).join('\n') || words)
                fail(result.hits?.length ? '共享前发现命中片段，请核对后再发布。' : '')
              })
              .catch((e: Error) => fail(e.message))
          }
        >
          扫描共享内容
        </button>
      </div>
      {!!hits.length && (
        <ul className="rg-findings">
          {hits.map((item) => (
            <li key={item.kind + item.snippet}>
              {item.hard ? '阻断' : '可说明后放行'} · {item.kind} · {item.snippet}
            </li>
          ))}
        </ul>
      )}
      {hits.some((item) => !item.hard) && !hits.some((item) => item.hard) && (
        <>
          <label className="mp-option">
            <input type="checkbox" checked={exempt} onChange={(e) => setExempt(e.target.checked)} />
            以上命中为误报，说明理由后放行
          </label>
          <label className="field">
            <b>误报理由</b>
            <input value={reason} maxLength={200} onChange={(e) => setReason(e.target.value)} />
          </label>
        </>
      )}
      <label className="mp-option">
        <input type="checkbox" checked={ok} onChange={(e) => confirm(e.target.checked)} />
        我已检查并脱敏以上内容，可供其他项目组使用。
      </label>
      {error && <div className="form-error">{error}</div>}
    </Overlay>
  )
}
export function Library({
  investigate,
  standards,
  regimes,
  initial,
  review,
  state,
  edit,
  open,
  source,
  apply,
  message,
}: {
  state: State
  investigate: (id: string) => void
  standards: () => void
  regimes: () => void
  initial?: string
  review?: string
  edit: (item: Publish) => void
  open: (id: string) => void
  source: (item: Ticket) => void
  apply: (rules: string) => void
  message: (s: string) => void
}) {
  const [q, search] = useState('')
  const session = useAccess()
  const [group, filter] = useState('')
  const [entries, set] = useState<Entry[]>()
  const [exchanging, exchange] = useState(false)
  const [changed, refresh] = useState(0)
  const [id, choose] = useState(initial || '')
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
          <h1>交付经验库</h1>
          <small>共享已脱敏的实施经验和规则。项目引用保留版本快照。</small>
        </div>
        <div className="rp-buttons">
          <ReuseTrial project={state.project} key={state.project} />
          <button className="secondary" onClick={standards}>
            <LibraryBig size={15} />
            标准接口库
          </button>
          <button className="secondary" onClick={regimes}>
            <Landmark size={15} />
            监管口径
          </button>
          <button className="secondary" disabled={!entries} onClick={() => exchange(true)}>
            <FolderSync size={15} />
            离线交换
          </button>
          <ReviewQueue
            key={changed}
            initial={changed ? undefined : review}
            state={state}
            edit={edit}
            reload={() => void load()}
          />
          <button
            className="primary"
            disabled={!session.can('share')}
            onClick={() => edit({ kind: '解决方案' })}
          >
            <Plus size={16} />
            发布知识
          </button>
        </div>
      </div>
      {exchanging && entries && (
        <Suspense fallback={<Spinner />}>
          <Exchange
            project={state.project}
            entries={entries}
            actor={session.name || memberName()}
            reload={() => {
              refresh((x) => x + 1)
              void load()
            }}
            close={() => exchange(false)}
          />
        </Suspense>
      )}
      <div className="rp-bar">
        <Filter value={q} change={search} placeholder="搜索标题、模块、方案或版本" />
        <select value={group} onChange={(e) => filter(e.target.value)}>
          <option value="">全部类型</option>
          {[...glossary, '本项目已引用'].map((v) => (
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
          <h3>{q || group ? '没有符合条件的条目' : '暂无已共享的知识'}</h3>
          <p>在问题台账沉淀解决方案，或在这里编写可复用的测试规则。</p>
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
                  {x.area}　·　{x.kind}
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
              {target.own &&
                session.can('share') &&
                (target.kind !== '产品需求' || target.status === '待评估') && (
                  <button className="secondary" onClick={() => edit(target)}>
                    编辑条目
                  </button>
                )}
            </div>
            <p className="sub">
              {view.area}　·　{view.kind}　·　{view.status}　{view.release}　·　{target.uses} 个项目引用
            </p>
            <div className="rp-buttons">
              <Versions state={state} item={target} />
              <button
                className="secondary"
                disabled={!session.can('share') || target.adopted === target.version}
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
              {target.investigations?.map((v) => (
                <button className="link" onClick={() => investigate(v.report)} key={v.report + v.cause}>
                  本项目调查 · {v.cause} R{v.revision} <ChevronRight size={14} />
                </button>
              ))}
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
            {view.exercise && (
              <ReuseTrial
                key={[state.project, target.id, target.version, target.adopted, local].join('.')}
                project={state.project}
                link={{
                  exercise: view.exercise,
                  id: target.id,
                  adopted: !!(local && target.snapshot),
                  version: local && target.snapshot ? target.adopted! : target.version,
                }}
              />
            )}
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
