import { useState } from 'react'
import {
  ArrowRight,
  ArrowLeft,
  Database,
  FileSearch2,
  Link2Off,
  PlayCircle,
  Search,
  Table2,
} from 'lucide-react'
import { keyLabel } from './batch'
import { Overlay } from './common'
import { label, stats, type Row, type Trace } from './delta-replay'
import './delta-replay.css'
import { Contributions, Balance, type ExportParts } from './ReplayContributions'

function Path({ t, row, exportParts }: { t: Trace; row: Row; exportParts?: ExportParts }) {
  return (
    <div className="rpv-path">
      <div className="dml-title">
        <b>
          {keyLabel(row.key)}　{row.key.includes(row.currency) ? '' : row.currency}
        </b>
        <b>{row.field}</b>
        <small>{row.rule}</small>
        <span className="dl-gap" />
        <small>
          本次 {label(row.original[0].raw)} · 基准 {label(row.original[1].raw)}
        </small>
        <strong>{row.state}</strong>
      </div>
      <Contributions t={t} row={row} exportParts={exportParts} />
      {row.values.map((v, i) => {
        const e = t.editions[i],
          c = e.columns[row.index]
        return (
          <div key={e.version} className={'rpv-pipeline' + (v.error ? ' blocked' : '')}>
            <div>
              <b>V{e.version}</b>
              <small>{i ? '对照' : '关联'}版本</small>
              <small>{v.line ? '主表第 ' + v.line + ' 行' : '无唯一原行'}</small>
            </div>
            <div>
              {v.sources?.length ? (
                v.sources.map((s, j) => (
                  <div key={j} className="rpv-point">
                    <span>
                      {s.table}.{s.field}
                      {s.line ? ' · 行 ' + s.line : ''}
                    </span>
                    <b>{s.absent ? '关联未命中' : label(s.raw)}</b>
                  </div>
                ))
              ) : (
                <span>
                  {c.terms
                    ? c.terms.length + ' 项组成 · ' + c.terms.map((t) => t.system).join('、')
                    : c.source || '无源字段'}
                </span>
              )}
            </div>
            <ArrowRight size={15} />
            <div>
              <small>字段映射 · 行 {c.row}</small>
              <b>{c.rule || '未设置'}</b>
              {v.substitution && <strong>{v.substitution}</strong>}
            </div>
            <ArrowRight size={15} />
            <div>
              <small>
                {e.table}.{c.target}
              </small>
              <b>{label(v.raw)}</b>
              {v.value != null && v.value !== v.raw && <small>比对值 {label(v.value)}</small>}
            </div>
            <div>
              <b className={v.error ? 'dml-warn' : ''}>{v.state}</b>
              {v.error && <span>{v.error}</span>}
            </div>
          </div>
        )
      })}
      <small>
        {row.kind === 'money'
          ? '本次与基准均按元展示。回放按 ' + t.config.unit + ' 转为元，沿用原容差 ' + t.tolerance + ' 元。'
          : 'SQL NULL 在导出到文本时为空列，核查保留其来源。'}{' '}
        同一快照的重放结果不能证明当期实际运行版本。
      </small>
    </div>
  )
}

export function Execution({ t, exportParts }: { t: Trace; exportParts?: ExportParts }) {
  const [side, pick] = useState('')
  const [state, select] = useState('')
  const [word, search] = useState('')
  const [i, choose] = useState(0)
  const rows = t.results.filter(
    (r) =>
      (!state || state === r.state) &&
      (!side ||
        (side === '两侧'
          ? r.reconciliation?.unresolved.length === 2
          : r.reconciliation?.unresolved.includes(side))) &&
      [
        r.field,
        r.ref,
        ...r.key,
        r.currency,
        ...t.editions.flatMap((e) => e.columns[r.index].terms?.map((t) => t.system + ' ' + t.physical) || []),
        ...r.values.flatMap((v) => v.parts?.flatMap((p) => p.examples.flatMap((x) => x.keys)) || []),
        ...r.values.map((v) => v.value),
        ...r.values.map((v) => v.error),
      ]
        .join(' ')
        .toLowerCase()
        .includes(word.trim().toLowerCase()),
  )
  const start = Math.floor(i / 5) * 5
  const current = rows[i]
  return (
    <div className="rpv-read">
      <div className={'rpv-metrics' + (t.editions.length === 1 ? ' single' : '')}>
        {t.editions.map((e, i) => (
          <div key={e.version}>
            <div className="dml-title">
              <Database size={14} />
              <b>
                V{e.version}　{i ? '对照版本' : '关联版本'}
              </b>
              <span>{e.table}</span>
              <span className="dl-gap" />
              <span className={e.issues ? 'dml-warn' : 'dml-ok'}>
                {e.issues ? e.issues + ' 项执行异常' : '执行无异常'}
              </span>
            </div>
            <div className="dml-title">
              <span>主表 {e.inputs[0].rows} 行</span>
              <span>过滤 {e.excluded} 行</span>
              <span>输出 {e.projected} 行</span>
              <small>{stats(e.stats)}</small>
            </div>
            <small>取数条件　{e.where || '全量'}</small>
            {e.issueTypes.slice(0, 2).map((x, i) => (
              <span className="dml-warn" key={i}>
                {x.field} · {x.reason}　{x.count} 项
              </span>
            ))}
          </div>
        ))}
      </div>
      <Balance
        t={t}
        side={side}
        pick={(s) => {
          pick(s)
          choose(0)
          select('')
        }}
      />
      <div className="dml-title dml-filter">
        <div className="dml-switch">
          {['', ...Object.keys(t.counts)].map((s) => (
            <button
              aria-pressed={state === s}
              key={s}
              onClick={() => {
                select(s)
                choose(0)
              }}
            >
              {s || '全部'} {s ? t.counts[s] : t.results.length}
            </button>
          ))}
        </div>
        <span className="dl-gap" />
        <label className="dl-search">
          <Search size={14} />
          <input
            value={word}
            onChange={(e) => {
              search(e.target.value)
              choose(0)
            }}
            placeholder="业务键、字段或异常"
          />
        </label>
      </div>
      <div className="rpv-data">
        <div className={'rpv-grid' + (t.editions.length === 1 ? ' single' : '')}>
          <div>
            {[
              '业务键',
              '比对字段',
              '本次',
              '基准',
              ...t.editions.map((e) => 'V' + e.version + ' 回放'),
              '重现情况',
            ].map((s) => (
              <span key={s}>{s}</span>
            ))}
          </div>
          {rows.slice(start, start + 5).map((r, j) => (
            <button aria-pressed={i === j + start} key={start + j} onClick={() => choose(start + j)}>
              {[
                keyLabel(r.key),
                r.field,
                ...r.original.map((v) => label(v.raw)),
                ...r.values.map((v) => (v.error ? '待核' : label(v.value))),
                r.state,
              ].map((v, k) => (
                <span key={k} title={v}>
                  {v}
                </span>
              ))}
            </button>
          ))}
        </div>
        {!current && <p>当前条件下没有记录。</p>}
      </div>
      <div className="dml-title">
        <small>
          {current ? i + 1 : 0} / {rows.length}　选行核对每个版本的源值与输出
        </small>
        <span className="dl-gap" />
        <button className="link" disabled={!i} onClick={() => choose(i - 1)}>
          <ArrowLeft size={14} />
          上一处
        </button>
        <button className="link" disabled={i >= rows.length - 1} onClick={() => choose(i + 1)}>
          下一处
          <ArrowRight size={14} />
        </button>
      </div>
      {current && (
        <Path t={t} row={current} key={current.ref + ':' + current.index} exportParts={exportParts} />
      )}
      <details>
        <summary>输入快照与执行依据</summary>
        <p>{t.config.basis}</p>
        <p>
          业务键顺序　{t.config.keys.join(' + ')}　{t.config.currency && '币种列 ' + t.config.currency}
        </p>
        {t.config.bindings.map((b) => (
          <div key={b.key} className="rpv-proof">
            <small>
              {b.physical ? b.system + ' · ' + b.physical : b.key} ← {b.name} · {b.source.sheet || '文本'} ·
              表头 {b.source.header}
            </small>
            <small>
              {Object.entries(b.columns)
                .map(([k, c]) => k + ' ← ' + c)
                .join('　')}
            </small>
            <small>原件　{b.sha}</small>
          </div>
        ))}
        {t.editions.map((e) => (
          <div key={e.version} className="rpv-proof">
            <small>
              V{e.version} 工作簿　{e.digest}
            </small>
            <small>执行逻辑　{e.sqlStamp}</small>
          </div>
        ))}
        <small>回放摘要　{t.stamp}</small>
      </details>
    </div>
  )
}

export function ReplayEvidence({ t, remove }: { t?: Trace; remove?: () => void }) {
  const [open, show] = useState(false)
  const [warn, ask] = useState(false)
  if (!t) return null
  return (
    <section className="dml-saved rpv-saved">
      <div className="dml-title">
        <PlayCircle size={16} />
        <b>同源回放 · {t.editions.map((e) => 'V' + e.version).join(' / ')}</b>
        <span>
          可核实 {t.ready} / {t.results.length} 处
        </span>
        <small>{stats(t.counts)}</small>
        <span className="dl-gap" />
        <button className="link" onClick={() => show(true)}>
          <FileSearch2 size={14} />
          查看回放结果
        </button>
        {remove && (
          <button className="link" onClick={() => ask(!warn)}>
            <Link2Off size={14} />
            {warn ? '取消' : '解除回放引用'}
          </button>
        )}
      </div>
      {remove && warn && (
        <div className="dml-title">
          <span>仅解除当前草稿引用，保留原件及已保存版本。</span>
          <button className="link" onClick={remove}>
            确认解除回放引用
          </button>
        </div>
      )}
      {open && (
        <Overlay
          size="dl-pop dml-pop rpv-pop"
          title={
            <>
              <Table2 size={18} />
              已核实的回放记录
            </>
          }
          onClose={() => show(false)}
          footer={
            <button className="secondary" onClick={() => show(false)}>
              返回调查
            </button>
          }
        >
          <Execution t={t} />
        </Overlay>
      )}
    </section>
  )
}
