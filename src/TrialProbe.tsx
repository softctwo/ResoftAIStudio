import { useState } from 'react'
import {
  FileDown,
  ArrowLeft,
  ScanSearch,
  CheckCircle2,
  TriangleAlert,
  ShieldCheck,
  ArrowRight,
  ChevronRight,
} from 'lucide-react'
import { useAccess } from './Access'
import { Overlay, Spinner } from './common'
import { payload, type Session, type Call } from './meeting'
import { workbook, type Trial } from './trial'
import TrialSupplement from './TrialSupplement'
import './trial-probe.css'

type Input = { project: string; session: Session; call: Call; trial: Trial; busy: boolean }
type Evidence = {
  id: string
  name: string
  problem: string
  expected: string
  actual: string
  more: number
  position: string
}
type Item = {
  number: number
  group: string
  subject: string
  title: string
  target: string
  change: string
  action: string
  refs: number[]
  state: string
  reason: string
  ids: string[]
  evidence: Evidence[]
}
type Result = {
  target: string
  date: string
  table: string
  total: number
  pages: number
  page: number
  items: Item[]
  quotes: Record<string, string>
  counts: { hit: number; gap: number; block: number }
  token: string
}
const missing = '未检出'
const stopped = '联调拦截'
const caught = '样例检出'
const states = [missing, stopped, caught]
function style(item: Item) {
  return item.state === missing ? 'tp-gap' : item.state === stopped ? 'tp-block' : 'tp-hit'
}

export default function TrialProbe({ project, session, call, trial, busy }: Input) {
  const { can } = useAccess()
  const [open, show] = useState(false)
  const [result, set] = useState<Result>()
  const [selected, pick] = useState(0)
  const [loading, wait] = useState('')
  const [error, fail] = useState('')
  const [status, narrow] = useState('')
  const h = trial.header
  const args = { ...payload(session), trialId: h.id }
  function close() {
    if (!loading) show(false)
  }
  async function work(message: string, fn: () => Promise<void>) {
    if (loading || busy) return
    fail('')
    wait(message)
    try {
      await fn()
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait('')
    }
  }
  function run(target = '', page = 1) {
    void work('正在复现基准并逐项检查', async () => {
      const x = await call<Result>('trialProbe', { ...args, target, page })
      const gap = x.items.find((i) => i.state === missing)
      pick(gap?.number || x.items[0]?.number || 0)
      narrow('')
      set(x)
    })
  }
  function exportList() {
    if (!result) return
    const { page, target, token } = result
    void work('正在重新核实清单', () =>
      workbook(
        project,
        'trialProbeFile',
        { ...args, page, target, token },
        '补测清单-' + result.table + '-第' + h.number + '轮-P' + page,
      ),
    )
  }
  const items =
    result?.items
      .filter((v) => !status || v.state === status)
      .slice()
      .sort((a, b) => states.indexOf(a.state) - states.indexOf(b.state)) || []
  const current = items.find((v) => v.number === selected) || items[0]
  const loadingNow = !!loading || busy
  const counts = result?.counts
  const filt = (value: string) => {
    narrow(value)
    pick(0)
  }
  return (
    <div className="tp-box">
      <div className="tp-callout">
        <ScanSearch size={17} />
        <span>验算已通过。模拟常见取数错误，找出还需补充的样例。</span>
        <button
          className="secondary"
          disabled={loadingNow}
          onClick={() => {
            show(true)
            if (!result) run()
          }}
        >
          检查样例检出能力
          <ChevronRight size={14} />
        </button>
      </div>
      {open && (
        <Overlay
          title={
            <>
              <ScanSearch size={17} />
              样例检出能力 · 第 {h.number} 轮
            </>
          }
          size="tv-window tp-window"
          onClose={close}
          footer={
            <>
              {error && (
                <div role="alert" className="ts-error">
                  {error}
                </div>
              )}
              {loading ? (
                <>
                  <Spinner />
                  {loading}
                </>
              ) : (
                <small>仅对临时副本逐项改动。原 Mapping、预期和验算结论保留。</small>
              )}
              <span className="ts-space" />
              <button className="secondary" disabled={loadingNow} onClick={close}>
                <ArrowLeft size={14} />
                返回验算底稿
              </button>
              {result && result.counts.gap > 0 && (
                <TrialSupplement
                  key={result.token}
                  {...{ project, call, args, trial }}
                  check={result}
                  disabled={loadingNow}
                />
              )}
              {can('internal') && (
                <button
                  className="primary"
                  disabled={loadingNow || !result?.items.length}
                  onClick={exportList}
                >
                  <FileDown size={15} />
                  导出本页补测清单
                </button>
              )}
            </>
          }
        >
          <div className="ts-content tp-content" aria-busy={loadingNow}>
            <div className="ts-title">
              <b>{trial.schema.title}</b>
              <small>
                {trial.data.date}　·　{h.stats.total} 笔{h.demo ? '合成演练' : '业务样例'}　·　摘要{' '}
                {h.digest.slice(0, 12)}
              </small>
              <span className="ts-space" />
              <select
                aria-label="按目标字段检查"
                value={result?.target || ''}
                disabled={loadingNow}
                onChange={(e) => run(e.target.value)}
              >
                <option value="">全部方向</option>
                {trial.schema.target.fields.map((f) => (
                  <option value={f[0]} key={f[0]}>
                    {f[0]} · {f[1]}
                  </option>
                ))}
              </select>
            </div>
            {!result && (
              <div className="tp-blank">
                {loading || (
                  <button className="secondary" onClick={() => run()}>
                    重新检查
                  </button>
                )}
              </div>
            )}
            {result && counts && (
              <>
                <div className="tp-states">
                  <button aria-pressed={!status} onClick={() => filt('')}>
                    本页全部 <b>{result.items.length}</b>
                  </button>
                  <button className="tp-gap" onClick={() => filt(missing)} aria-pressed={status === missing}>
                    <TriangleAlert size={15} />
                    未检出 <b>{counts.gap}</b>
                  </button>
                  <button
                    className="tp-block"
                    onClick={() => filt(stopped)}
                    aria-pressed={status === stopped}
                  >
                    <ShieldCheck size={15} />
                    联调拦截 <b>{counts.block}</b>
                  </button>
                  <button className="tp-hit" onClick={() => filt(caught)} aria-pressed={status === caught}>
                    <CheckCircle2 size={15} />
                    样例检出 <b>{counts.hit}</b>
                  </button>
                  <span className="ts-space" />
                  {result.pages > 1 ? (
                    <div className="ts-title">
                      <button
                        aria-label="检查上一页"
                        disabled={loadingNow || result.page === 1}
                        onClick={() => run(result.target, result.page - 1)}
                      >
                        <ArrowLeft size={15} />
                      </button>
                      <small>
                        第 {result.page} / {result.pages} 页 · 共 {result.total} 项
                      </small>
                      <button
                        aria-label="检查下一页"
                        disabled={loadingNow || result.page === result.pages}
                        onClick={() => run(result.target, result.page + 1)}
                      >
                        <ArrowRight size={15} />
                      </button>
                    </div>
                  ) : (
                    <small>基准复现通过</small>
                  )}
                </div>
                {!current ? (
                  <div className="tp-blank">
                    {result.items.length
                      ? '本页没有这类结果。'
                      : '所选字段没有适用的模拟错误。请结合业务口径另行核实。'}
                  </div>
                ) : (
                  <div className="ts-layout tp-layout">
                    <div className="ts-cases" key={result.token + status}>
                      {items.map((i) => (
                        <button key={i.number} onClick={() => pick(i.number)} aria-pressed={i === current}>
                          <span>
                            {i.subject}　·　{i.group}
                          </span>
                          <b>{i.title}</b>
                          <em className={style(i)}>{i.state}</em>
                        </button>
                      ))}
                    </div>
                    <Review item={current} result={result} />
                  </div>
                )}
                <small>
                  每次只模拟一处错误。联调拦截表示源数据预检已阻止执行，无法据此判断业务预期能否检出。这里只检查已列出的情形。
                </small>
              </>
            )}
          </div>
        </Overlay>
      )}
    </div>
  )
}

function Review({ item: v, result: r }: { item: Item; result: Result }) {
  return (
    <div className="ts-review tp-review" key={v.number}>
      <div className="ts-title">
        <b>
          {v.subject} · {v.title}
        </b>
        <span className="ts-space" />
        <em className={style(v)}>{v.state}</em>
      </div>
      <code>{v.change}</code>
      <p>{v.reason}</p>
      {v.evidence.map((x) => (
        <div className="tp-evidence" key={x.id}>
          <div className="ts-title">
            <b>
              {x.id}　{x.name}
            </b>
            {x.position && <small>预期格 {x.position}</small>}
            <span className="ts-space" />
            <small>
              {x.problem}
              {x.more > 0 ? ' · 另有 ' + x.more + ' 格' : ''}
            </small>
          </div>
          <div>
            <small>独立预期</small>
            <span>{x.expected}</span>
          </div>
          <div>
            <small>模拟结果</small>
            <span>{x.actual}</span>
          </div>
        </div>
      ))}
      {!!v.refs.length && (
        <div className="ts-quotes">
          {v.refs.map((n) => (
            <div key={n}>
              <b>P{n}</b>
              <span>{r.quotes['P' + n]}</span>
            </div>
          ))}
        </div>
      )}
      <div className="tp-next">
        <b>{v.state === missing ? '建议补测' : '核实要点'}</b>
        <p>{v.action}</p>
      </div>
    </div>
  )
}
