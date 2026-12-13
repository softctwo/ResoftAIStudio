import { useState, useEffect, type ReactNode } from 'react'
import { ArrowUpRight, FileCheck2, ListFilter } from 'lucide-react'
import { useAccess } from './Access'
import { FixedEvidence, type Locate } from './FixedEvidence'
import { XmlEvidence } from './XmlEvidence'
import { batchApi, type Batch, count, label, type Sample, type Source, type Material } from './batch'
import { qa, type WirePick, type WireDetails } from './quality'
import { Spinner } from './common'
import './quality-wire.css'

type WireItem = Pick<
  WireDetails,
  'run' | 'side' | 'name' | 'revision' | 'family' | 'contract' | 'date' | 'method' | 'record'
>
type Choice = { source: Source; wire: WireItem; file: string; fileSha: string; demo: boolean }
export type WirePreview = { sample: Sample; doc: Material; wire: WireDetails; demo: boolean }

function method(w: WireItem) {
  return w.record ? 'XML' : w.method === 'fixed' ? '定长' : w.method === 'plain' ? '分隔' : '表格'
}
export function WireBasis({
  wire: w,
  open,
  children,
}: {
  wire: WireDetails
  open?: (id: string) => void
  children?: ReactNode
}) {
  return (
    <div className="qw-basis">
      <header>
        <FileCheck2 size={16} />
        <strong>
          {w.name} · V{w.revision} · {label(w.side)}
        </strong>
        <span>{w.date}</span>
        {open && (
          <button className="link" onClick={() => open(w.run)}>
            原核对批次
            <ArrowUpRight size={13} />
          </button>
        )}
        {children}
      </header>
      <div className="qw-labels">
        <span>
          {method(w)} · 全部 {count(w.rows)} 笔　{w.columns} 列
        </span>
        <span>原业务键　{w.keys.join(' ＋ ')}</span>
        {w.amount && (
          <span>
            原单位　{w.amount}（{w.unit}）
          </span>
        )}
        {w.dayField && <span>逐笔报告日　{w.dayField}</span>}
      </div>
      {w.record && (
        <p>
          记录路径　<code>{w.record}</code>　·　位置按记录序号计
        </p>
      )}
      {!!w.omitted.length && (
        <p>
          比对时排除的 {w.omitted.length} 列仍可单独检查　{w.omitted.join('、')}
        </p>
      )}
      <details>
        <summary>批次与解析依据</summary>
        <small>原核对批次　{w.run}</small>
        <small>核对结果 SHA-256　{w.sha}</small>
        <small>解析约定 SHA-256　{w.contract}</small>
      </details>
    </div>
  )
}

const token = (s: WirePick) => s.run + '-' + s.side
function candidate(d: Choice, previous?: WireDetails) {
  if (!previous) return true
  const w = d.wire
  if (previous.contract !== w.contract || previous.side !== w.side) return false
  return w.side === 'left'
    ? previous.family === w.family && w.revision > previous.revision
    : previous.family !== w.family
}

export function QualityWire({
  project,
  value,
  previous,
  priorSha,
  initial,
  reset,
  receive,
}: {
  project: string
  value?: WirePreview
  previous?: WireDetails
  priorSha?: string
  initial?: WirePick
  reset: () => void
  receive: (v: WirePreview) => void
}) {
  const [items, list] = useState<Choice[]>()
  const [key, pick] = useState(() => (value ? token(value.wire) : initial ? token(initial) : ''))
  const [attempt, reload] = useState(0)
  const [query, search] = useState('')
  const [error, fail] = useState('')
  useEffect(() => {
    let live = true
    fail('')
    qa<{ items: Choice[] }>(project, 'wireChoices')
      .then((d) => {
        if (!live) return
        list(
          d.items.filter(
            (r) => candidate(r, previous) && !(previous?.side === 'right' && priorSha === r.fileSha),
          ),
        )
      })
      .catch((e) => {
        if (live) fail(e.message)
      })
    return () => {
      live = false
    }
  }, [project, previous, priorSha, attempt])
  const selected = items?.find((v) => token(v.wire) === key)
  useEffect(() => {
    if (!selected || value) return
    let live = true
    fail('')
    qa<WirePreview>(project, 'wirePreview', { source: selected.source })
      .then((v) => {
        if (!live) return
        if (
          v.doc.sha !== selected.fileSha ||
          v.wire.contract !== selected.wire.contract ||
          token(v.wire) !== key
        )
          throw Error('报文版本与所选依据不一致，请重新读取')
        receive(v)
      })
      .catch((e) => {
        if (live) fail(e.message)
      })
    return () => {
      live = false
    }
  }, [project, selected, key, value])
  const select = (v: string) => {
    reset()
    pick(v)
    fail('')
  }
  const retry = () => {
    reset()
    list(undefined)
    fail('')
    reload((n) => n + 1)
  }
  const filtered =
    items?.filter(
      (v) =>
        token(v.wire) === key ||
        [v.file, v.wire.name, label(v.wire.side), v.wire.date, method(v.wire)]
          .join(' ')
          .toLowerCase()
          .includes(query.trim().toLowerCase()),
    ) || []
  const sample = value?.sample
  return (
    <div className="qw-pick">
      {previous && (
        <p className="qa-note">
          {previous.side === 'left'
            ? '请先在交付批次导入整改报文并完成复测，此处只列同一系列的后续版本。'
            : '更正基准需另建同口径报文比对，此处只列结构相同且原件已变更的其他系列。'}
        </p>
      )}
      {error && (
        <div className="mt-alert" role="alert">
          {error}　
          <button className="link" onClick={retry}>
            重新读取
          </button>
        </div>
      )}
      {!items && !error && <Spinner />}
      {items?.length === 0 && (
        <div className="qa-note">
          没有可用报文。请先在「交付批次 → 报文比对」完成一批核对。
          <button className="link" onClick={retry}>
            刷新批次
          </button>
        </div>
      )}
      {!!items?.length && (
        <>
          <div className="qw-pair">
            {items.length > 6 && (
              <label>
                搜索批次或文件
                <input
                  type="search"
                  placeholder="名称、日期、报文侧"
                  value={query}
                  onChange={(e) => search(e.target.value)}
                />
              </label>
            )}
            <label>
              送测批次及原件侧
              <select
                aria-label="送测报文"
                value={selected ? key : ''}
                onChange={(e) => select(e.target.value)}
              >
                <option value="">选择已完成比对的报文</option>
                {filtered.map((v) => (
                  <option key={token(v.wire)} value={token(v.wire)}>
                    {v.demo ? '[演练] ' : ''}
                    {v.wire.name} · V{v.wire.revision} · {v.wire.date} · {label(v.wire.side)} · {v.file}
                  </option>
                ))}
              </select>
            </label>
          </div>
          {!error && key && !selected && <small role="alert">此批次已不可用，请重新选择。</small>}
          {selected && !error && !value && <Spinner />}
        </>
      )}
      {value && sample && (
        <>
          <WireBasis wire={value.wire} />
          <SourceSample key={key} name={value.doc.name} xml={!!value.wire.record} sample={sample} />
          <small>
            前 {sample.rows.length} 笔，每值最多展示 240
            字。检查按原件解析值执行，包含未配对或比对相同的记录，不沿用跨文件金额换算。请核对本次所用业务键与规则单位。
          </small>
          {value.wire.keys.length > 8 && (
            <div role="alert" className="qa-note">
              原联合键超过 8 列，未自动带入。请确认可唯一定位的测试键，缺键时无法逐笔追踪复测。
            </div>
          )}
        </>
      )}
    </div>
  )
}

export function WireLocate({
  wire: w,
  project,
  name,
  version,
  row,
}: {
  wire: WireDetails
  project: string
  name: string
  version: string
  row: number
}) {
  const { can } = useAccess()
  const [batch, save] = useState<Batch>()
  const [busy, wait] = useState(false)
  const [error, fail] = useState('')
  const [position, select] = useState<Locate>()
  const xml = w.method === 'xml'
  if (!can('batch') || (!xml && w.method !== 'fixed')) return null
  const open = async () => {
    fail('')
    wait(true)
    try {
      const data = await batchApi<Batch>(project, 'detail', { id: w.run })
      if (
        data.id !== w.run ||
        data.sha !== w.sha ||
        data.state !== 'ready' ||
        !data.wire ||
        (xml ? !data.summary.wire?.xml?.[w.side] : !data.summary.wire?.fixed?.[w.side])
      )
        throw Error('核对批次与送测依据不符，请核实原件及版本。')
      save(data)
      select({ line: row, side: w.side, name })
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  const LocateSource = xml ? XmlEvidence : FixedEvidence
  return (
    <>
      <button className="link" onClick={open} disabled={busy}>
        {version}
        {method(w)}定位
      </button>
      {error && <small role="alert">{error}</small>}
      {position && batch && (
        <LocateSource
          project={project}
          current={position}
          select={select}
          run={batch}
          close={() => select(undefined)}
        />
      )}
    </>
  )
}

export function SourceSample({ sample, name, xml }: { sample: Sample; name: string; xml: boolean }) {
  const [index, set] = useState(1)
  const limit = 8
  return (
    <>
      <div className="qw-sample-title">
        <span>
          <ListFilter size={14} />
          原件试读 · {name}
        </span>
        <span>
          第 {index} / {Math.ceil(sample.headers.length / limit)} 页
          <button className="link" disabled={index <= 1} onClick={() => set(index - 1)}>
            前 8 列
          </button>
          <button
            className="link"
            disabled={index * limit >= sample.headers.length}
            onClick={() => set(index + 1)}
          >
            后 8 列
          </button>
        </span>
      </div>
      <div className="qw-scroll">
        <table>
          <thead>
            <tr>
              <th>{xml ? '记录' : '原行'}</th>
              {sample.headers.slice((index - 1) * limit, index * limit).map((v) => (
                <th key={v}>{v}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {sample.rows.map((r) => (
              <tr key={r.line}>
                <td>{r.line}</td>
                {r.values.slice((index - 1) * limit, index * limit).map((v, i) => (
                  <td title={JSON.stringify(v)} key={i}>
                    {JSON.stringify(v)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  )
}
