import { createPortal } from 'react-dom'
import { useEffect, useState } from 'react'
import { ArrowRight, FileSearch } from 'lucide-react'
import { Overlay, Spinner } from './common'
import { CompositionProof } from './CompositionProof'
import { extract } from './extract'
import type { Material } from './batch'
import './extract-groups.css'
import './extract-merge.css'

type Input = { field: string; column: string; value: string | null }
type Source = {
  grouped?: boolean
  system?: string
  physical?: string
  table: string
  role: string
  name: string
  sheet: string
  line: number | null
  sha: string
  columns: Input[]
}
type Field = {
  targetField: string
  targetName: string
  targetType: string
  sourceTable: string
  sourceField: string
  rule: string
  rowNo: number
  key: string
  value: string
  applied: string
  operation: string
  relatedTable: string
  relatedField: string
}
type Evidence = {
  combined?: string[]
  id: string
  scene: string
  name: string
  where: string
  target: string
  version: number
  date: string
  digest: string
  sha: string
  demo: boolean
  seq: number
  pos: number
  line: number
  file: string
  fileSha: string
  merge: { id: string; sha: string; review: { actor: string; note: string } } | null
  businessKey: string[]
  keys: string[]
  sources: Source[]
  fields: Field[]
}
const substitution: Record<string, string> = {
  empty: '来源为空',
  unknown: '字典未命中',
  unmatched: '关联未匹配',
}
function Cell({ sources, table, field }: { sources: Source[]; table: string; field: string }) {
  if (!field || !table) return <>—</>
  const src = sources.find((s) => s.table.toLowerCase() === table.toLowerCase())
  const cell = src?.columns.find((c) => c.field.toLowerCase() === field.toLowerCase())
  return (
    <div className="em-cell">
      <strong>{cell?.value ?? '未匹配'}</strong>
      {cell?.value === '' ? '（空）' : ''}
      <small>
        {table}.{field}
        {cell?.column && cell.column !== field ? ' ← ' + cell.column : ''}
        {src?.line ? ' · 原行 ' + src.line : ''}
      </small>
    </div>
  )
}

function Trace({
  project,
  doc,
  line,
  field,
  close,
}: {
  project: string
  doc: Material
  line: number
  field: string
  close: () => void
}) {
  const [e, load] = useState<Evidence>()
  const [error, fail] = useState('')
  const [filter, write] = useState('')
  const [retry, again] = useState(0)
  useEffect(() => {
    let live = true
    fail('')
    load(undefined)
    extract<Evidence>(project, 'outputTrace', { material: doc.id, line })
      .then((v) => {
        if (live) load(v)
      })
      .catch((err) => {
        if (live) fail(err.message)
      })
    return () => {
      live = false
    }
  }, [project, doc.id, line, retry])
  const match = (m: Field) => !!field && m.targetField.toLowerCase() === field.toLowerCase()
  const rows = (e?.fields || [])
    .filter((m) =>
      [m.targetName, m.targetField, m.sourceTable, m.sourceField, m.rule, m.relatedTable, m.relatedField]
        .join(' ')
        .toLowerCase()
        .includes(filter.toLowerCase().trim()),
    )
    .sort((a, b) => Number(match(b)) - Number(match(a)))
  return (
    <Overlay
      title="追溯取数行"
      size="results eg-box"
      onClose={close}
      footer={
        <button className="primary" onClick={close}>
          返回差异证据
        </button>
      }
    >
      <section className="eg-review em-trace">
        {error ? (
          <p role="alert" className="bw-error">
            {error}{' '}
            <button className="link" onClick={() => again((v) => v + 1)}>
              重新核实
            </button>
          </p>
        ) : !e ? (
          <div className="eg-row">
            <Spinner />
            核实送测文件、联调记录与来源原件…
          </div>
        ) : (
          <>
            <div className="eg-row em-title">
              <h3>{e.target}</h3>
              <span>
                {e.date} · Mapping V{e.version}　{e.demo ? '合成演练' : '项目内部'}
              </span>
              <b className="eg-end">{e.keys.map((n, i) => n + ' = ' + e.businessKey[i]).join('　')}</b>
            </div>
            <div className="em-path">
              <div>
                <small>送测文件 · 第 {e.line} 行</small>
                <strong>{e.file}</strong>
              </div>
              <ArrowRight size={16} />
              <div>
                <small>
                  {e.merge ? '合并第 ' + e.pos + ' 笔 · ' : ''}场内第 {e.seq} 笔
                </small>
                <strong>
                  {e.scene} · {e.name}
                </strong>
              </div>
              <ArrowRight size={16} />
              <div>
                <small>
                  {e.sources[0].table} · 主表第 {e.sources[0].line} 行
                </small>
                <strong>
                  {e.sources[0].name} {e.sources[0].sheet}
                </strong>
              </div>
            </div>
            <div>
              <b>取数条件　</b>
              <code>{e.where || '主表全量'}</code>
              {e.merge && (
                <small>
                  合并复核　{e.merge.review.actor} · {e.merge.review.note}
                </small>
              )}
            </div>
            <div className="eg-row">
              <h3>
                字段取值 · {rows.length} / {e.fields.length}
              </h3>
              <input
                type="search"
                aria-label="筛选取数列"
                value={filter}
                onChange={(v) => write(v.target.value)}
                placeholder="字段、表名或转换规则"
              />
              <small className="eg-end">优先显示核对金额列</small>
            </div>
            <div className="eg-scroll em-details">
              <table>
                <thead>
                  <tr>
                    <th>报送字段</th>
                    <th>送测值</th>
                    <th>绑定原值</th>
                    <th>加工规则</th>
                    <th>字段映射</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((m) => (
                    <tr key={m.targetField} className={match(m) ? 'eg-on' : ''}>
                      <td>
                        <b>{m.targetField}</b>
                        <small>
                          {m.targetName}
                          {m.key === 'Y' ? ' · 主键' : ''}
                        </small>
                      </td>
                      <td>
                        <strong>{m.value || '（空）'}</strong>
                        <small>{m.targetType}</small>
                      </td>
                      <td>
                        {e.combined?.includes(m.targetField) ? (
                          <CompositionProof
                            project={project}
                            run={e.id}
                            record={e.seq}
                            field={m.targetField}
                          />
                        ) : (
                          <Cell sources={e.sources} table={m.sourceTable} field={m.sourceField} />
                        )}
                        {m.relatedField && (
                          <>
                            <small>备用来源</small>
                            <Cell sources={e.sources} table={m.relatedTable} field={m.relatedField} />
                          </>
                        )}
                      </td>
                      <td>
                        {m.rule || m.operation}
                        {m.applied && (
                          <small className="eg-warn">{substitution[m.applied]} · 触发替代取值</small>
                        )}
                      </td>
                      <td>第 {m.rowNo} 行</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {!rows.length && <p className="eg-empty">没有符合条件的字段。</p>}
            </div>
            <details className="em-range">
              <summary>来源原件、绑定列与校验摘要</summary>
              {e.sources.map((s) => (
                <div key={s.table}>
                  <b>
                    {s.role} · {s.system && s.system + ' / ' + s.physical + ' · '}
                    {s.table} · {s.name} {s.sheet} ·{' '}
                    {s.line ? (s.grouped ? '明细已分组，请从组合字段查看原行' : '原行 ' + s.line) : '未匹配'}
                  </b>
                  <small>{s.sha}</small>
                  <div className="em-values">
                    {s.columns.map((v) => (
                      <span key={v.field}>
                        <b>{v.column}</b>　{v.value ?? '未匹配'}
                      </span>
                    ))}
                  </div>
                </div>
              ))}
              <small>工作簿　{e.digest}</small>
              <small>联调　{e.sha}</small>
              {e.merge && <small>合并　{e.merge.sha}</small>}
              <small>送测材料　{e.fileSha}</small>
            </details>
            <small>
              只显示本次绑定的来源列，长值展示前 600 字。实际取值路径仍需与访谈口径、独立底数核对。
            </small>
          </>
        )}
      </section>
    </Overlay>
  )
}

export default function ExtractTrace({
  project,
  doc,
  line,
  field,
}: {
  project: string
  doc: Material
  line: number
  field: string
}) {
  const [visible, show] = useState(false)
  return (
    <>
      <button className="link em-trace-action" onClick={() => show(true)}>
        <FileSearch size={13} />
        追溯取数行
      </button>
      {visible &&
        createPortal(<Trace {...{ project, doc, line, field }} close={() => show(false)} />, document.body)}
    </>
  )
}
