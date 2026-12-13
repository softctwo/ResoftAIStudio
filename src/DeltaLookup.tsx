import { Columns, BundleTable, type Picks, type Combination, suggestColumns, bindable } from './DeltaBundle'
import { useEffect, useState } from 'react'
import { Check, FileSearch, Link2, Link2Off, Search, ArrowLeft, ArrowRight } from 'lucide-react'
import { Overlay, Spinner } from './common'
import { useAccess } from './Access'
import { MaterialSide } from './BatchWizard'
import { amount, batchApi, keyLabel, type Material, type Sample } from './batch'
import { labels, source, type Call, type Edit, type Facts, type Form, type Proof, type Study } from './deltas'
import {
  removeLookup,
  defaults,
  propose,
  roles,
  type Options,
  type Preview,
  type Role,
  type Used,
} from './delta-lookup'
import { Examples, Net, RollupSetup, RuleInfo, Trail, readyRollup, type ArchiveAccess } from './DeltaRollup'
import './delta-lookup.css'

type Editor = { x: Study; call: Call; project: string; updateProof: (p: Proof) => void }
export function UsedSources({
  facts,
  entries,
  edit,
  audit,
}: {
  facts: Facts
  entries?: Used[]
  audit?: ArchiveAccess
  edit?: { form: Form; change: Edit }
}) {
  const [removing, set] = useState<Role>()
  const [error, fail] = useState('')

  if (!entries?.length) return null
  const find = new Map(facts.items.map((v) => [v.ref, keyLabel(v.key)]))
  function detach(entry: Used) {
    if (!edit || !entries) return
    try {
      edit.change(removeLookup(edit.form, entries, entry))
      set(undefined)
    } catch (e) {
      fail((e as Error).message)
    }
  }
  return (
    <div className="dl-used">
      <h3>
        <Link2 size={15} />
        匹配底稿 · {entries.length} 份引用
      </h3>
      {entries.map((r) => {
        const c = r.config
        return (
          <section key={c.kind}>
            <div className="dl-row">
              <b>{labels[c.kind]}</b>
              <span>
                {r.name} {c.source.sheet && ' / ' + c.source.sheet} · {r.rows.length} 项
              </span>
              <small>{r.sha.slice(0, 12)}</small>
              {c.aggregate && audit && <Trail access={audit} plan={r} business={find} />}
              {edit && removing !== c.kind && (
                <button
                  className="link"
                  onClick={() => {
                    set(c.kind)
                    fail('')
                  }}
                >
                  <Link2Off size={14} />
                  解除引用
                </button>
              )}
            </div>
            {removing === c.kind && (
              <div className="mt-caution">
                本次会撤回从底稿新增的 {r.rows.length - r.retained.length} 个值和自动凭据。匹配前已填的{' '}
                {r.retained.length} 个同值金额保留，已保存版本不变。
                <button className="link" onClick={() => set(undefined)}>
                  取消
                </button>
                <button className="link" onClick={() => detach(r)}>
                  确认解除
                </button>
                {error && <div role="alert">{error}</div>}
              </div>
            )}
            <RuleInfo plan={r} />
            <details>
              <summary>核对原始行、单位和填报依据</summary>
              <p>
                {c.reportDay} · {c.keys.join(' / ')} · 金额列 {c.amount} · {c.unit}　{c.basis}
              </p>
              <div className="mt-scroll">
                <table className="mt-table">
                  <thead>
                    <tr>
                      {[
                        '业务键 / 核查编号',
                        '底稿行',
                        '核实币种',
                        (c.aggregate ? '原单位合计 · ' : '原值 · ') + c.unit,
                        '元值',
                        '关联方式',
                      ].map((k) => (
                        <th key={k}>{k}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {r.rows.map((row) => (
                      <tr key={row.ref}>
                        <td>
                          {find.get(row.ref)}
                          <small>{row.ref}</small>
                        </td>
                        <td>
                          <Examples row={row} />
                        </td>
                        <td>{row.currency}</td>
                        <td>{row.raw}</td>
                        <td>
                          <Net row={row} />
                        </td>
                        <td>{r.retained.includes(row.ref) ? '同值补证' : '底稿带入'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <small>SHA-256　{r.sha}</small>
            </details>
          </section>
        )
      })}
    </div>
  )
}
function Col({
  title,
  headers,
  value,
  change,
  none = '请选择列',
}: {
  title: string
  headers: string[]
  value: string
  change: (v: string) => void
  none?: string
}) {
  return (
    <label>
      {title}
      <select aria-label={title} value={value} onChange={(e) => change(e.target.value)}>
        <option value="">{none}</option>
        {headers.map((v) => (
          <option key={v}>{v}</option>
        ))}
      </select>
    </label>
  )
}

function Matches({
  facts,
  result,
  ids,
  choose,
}: {
  facts: Facts
  result: Preview
  ids: string[]
  choose: (ids: string[]) => void
}) {
  const [q, find] = useState('')
  const [filter, select] = useState('')
  const stat = result.stats
  const items = new Map(facts.items.map((v) => [v.ref, v]))
  const filtered = result.rows.filter((r) => {
    const item = items.get(r.ref)!
    if (filter === '异常' ? r.ready : filter && r.status !== filter) return false
    return [keyLabel(item.key), r.ref, item.leftAddr, item.rightAddr, r.currency, r.raw]
      .join(' ')
      .toLowerCase()
      .includes(q.toLowerCase().trim())
  })
  const count = filtered.filter((r) => r.ready)
  const invalid = result.rows.filter((r) => !r.ready).length
  return (
    <>
      <div className="dl-row">
        <b>
          {labels[result.config.kind]}　{result.name}
        </b>
        <span>
          读入 {stat.read.toLocaleString('zh-CN')} 行 · 其他键 {stat.outside} · 空键 {stat.empty} ·
          排除其他日期 {stat.filtered}
        </span>
      </div>
      <RuleInfo plan={result} />
      <div className="dl-filters">
        {[['', result.rows.length], ['异常', invalid], ...Object.entries(result.states)].map(([s, n]) => (
          <button key={s} aria-pressed={filter === s} onClick={() => select(String(s))}>
            {s || '全部'} <b>{n}</b>
          </button>
        ))}
      </div>
      <div className="dl-row">
        <label className="dl-search">
          <Search size={14} />
          <input
            placeholder="业务键、币种或核查编号"
            aria-label="搜索匹配结果"
            value={q}
            onChange={(e) => find(e.target.value)}
          />
        </label>
        <button
          className="link"
          disabled={!count.length}
          onClick={() => choose([...new Set([...ids, ...count.map((v) => v.ref)])])}
        >
          选择可带入 {count.length} 项
        </button>
        <button className="link" disabled={!ids.length} onClick={() => choose([])}>
          清空选择
        </button>
      </div>
      <div className="mt-scroll dl-table">
        <table className="mt-table">
          <thead>
            <tr>
              {[
                '选择',
                '业务键 / 核查编号',
                '匹配状态',
                '底稿行',
                '币种',
                (result.config.aggregate ? '原单位合计 · ' : '原值 · ') + result.config.unit,
                '折合元值',
                '已有元值',
              ].map((s) => (
                <th key={s}>{s}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {filtered.map((r) => {
              const item = items.get(r.ref)!
              return (
                <tr key={r.ref}>
                  <td>
                    <input
                      type="checkbox"
                      disabled={!r.ready}
                      aria-label={'带入 ' + keyLabel(item.key)}
                      checked={ids.includes(r.ref)}
                      onChange={(e) =>
                        choose(e.target.checked ? [...ids, r.ref] : ids.filter((k) => k !== r.ref))
                      }
                    />
                  </td>
                  <td>
                    <b>{keyLabel(item.key)}</b>
                    <small>{r.ref}</small>
                  </td>
                  <td className={r.ready ? 'dl-ok' : 'dl-risk'}>
                    <span>{r.status}</span>
                    {r.observed && (
                      <small>
                        {result.config.aggregate ? '核对位置' : '底稿值'}　{r.observed}
                      </small>
                    )}
                  </td>
                  <td>
                    <Examples row={r} />
                    {r.filtered > 0 && <small>已排除 {r.filtered} 行</small>}
                  </td>
                  <td>{r.currency || '—'}</td>
                  <td>{r.raw ?? '—'}</td>
                  <td>
                    <Net row={r} />
                  </td>
                  <td>{amount(r.prior || null)}</td>
                </tr>
              )
            })}
          </tbody>
        </table>
        {!filtered.length && <p>筛选范围内没有记录</p>}
      </div>
      <small>
        保留跨筛选选择。已有金额与底稿不一致时不覆盖。
        {result.config.aggregate
          ? '请确认同组的正负发生额和冲销方向。点击笔数查看样本。'
          : '重复键不自动求和。'}
        关联后锁定所选元值，另附项目材料和底稿行号。
      </small>
    </>
  )
}

export function Lookup(props: Editor) {
  const [open, set] = useState(false)
  return (
    <>
      <button
        className="secondary"
        disabled={
          !props.x.facts.run.fields.length ||
          roles.every(
            (r) => props.x.form.lookups?.[r] || (r === 'before' && props.x.facts.run.scheme !== '历史报送'),
          )
        }
        onClick={() => set(true)}
      >
        <FileSearch size={15} />
        匹配底稿
      </button>
      {open && <Dialog {...props} close={() => set(false)} />}
    </>
  )
}
function Dialog({ x, call, project, updateProof, close }: Editor & { close: () => void }) {
  const { facts, form } = x
  const { can } = useAccess()
  const free = roles.filter((k) => !form.lookups?.[k] && (k !== 'before' || facts.run.scheme === '历史报送'))
  const [config, set] = useState<Options>(() => defaults(facts, free[0]))
  const [docs, load] = useState<Material[]>([])
  const [sample, show] = useState<Sample>()
  const [busy, lock] = useState(false)
  const [error, fail] = useState('')
  const [result, preview] = useState<Preview | Combination>()
  const [multi, combine] = useState(false)
  const [amounts, choose] = useState<Picks>({})
  const [ids, select] = useState<string[]>([])
  const [ack, confirm] = useState(false)
  const fixed = !config.currency || facts.items.some((v) => !v.currency)
  useEffect(() => {
    let active = true
    void batchApi<{ items: Material[] }>(project, 'materials')
      .then((d) => {
        if (active) load((old) => [...old, ...d.items.filter((v) => !old.some((k) => k.id === v.id))])
      })
      .catch((e) => {
        if (active) fail(e.message)
      })
    return () => {
      active = false
    }
  }, [project])
  const patch = (data: Partial<Options>) => {
    set((v) => ({ ...v, ...data }))
    fail('')
  }
  const upload = (doc: Material) => load((v) => [doc, ...v.filter((k) => k.id !== doc.id)])
  async function run() {
    if (busy) return
    fail('')
    lock(true)
    try {
      const args = { ...source(x), form, config, ...(multi ? { amounts } : {}) }
      if (!result) {
        const next = await call<Preview | Combination>(multi ? 'proofSetScan' : 'proofScan', args)
        preview(next)
        select([])
        confirm(false)
      } else {
        const next = await call<{ form: Form }>(multi ? 'proofSetApply' : 'proofApply', {
          ...args,
          selection: ids,
          token: result.token,
          confirmed: ack,
          aggregateConfirmed: !!config.aggregate && ack,
        })
        const proof = await call<Proof>('preview', { ...source(x), form: next.form })
        updateProof(proof)
        close()
      }
    } catch (e) {
      fail((e as Error).message)
    } finally {
      lock(false)
    }
  }
  const headers = sample?.headers || []
  const valid =
    !!sample &&
    config.keys.every(Boolean) &&
    (multi ? bindable(amounts) : !!config.amount && readyRollup(config)) &&
    config.basis.trim().length >= 4 &&
    (!fixed || !!config.fixed.trim())
  return (
    <Overlay
      size="dl-pop"
      onClose={() => {
        if (!busy) close()
      }}
      title={
        <>
          <FileSearch size={18} />
          按业务键匹配底稿 {busy && <Spinner />}
        </>
      }
      footer={
        <>
          {error && (
            <span role="alert" className="dl-risk">
              {error}
            </span>
          )}
          {result && (
            <label className="mt-check">
              <input type="checkbox" checked={ack} onChange={(e) => confirm(e.target.checked)} />
              已核对所选 {ids.length} 项的业务键、时间、币种和单位
              {config.aggregate && '，已确认流水唯一、范围完整和冲销方向'}
              {multi && '，已核实各金额列含义及入账边界'}
            </label>
          )}
          <div className="dl-gap" />
          <button className="secondary" disabled={busy} onClick={close}>
            取消
          </button>
          {result && (
            <button
              className="secondary"
              disabled={busy}
              onClick={() => {
                preview(undefined)
                fail('')
              }}
            >
              <ArrowLeft size={14} />
              调整匹配
            </button>
          )}
          <button
            className="primary"
            disabled={busy || (result ? !ids.length || !ack : !valid)}
            onClick={run}
          >
            {result ? (
              <>
                <Check size={14} />
                带回复算 {ids.length} 项
              </>
            ) : (
              <>
                预检匹配 <ArrowRight size={14} />
              </>
            )}
          </button>
        </>
      }
    >
      <div className="dl-body">
        <div className="dl-row dl-intro">
          <b>
            {facts.run.name} · {facts.run.grain}
          </b>
          <span>
            {facts.run.date}　{facts.items.length} 个核查项
          </span>
        </div>
        {result && 'columns' in result ? (
          <BundleTable
            result={result}
            ids={ids}
            choose={(v) => {
              select(v)
              confirm(false)
            }}
          />
        ) : result ? (
          <Matches
            facts={facts}
            result={result}
            ids={ids}
            choose={(keys) => {
              select(keys)
              confirm(false)
            }}
          />
        ) : (
          <>
            <div className="dl-filters">
              {free.map((r) => (
                <button
                  key={r}
                  aria-pressed={!multi && config.kind === r}
                  onClick={() => {
                    combine(false)
                    patch({ kind: r })
                  }}
                >
                  {labels[r]}
                </button>
              ))}
              {free.length > 1 && (
                <button
                  aria-pressed={multi}
                  onClick={() => {
                    if (!multi) {
                      combine(true)
                      patch({ aggregate: undefined })
                      if (sample) choose(suggestColumns(free, sample.headers))
                    }
                  }}
                >
                  同表多列复算
                </button>
              )}
            </div>
            <MaterialSide
              pickOnly={!can('batch')}
              project={project}
              side="left"
              caption="核实底稿"
              docs={docs}
              selected={config.source}
              pick={(source) => {
                patch({ source })
                choose({})
                show(undefined)
              }}
              sample={sample}
              uploaded={upload}
              loading={lock}
              ready={(v) => {
                if (v && !sample) {
                  set((c) => propose(facts, c.kind, v))
                  choose(suggestColumns(free, v.headers))
                }
                show(v)
              }}
            />
            {sample && (
              <>
                <div className="dl-cols">
                  {facts.run.fields.map((key, i) => (
                    <Col
                      key={i}
                      title={
                        '业务键 ' +
                        (i + 1) +
                        ' · ' +
                        key.left +
                        (key.left === key.right ? '' : ' / ' + key.right)
                      }
                      headers={headers}
                      value={config.keys[i]}
                      change={(v) => patch({ keys: config.keys.map((k, idx) => (idx === i ? v : k)) })}
                    />
                  ))}
                  {!multi && (
                    <>
                      <Col
                        title="底稿金额列"
                        headers={headers}
                        value={config.amount}
                        change={(amount) => patch({ amount })}
                      />
                      <label>
                        底稿单位
                        <select value={config.unit} onChange={(e) => patch({ unit: e.target.value })}>
                          {['分', '元', '千元', '万元', '亿元'].map((u) => (
                            <option key={u}>{u}</option>
                          ))}
                        </select>
                      </label>
                    </>
                  )}
                  <Col
                    title="底稿日期列"
                    none="无日期列 · 依据另记"
                    headers={headers}
                    value={config.day}
                    change={(day) => patch({ day, onlyDay: false })}
                  />
                  <Col
                    title="底稿币种列"
                    none="无币种列 · 单币种"
                    headers={headers}
                    value={config.currency}
                    change={(currency) => patch({ currency })}
                  />
                  {fixed && (
                    <label>
                      核实币种
                      <input
                        value={config.fixed}
                        placeholder="如 CNY"
                        maxLength={20}
                        onChange={(e) => patch({ fixed: e.target.value })}
                      />
                    </label>
                  )}
                </div>
                {config.day && (
                  <label className="mt-check">
                    <input
                      type="checkbox"
                      checked={config.onlyDay}
                      onChange={(e) => patch({ onlyDay: e.target.checked })}
                    />
                    仅取报告日 {facts.run.date}。排除其他有效日期，空白和异常日期仍拦截。
                  </label>
                )}
                {multi ? (
                  <Columns
                    {...{
                      free,
                      headers,
                      picks: amounts,
                      choose: (v) => {
                        fail('')
                        choose(v)
                      },
                    }}
                  />
                ) : (
                  <RollupSetup
                    config={config}
                    headers={headers}
                    change={(aggregate) => patch({ aggregate })}
                  />
                )}
                <label>
                  核实依据
                  <input
                    aria-label="匹配依据"
                    placeholder="取数批次、日期和币种确认记录，至少 4 字"
                    value={config.basis}
                    maxLength={180}
                    onChange={(e) => patch({ basis: e.target.value })}
                  />
                </label>
              </>
            )}
            <small>
              列名建议需确认。按完整业务键逐列匹配，保留前导零。禁止使用原比对文件充当独立证据。上传材料会进入项目材料库，核对结果在保存调查时归档。
            </small>
          </>
        )}
      </div>
    </Overlay>
  )
}
