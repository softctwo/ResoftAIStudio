import { useState } from 'react'
import { ArrowRight, Download, ListChecks, RefreshCw } from 'lucide-react'
import { useAccess } from './Access'
import { count } from './batch'
import { Overlay, Spinner } from './common'
import { downloadQa, qa } from './quality'
import type { Review } from './QualityTwinResult'
import './quality-sample.css'

type Group = {
  rule: string
  kind: string
  aligned: boolean
  level: string
  total: number
  held: number
  available: number
  selected: number
}
type Item = { k: string; group: number; refs: number[]; cost: number }
type Plan = {
  stamp: string
  method: string
  limit: number
  groups: Group[]
  items: Item[]
  matched: number
  held: number
  skipped: Record<string, number>
  available: number
  eligible: number
  covered: number
  selected: number
  cost: number
  stopped: boolean
}
type Props = { project: string; value: Review; launch: (keys: string[]) => void }

export default function QualitySample({ busy, ...props }: Props & { busy: boolean }) {
  const [visible, show] = useState(false)
  return (
    <>
      <button className="secondary" disabled={busy} onClick={() => show(true)}>
        <ListChecks size={15} />
        按组抽查
      </button>
      {visible && <Sheet {...props} key={JSON.stringify(props.value.filters)} close={() => show(false)} />}
    </>
  )
}
function Sheet({ project, value: v, close, launch }: Props & { close: () => void }) {
  const { can } = useAccess()
  const [limit, type] = useState('30')
  const [data, set] = useState<Plan>()
  const [tab, view] = useState<'groups' | 'keys' | 'missed'>('groups')
  const [busy, wait] = useState(false)
  const [error, fail] = useState('')
  const [ack, confirm] = useState(false)
  const q = v.filters
  const opts = { peer: v.right.id, token: v.token, ...q, limit: Number(limit) }
  const ok = /^[1-9]\d{0,2}$/.test(limit) && Number(limit) <= 300
  const filter = [
    q.rule || '全部规则',
    v.labels[q.part] || '全部命中类型',
    q.result === 'same' ? '报文一致' : q.result === 'changed' ? '报文有差异或不可比' : '全部报文结论',
    q.q && '键包含 ' + q.q,
  ]
    .filter(Boolean)
    .join(' · ')
  async function run(exporting = false) {
    if (busy || !ok) return
    wait(true)
    fail('')
    try {
      if (exporting && data) {
        await downloadQa(project, 'twinSampleFile', v.left.id, false, { ...opts, stamp: data.stamp })
        confirm(false)
      } else {
        set(undefined)
        confirm(false)
        view('groups')
        set(await qa<Plan>(project, 'twinSample', { id: v.left.id, ...opts }))
      }
    } catch (e) {
      fail((e as Error).message)
      confirm(false)
    } finally {
      wait(false)
    }
  }
  const ready = !!data?.items.length && !busy && !error
  return (
    <Overlay
      title="按组抽查质量命中"
      size="qa qt-pop qt-sample"
      onClose={close}
      footer={
        <>
          <button className="link" onClick={close}>
            返回核对
          </button>
          {error && <span role="alert">{error}</span>}
          {data && can('internal') && (
            <button className="secondary" disabled={!ready} onClick={() => confirm(true)}>
              <Download size={15} />
              导出抽查清单
            </button>
          )}
          {data && (
            <button className="primary" disabled={!ready} onClick={() => launch(data.items.map((r) => r.k))}>
              调查样本 · {count(data.items.length)} 键<ArrowRight size={15} />
            </button>
          )}
        </>
      }
    >
      <div className="qa-stack">
        <section className="qs-plan">
          <div>
            <b>筛选范围 · {count(v.rows.total)} 项</b>
            <p>{filter}</p>
          </div>
          <form
            onSubmit={(e) => {
              e.preventDefault()
              void run()
            }}
          >
            <label>
              最多抽查
              <input
                type="number"
                aria-label="抽查键数上限"
                min={1}
                max={300}
                step={1}
                disabled={busy}
                value={limit}
                onChange={(e) => {
                  type(e.target.value)
                  set(undefined)
                  fail('')
                }}
              />
              键
            </label>
            <button type="submit" className="primary" disabled={busy || !ok}>
              {busy ? <Spinner /> : <RefreshCw size={15} />}
              {data ? '重新取样' : '生成样本'}
            </button>
          </form>
        </section>
        {!ok && <span role="alert">请输入 1 到 300 的整数。</span>}
        {busy && !data && <p role="status">正在校验两侧底稿、排除已有调查并按组取样…</p>}
        {!data && (
          <div className="qs-explain">
            <b>从全部筛选结果取样，不受当前页和手动勾选影响。</b>
            <p>
              按规则、命中类型和报文结论分组。先照顾抽到键数少的组，同等情况下优先阻断规则，再优先少见情形。
            </p>
            <p>
              排除已有调查、无法配对和币种待核的记录。一个键可同时覆盖多组。调查将带入该键在这对测试中的全部同口径命中，最多
              1,200 项。
            </p>
          </div>
        )}
        {data && (
          <>
            <div className="qs-stats">
              <section>
                <span>抽中业务键</span>
                <b>{count(data.items.length)}</b>
              </section>
              <section>
                <span>已覆盖 / 可抽查组</span>
                <b>
                  {count(data.covered)} / {count(data.eligible)}
                </b>
              </section>
              <section>
                <span>筛选内抽中 / 可选项</span>
                <b>
                  {count(data.selected)} / {count(data.available)}
                </b>
              </section>
              <section>
                <span>调查带入全部命中</span>
                <b>{count(data.cost)}</b>
              </section>
            </div>
            <div className="qs-skip">
              排除已有调查 {count(data.held)} 项
              {Object.entries(data.skipped).map(([k, n]) => (
                <span key={k}>
                  {v.labels[k]} {count(n)} 项
                </span>
              ))}
            </div>
            {data.stopped && (
              <p className="mt-caution">加入下一业务键会超过 1,200 项。可拆分规则或范围再次取样。</p>
            )}
            {!data.available && (
              <p className="mt-caution">当前范围没有可抽查的业务键，请先核查已有调查或配对情况。</p>
            )}
            <div className="qs-tabs">
              <button aria-pressed={tab === 'groups'} onClick={() => view('groups')}>
                分组覆盖
              </button>
              <button aria-pressed={tab === 'missed'} onClick={() => view('missed')}>
                未抽到 · {count(data.eligible - data.covered)} 组
              </button>
              <button aria-pressed={tab === 'keys'} onClick={() => view('keys')}>
                业务键清单
              </button>
            </div>
            {tab === 'keys' ? (
              <RecordList records={data.items} />
            ) : (
              <Matrix groups={data.groups} labels={v.labels} missed={tab === 'missed'} />
            )}
            <p>{data.method} 样本不能推算总体合格率。</p>
            <small title={data.stamp}>
              清单摘要 {data.stamp.slice(0, 12)} · 以核对时已有调查为准，取样不会修改问题状态。
            </small>
          </>
        )}
      </div>
      {ack && data && (
        <Overlay
          title="导出抽查清单"
          size="qa qt-pop qt-export"
          onClose={() => confirm(false)}
          footer={
            <>
              <button className="secondary" onClick={() => confirm(false)}>
                取消
              </button>
              <button className="primary" disabled={busy} onClick={() => void run(true)}>
                {busy && <Spinner />}确认内部导出
              </button>
            </>
          }
        >
          <div className="qa-stack">
            <b>含 {count(data.items.length)} 个原始业务键和分组依据</b>
            <p>仅供项目内部核查。导出前会重新取样并校验摘要，若已有调查变动，请刷新后再核实。</p>
          </div>
        </Overlay>
      )}
    </Overlay>
  )
}
function Matrix({ groups, labels, missed }: { groups: Group[]; labels: Review['labels']; missed: boolean }) {
  const shown = groups.map((g, i) => ({ ...g, i })).filter((g) => !missed || (!!g.available && !g.selected))
  if (!shown.length) return <p>{missed ? '没有遗漏可抽查组。' : '没有可配对的命中组。'}</p>
  return (
    <div className="qa-scroll qs-table" key={String(missed)}>
      <table>
        <thead>
          <tr>
            {['组号', '规则', '级别', '命中', '报文', '筛选项', '已有调查', '可选键', '已抽键'].map((k) => (
              <th key={k}>{k}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {shown.map((g) => (
            <tr key={g.i}>
              <td>{g.i + 1}</td>
              <td>{g.rule}</td>
              <td>{g.level}</td>
              <td>{labels[g.kind]}</td>
              <td>{g.aligned ? '一致' : '有差异'}</td>
              <td>{count(g.total)}</td>
              <td>{count(g.held)}</td>
              <td>{count(g.available)}</td>
              <td>
                <span className={g.available && !g.selected ? 'qa-tag watch' : 'qs-picked'}>
                  {count(g.selected)}
                </span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
function RecordList({ records }: { records: Item[] }) {
  if (!records.length) return <p>尚未抽到业务键。</p>
  return (
    <div className="qa-scroll qs-table">
      <table>
        <thead>
          <tr>
            {['顺序', '原业务键', '选入组号', '同时覆盖组号', '筛选内命中', '调查项数'].map((k) => (
              <th key={k}>{k}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {records.map((r, i) => (
            <tr key={r.k}>
              <td>{i + 1}</td>
              <td>
                <code>{r.k}</code>
              </td>
              <td>{r.group + 1}</td>
              <td>{r.refs.map((j) => j + 1).join('、')}</td>
              <td>{count(r.refs.length)}</td>
              <td>{count(r.cost)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
