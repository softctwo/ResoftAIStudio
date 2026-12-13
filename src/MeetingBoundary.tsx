import { useEffect, useState } from 'react'
import { ArrowRight, CheckCircle2, ChevronRight, FileDown, ScanSearch, TriangleAlert } from 'lucide-react'
import { useAccess } from './Access'
import { Overlay, Spinner } from './common'
import { payload, type Call, type Plan, type Session } from './meeting'
import { display, workbook } from './trial'
import { channels, summary, type Example, type Inspection, type Evidence } from './boundary'
import './boundary.css'

type Edit = {
  project: string
  session: Session
  update: (patch: Partial<Plan>) => void
}

export function BoundaryCheck({ call, ...editing }: Edit & { call: Call }) {
  const { session } = editing
  const [loaded, load] = useState<{ for: Session; result?: Inspection; error?: string }>()
  const { can } = useAccess()
  const [counter, retry] = useState(0)
  const allowed = can('analysis')
  useEffect(() => {
    if (!allowed) return
    let gone = false
    const timer = window.setTimeout(() => {
      void call<Inspection>('rangeReview', payload(session))
        .then((result) => {
          if (!gone) load({ for: session, result })
        })
        .catch((e) => {
          if (!gone) load({ for: session, error: e.message })
        })
    }, 320)
    return () => {
      window.clearTimeout(timer)
      gone = true
    }
  }, [allowed, session, call, counter])
  if (!allowed) return null
  if (!loaded || loaded.for !== session) return <small role="status">正在核对取数范围…</small>
  if (!loaded.result)
    return (
      <div className="mt-caution" role="alert">
        {loaded.error}{' '}
        <button className="link" onClick={() => retry(counter + 1)}>
          重试核对
        </button>
      </div>
    )
  return <BoundarySummary result={loaded.result} editing={editing} />
}

type Options = { result: Inspection; editing?: Edit; revisit?: () => void }
export function BoundarySummary(props: Options) {
  const { result: r, editing } = props
  const [open, toggle] = useState(false)
  const clear = r.resolved && r.explicit > 0 && !r.cases && !r.alerts.length
  const detail =
    r.blocks[0] ||
    (r.evidence.reference ? [r.evidence.channel, r.evidence.reference].join(' · ') : r.alerts[0]) ||
    (r.cases
      ? r.hints[0]
      : r.explicit
        ? r.records
            .filter((i) => i.line)
            .map((i) => 'P' + i.line)
            .join('、') + ' · 已按联调条件核对'
        : '未提取到明确的纪要过滤条件')
  return (
    <section className={(editing ? '' : 'mt-card ') + 'br-summary'} aria-label="筛选条件对照">
      <div className={'br-tone ' + (clear ? 'passed' : r.resolved ? 'neutral' : 'attention')}>
        {clear ? (
          <CheckCircle2 size={16} />
        ) : r.resolved ? (
          <ScanSearch size={16} />
        ) : (
          <TriangleAlert size={16} />
        )}
        <strong>{summary(r)}</strong>
        {r.cases > 0 && <span>{r.cases} 个反例</span>}
      </div>
      <small>{detail}</small>
      <button className="secondary" onClick={() => toggle(true)}>
        {r.cases ? '查看范围反例' : '查看范围对照'} <ChevronRight size={15} />
      </button>
      {open && <BoundaryWindow {...props} close={() => toggle(false)} />}
    </section>
  )
}

function Witness({ example: e }: { example: Example }) {
  return (
    <div className="br-example">
      <div className="br-flow">
        <b>{e.kind}</b>
        <span>参照{e.was ? '纳入' : '排除'}</span>
        <ArrowRight size={14} />
        <span>待审{e.now ? '纳入' : '排除'}</span>
        <span>测试报告日　{e.day}</span>
      </div>
      <div className="br-cell-line">
        {e.values.map((v) => (
          <div key={v.field} className={v.decisive ? 'cut' : ''}>
            <span>{v.field}</span>
            <code>{display(v.value)}</code>
            {v.other && <small>清单外非空示例</small>}
          </div>
        ))}
      </div>
    </div>
  )
}

function BoundaryWindow({ result: r, editing, revisit, close }: Options & { close: () => void }) {
  const { can } = useAccess()
  const [busy, pending] = useState(false)
  const [error, fail] = useState('')
  const [draft, put] = useState<Evidence>({
    channel: channels[0],
    reference: '',
    reason: '',
    stamp: r.stamp,
    ...r.evidence,
    confirmed: false,
  })
  const save = editing && r.required && !r.blocks.length
  const ok = draft.confirmed && draft.reference.trim().length >= 2 && draft.reason.trim().length >= 8
  function accept() {
    if (!editing || !ok) return
    editing.update({
      boundary: { ...draft, stamp: r.stamp, reference: draft.reference.trim(), reason: draft.reason.trim() },
    })
    close()
  }
  async function exportFile() {
    if (!editing) return
    pending(true)
    fail('')
    try {
      await workbook(
        editing.project,
        'rangeExcel',
        payload(editing.session),
        '范围核查-' + (r.table || '主表'),
      )
    } catch (e) {
      fail((e as Error).message)
    } finally {
      pending(false)
    }
  }
  const leave = () => {
    if (!busy) close()
  }
  return (
    <Overlay
      size="br-window"
      title={
        <>
          <ScanSearch size={19} />
          取数范围核对
        </>
      }
      onClose={leave}
      footer={
        <>
          {error && <span role="alert">{error}</span>}
          {editing && can('internal') && (
            <button className="secondary" onClick={exportFile} disabled={busy}>
              {busy ? <Spinner /> : <FileDown size={15} />}导出范围底稿
            </button>
          )}
          <div className="br-gap" />
          <button className="secondary" onClick={leave} disabled={busy}>
            返回访谈
          </button>
          {revisit && (
            <button
              className="primary"
              onClick={() => {
                close()
                revisit()
              }}
            >
              返回业务口径
            </button>
          )}
          {save && (
            <button className="primary" disabled={!ok || busy} onClick={accept}>
              确认变更依据
            </button>
          )}
        </>
      }
    >
      <div className="br-body">
        <div className="br-design">
          <div>
            <strong>待审设计</strong>
            <span>{r.table || '当前主表'}</span>
            <span>参照日　{r.day}</span>
          </div>
          <code>{r.raw || (r.full ? '全量取数' : '尚未确认')}</code>
        </div>
        {r.blocks.length > 0 && (
          <div role="alert" className="br-warn">
            {r.blocks.join('　')}
          </div>
        )}
        {r.records.map((i) => (
          <section key={i.line} className="br-record">
            <div className="br-heading">
              <strong>{i.label}</strong>
              <b className={i.state === '条件等价' && i.baselinePossible ? 'good' : ''}>{i.state}</b>
              {editing &&
                i.expression != null &&
                i.baselinePossible !== false &&
                i.state !== '条件等价' &&
                i.expression.length <= 1200 && (
                  <button
                    className="link"
                    disabled={busy}
                    onClick={() => {
                      editing.update({ allRows: i.expression === '', predicate: i.expression })
                      close()
                    }}
                  >
                    {i.line ? '采用 P' + i.line + ' 条件' : '恢复原版条件'}
                  </button>
                )}
            </div>
            <code>{i.text || '未填写条件'}</code>
            {i.note && <small>{i.note}</small>}
            {i.examples.map((e) => (
              <Witness key={e.kind} example={e} />
            ))}
          </section>
        ))}
        <div className="br-footnote">
          {r.cases > 0 && (
            <p>
              <strong>橙色标出使结论改变的字段。</strong>
              反例为合成的主表输入，反映条件差异。需再核实字段类型、码表及业务上能否出现这样的记录。
            </p>
          )}
          <p>
            按源表联调的文本比较规则核对，空字段视为
            NULL。条件等价仅涵盖已识别的表达式，其他业务限制仍需核实。
          </p>
          {r.hints.map((x) => (
            <p key={x}>{x}</p>
          ))}
        </div>
        {r.alerts.length > 0 && (
          <div className="br-warn">
            {r.alerts.map((x) => (
              <div key={x}>{x}</div>
            ))}
          </div>
        )}
        {r.evidence.reference && (
          <div className="br-note">
            <strong>
              已登记　{r.evidence.channel} · {r.evidence.reference}
            </strong>
            <p>{r.evidence.reason}</p>
            {editing && (
              <button
                className="link"
                disabled={busy}
                onClick={() => {
                  editing.update({ boundary: undefined })
                  close()
                }}
              >
                撤回依据
              </button>
            )}
          </div>
        )}
        {editing && (
          <small>采用参照条件会重置逐字段确认。范围变更经核实后，请登记依据并在访谈中保存或提审。</small>
        )}
        {save && (
          <div className="br-evidence">
            <label>
              依据类型
              <select
                value={draft.channel}
                onChange={(e) =>
                  put({ ...draft, channel: e.target.value as Evidence['channel'], confirmed: false })
                }
              >
                {channels.map((c) => (
                  <option key={c}>{c}</option>
                ))}
              </select>
            </label>
            <label>
              依据编号或段落
              <input
                value={draft.reference}
                maxLength={120}
                placeholder="如 CR-2026-012 / P4"
                onChange={(e) =>
                  put({ ...draft, reference: e.target.value.replace(/\t/g, ' '), confirmed: false })
                }
              />
            </label>
            <label>
              处理说明
              <textarea
                rows={2}
                value={draft.reason}
                maxLength={500}
                placeholder="请说明最终范围、业务理由、适用期间和历史数据处理方式，至少 8 字"
                onChange={(e) =>
                  put({ ...draft, reason: e.target.value.replace(/[\t\r\n]+/g, ' '), confirmed: false })
                }
              />
            </label>
            <label className="mt-check">
              <input
                type="checkbox"
                checked={draft.confirmed}
                onChange={(e) => put({ ...draft, confirmed: e.target.checked })}
              />
              已逐项核实差异并确认最终范围，保留原始纪要供复核
            </label>
          </div>
        )}
      </div>
    </Overlay>
  )
}
