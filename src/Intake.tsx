import { useState, useEffect } from 'react'
import { Database, TriangleAlert, Link2, FileSpreadsheet, ArrowRight, FileCheck2 } from 'lucide-react'
import { MaterialSide } from './BatchWizard'
import { Overlay, Spinner } from './common'
import { api, formatTime, type Values, type Field, type Job, type InputOrigin } from './domain'
import { batchApi, blankSource, count, SCENE_MAX_FIELDS, type Material, type Sample } from './batch'
import './intake.css'

type Book = { version: number; name: string; created: number }
type Scene = { id: string; name: string; table: string; count: number; total: number; filter: string }
type Summary = {
  count: number
  referenced?: number
  matched?: number
  systems?: string[]
  missing?: string[]
  filter?: string
  errors?: number
  warnings?: number
  columns?: number
  sha?: string
}
export type Resolved = {
  request: Record<string, unknown>
  values: Values
  labels: Values
  hashes: Values
  summary: Summary
}
const get = <T,>(project: string, op: string, body: object = {}) => api<T>('intake', { project, op, ...body })
export const fromJob = (project: string, id: string, field: string) =>
  get<Resolved>(project, 'resolve', { request: { kind: 'task', id, field } })
export const available = (key: string) =>
  ['mapping', 'dictionary', 'data', 'history', 'east', 'rules'].includes(key)
export function reference(data: Resolved, key: string): InputOrigin {
  return { request: data.request, label: data.labels[key], sha: data.hashes[key], field: key }
}

export function InputSource({ origin, remove }: { origin: InputOrigin; remove?: () => void }) {
  return (
    <div className="in-source">
      <Link2 size={14} />
      <b>{origin.label}</b>
      <code title={'SHA-256 · ' + origin.sha}>{origin.sha.slice(0, 12)}</code>
      {remove && (
        <button className="link" onClick={remove}>
          解除引用
        </button>
      )}
    </div>
  )
}

type Props = {
  project: string
  job: Job
  fields: Field[]
  field: string
  close: () => void
  apply: (data: Resolved) => void
}
export default function Intake({ project, job, fields, field, close, apply }: Props) {
  const supports = ['mapping', 'dictionary'].includes(field)
  const both = 'dictionary' in job.payload
  const [mode, switchTo] = useState(supports ? 'book' : 'material')
  const [version, select] = useState(0)
  const [books, list] = useState<Book[]>()
  const [choices, scenarios] = useState<{ version: number; items: Scene[] }>()
  const [active, choose] = useState('')
  const [sourceMode, selectMode] = useState(both ? 'customer' : 'mapping')
  const [docs, update] = useState<Material[]>([])
  const [source, pick] = useState(blankSource)
  const [sample, ready] = useState<Sample>()
  const [saving, wait] = useState('')
  const [error, fail] = useState('')
  const [confirmed, allow] = useState<{ key: string; result: Resolved }>()
  const isBook = mode === 'book'
  const current = version || books?.[0]?.version || 0
  const options = choices?.version === current ? choices.items : []
  const scene = options.find((v) => v.id === active) || options[0]
  const label = fields.find((f) => f.key === field)?.label
  const key = JSON.stringify(
    isBook
      ? { kind: 'workbook', version: current, scene: scene?.id, mode: sourceMode }
      : { kind: 'material', source, field },
  )
  const value = confirmed?.key === key ? confirmed.result : undefined
  const summary = value?.summary
  useEffect(() => {
    let live = true
    fail('')
    if (isBook) {
      get<Book[]>(project, 'books')
        .then((r) => {
          if (live) list(r)
        })
        .catch((e) => {
          if (live) fail(e.message)
        })
    } else {
      batchApi<{ items: Material[] }>(project, 'materials')
        .then((r) => {
          if (live) update((old) => [...old, ...r.items.filter((i) => !old.some((o) => o.id === i.id))])
        })
        .catch((e) => {
          if (live) fail(e.message)
        })
    }
    return () => {
      live = false
    }
  }, [project, isBook])
  useEffect(() => {
    if (!isBook || !current) return
    let live = true
    fail('')
    get<Scene[]>(project, 'scenes', { version: current })
      .then((items) => {
        if (live) scenarios({ version: current, items })
      })
      .catch((e) => {
        if (live) fail(e.message)
      })
    return () => {
      live = false
    }
  }, [project, isBook, current])
  useEffect(() => {
    fail('')
    allow(undefined)
  }, [key])
  async function inspect() {
    if (value) return apply(value)
    fail('')
    wait('validate')
    try {
      const r = await get<Resolved>(project, 'resolve', { request: JSON.parse(key) })
      allow({ key, result: r })
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait('')
    }
  }
  const busy = !!saving
  return (
    <Overlay
      size="wide in-picker"
      title="引用项目资产"
      onClose={() => {
        if (!busy) close()
      }}
      footer={
        <>
          <button className="secondary" disabled={busy} onClick={close}>
            取消
          </button>
          <button className="primary" disabled={busy || (isBook ? !scene : !sample)} onClick={inspect}>
            {busy ? <Spinner /> : value ? <Link2 size={16} /> : <FileCheck2 size={16} />}
            {value ? '确认引用' : '核对引用范围'}
          </button>
        </>
      }
    >
      <div className="bw bc-form in-form">
        {supports && (
          <div className="tabs">
            <button disabled={busy} className={isBook ? 'selected' : ''} onClick={() => switchTo('book')}>
              <FileSpreadsheet size={15} />
              归档工作簿
            </button>
            <button
              disabled={busy}
              className={!isBook ? 'selected' : ''}
              onClick={() => switchTo('material')}
            >
              <Database size={15} />
              项目材料
            </button>
          </div>
        )}
        <div className="in-banner">
          <b>{isBook && both ? '按取数场景引用字段映射与字典' : label}</b>
          <small>
            {isBook
              ? '同一场景的映射将应用于计划中使用映射的步骤，当前输入会被替换。'
              : '保留完整数据与表头，不会截取前几行代替完整材料。'}
          </small>
        </div>
        {isBook ? (
          books === undefined && !error ? (
            <Spinner />
          ) : !books?.length ? (
            <div className="bw-note">请先到「ETL 开发」保存标准工作簿，或切换到「项目材料」选择文件。</div>
          ) : (
            <>
              <label>
                工作簿版本
                <select
                  disabled={busy}
                  value={current}
                  onChange={(e) => {
                    select(Number(e.target.value))
                    choose('')
                  }}
                >
                  {books.map((b) => (
                    <option key={b.version} value={b.version}>
                      V{b.version} · {b.name} · {formatTime(b.created)}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                取数场景
                <select
                  disabled={busy || !options.length}
                  value={scene?.id || ''}
                  onChange={(e) => choose(e.target.value)}
                >
                  {!options.length && (
                    <option>{choices?.version === current ? '该版本没有取数场景' : '读取范围中'}</option>
                  )}
                  {options.map((v) => (
                    <option key={v.id} value={v.id}>
                      {v.id} · {v.name} → {v.table} · {v.count} 条映射
                    </option>
                  ))}
                </select>
              </label>
              {both && (
                <label>
                  字典依据
                  <select disabled={busy} value={sourceMode} onChange={(e) => selectMode(e.target.value)}>
                    <option value="customer">客户元数据 · 锁定各源系统当前版本</option>
                    <option value="book">本工作簿 · 源字段目录</option>
                  </select>
                </label>
              )}
              {scene?.filter && (
                <small>场景条件　{scene.filter}。这里取字段定义，行过滤在源表联调时执行。</small>
              )}
            </>
          )
        ) : (
          <>
            <MaterialSide
              caption={label}
              project={project}
              side="left"
              docs={docs}
              selected={source}
              pick={(next) => {
                ready(undefined)
                pick(next)
              }}
              ready={ready}
              sample={sample}
              uploaded={(item) => update((d) => [item, ...d.filter((x) => x.id !== item.id)])}
              loading={(v) => wait(v ? 'upload' : '')}
              locked={saving === 'validate'}
            />
            <small>
              单项最多 20 万字，数据或字典最多 1,500 行，映射 {SCENE_MAX_FIELDS} 行，规则 48 行。核对大量数据请使用批量工具。
            </small>
          </>
        )}
        {error && (
          <div className="bw-error" role="alert">
            <TriangleAlert size={16} />
            {error}
          </div>
        )}
        {value && summary && (
          <div className="in-review">
            <strong>
              <FileCheck2 size={16} />
              将写入本次执行计划
            </strong>
            <div>
              {Object.entries(value.values).map(([k]) => (
                <div key={k}>
                  <span>{fields.find((f) => f.key === k)?.label}</span>
                  <ArrowRight size={13} />
                  <b>{value.labels[k]}</b>
                </div>
              ))}
            </div>
            <small>
              {isBook
                ? count(summary.count) +
                  ' 个目标字段' +
                  (both
                    ? '　·　字典命中 ' +
                      count(summary.matched) +
                      ' / ' +
                      count(summary.referenced) +
                      ' 个取值字段'
                    : '')
                : count(summary.count) + ' 条数据　·　' + count(summary.columns) + ' 列'}
            </small>
            {!!summary.missing?.length && (
              <p>
                未命中　{summary.missing.slice(0, 5).join('、')}
                {summary.missing.length > 5 ? ' 等' : ''}。请复核缺失定义。
              </p>
            )}
            {!!summary.errors && (
              <p>当前场景有 {summary.errors} 项联调错误。可以分析字段影响，执行取数前需先修正。</p>
            )}
          </div>
        )}
      </div>
    </Overlay>
  )
}
