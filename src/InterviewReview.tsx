import { useMemo, useState, useRef, useEffect } from 'react'
import { ArrowRight, FileCheck2, ChevronLeft, ChevronRight } from 'lucide-react'
import { Overlay, Spinner } from './common'
import {
  askInterview,
  inText,
  resel,
  type Formula,
  type Impact,
  type Review,
  type Summary,
  type Item,
} from './interview'

export function FormulaList({ items }: { items?: Formula[] }) {
  const [all, show] = useState(false)
  if (!items?.length) return null
  const shown = all ? items : items.slice(0, 20)
  return (
    <div className="qa-note">
      已按显示值固化 {items.length} 个公式单元格。系统不重新计算，原公式保留在审计中。
      <ul>
        {shown.map((item) => (
          <li key={item.sheet + item.cell}>
            {item.sheet}!{item.cell}　
            {item.formula.length > 500 ? item.formula.slice(0, 500) + '…' : item.formula}　显示值{' '}
            {item.value || '（空）'}
          </li>
        ))}
      </ul>
      {items.length > 20 && (
        <button type="button" className="link" onClick={() => show(!all)}>
          {all ? '只看前 20 条' : '查看其余 ' + (items.length - 20) + ' 条'}
        </button>
      )}
    </div>
  )
}

export function Pages({ page, count, turn }: { page: number; count: number; turn: (p: number) => void }) {
  const max = Math.ceil(count / 25)
  if (max < 2) return null
  return (
    <div className="qa-line">
      <button className="secondary" aria-label="上一页" disabled={!page} onClick={() => turn(page - 1)}>
        <ChevronLeft size={15} />
      </button>
      <small>
        第 {page + 1} / {max} 页
      </small>
      <button
        className="secondary"
        aria-label="下一页"
        disabled={page + 1 >= max}
        onClick={() => turn(page + 1)}
      >
        <ChevronRight size={15} />
      </button>
    </div>
  )
}

function Scope({ s }: { s: Summary }) {
  return (
    <div className="qa-info">
      <div>
        <b>
          {s.rows} 行 · {s.cells} 个单元格
        </b>
        涉及 {s.sources} 条源字段定义
      </div>
      <div>
        <b>影响 {s.scenes} 个取数场景</b>包括同表或共用源字段的场景
      </div>
      <div>
        <b>
          可联调 {s.before} → {s.after}
        </b>
        结构预检，需另跑数据验证
      </div>
    </div>
  )
}

function Delta({
  item,
  chosen,
  readonly,
  onChange,
  inspect,
}: {
  item: Item
  chosen: boolean
  readonly: boolean
  onChange: (on: boolean) => void
  inspect?: () => void
}) {
  const ok = item.status === '可回填'
  return (
    <tr className={chosen ? 'qa-target' : ''}>
      <td>
        {readonly ? (
          <span className="qa-tag ok">已采纳</span>
        ) : ok ? (
          <label className="qa-consent">
            <input
              type="checkbox"
              aria-label={'采纳 ' + item.subject}
              checked={chosen}
              onChange={(e) => onChange(e.target.checked)}
            />
            可回填
          </label>
        ) : (
          <span
            className={
              'qa-tag ' + (item.status === '并发冲突' ? 'bad' : item.status === '已一致' ? 'ok' : 'watch')
            }
          >
            {item.status}
          </span>
        )}
      </td>
      <td>
        <b>{item.subject}</b>
        <div>
          {inspect && item.row > 0 ? (
            <button className="link" onClick={inspect}>
              {item.sheet} · 第 {item.row} 行
            </button>
          ) : (
            <small>
              {item.label}
              {item.row > 0 ? ' · 原第 ' + item.row + ' 行' : ''}
            </small>
          )}
        </div>
        {item.hint && <small>{item.hint}</small>}
        {item.reason && <p>{item.reason}</p>}
      </td>
      <td>
        {item.changes.length ? (
          item.changes.map((c) => (
            <div key={c.field} className="iv-values">
              <small>{c.field}</small>
              <span>{c.before || '—'}</span>
              <span className={c.current !== c.before ? 'iv-diff' : ''}>
                {c.current === null ? '行已删除' : c.current || '—'}
              </span>
              {item.held?.includes(c.field) ? (
                <small>冲突列，保持现值</small>
              ) : (
                <b>{c.after || '【清空】'}</b>
              )}
            </div>
          ))
        ) : (
          <small>未推断取值，保留项目原文。</small>
        )}
      </td>
    </tr>
  )
}

export function InterviewReview({
  project,
  actor,
  data,
  close,
  done,
  inspect,
}: {
  project: string
  actor: string
  data: Review
  close: () => void
  done: (v: number) => void
  inspect: (sheet: string, row: number) => void
}) {
  const saved = 'entry' in data
  const entry = saved ? data.entry : null
  const plan = saved ? null : data.preview
  const { items, source } = saved ? data.accepted : data.preview
  const formulas = saved ? data.accepted.formulas : data.preview.formulas
  const from = saved ? data.accepted.from : data.preview.version
  const [chosen, choose] = useState(new Set<string>())
  const [impact, show] = useState<Impact>()
  const proof = useRef<HTMLInputElement>(null)
  useEffect(() => {
    if (impact) proof.current?.focus()
  }, [impact])
  const [confirmed, agree] = useState(false)
  const [risk, accept] = useState(false)
  const [filter, status] = useState('全部')
  const [search, find] = useState('')
  const [note, why] = useState('')
  const [page, turn] = useState(0)
  const [error, fail] = useState('')
  const [busy, wait] = useState(false)
  const counts = useMemo(
    () =>
      items.reduce<Record<string, number>>((p, i) => {
        p[i.status] = (p[i.status] || 0) + 1
        return p
      }, {}),
    [items],
  )
  const shown = useMemo(
    () =>
      items.filter(
        (i) =>
          (filter === '全部' || i.status === filter) &&
          inText(
            search,
            i.subject,
            i.sheet,
            i.hint || '',
            i.reason,
            ...i.changes.flatMap((v) => [v.field, v.current || '', v.after]),
          ),
      ),
    [items, filter, search],
  )
  const usable = shown.filter((i) => i.status === '可回填').map((i) => i.id)
  const all = !!usable.length && usable.every((x) => chosen.has(x))
  const risks = impact?.summary.regressions || []
  function toggle(ids: string[], on: boolean) {
    choose(resel(chosen, ids, on))
    show(undefined)
    agree(false)
    accept(false)
    fail('')
  }
  async function submit() {
    if (busy || saved || !chosen.size) return
    const inputs = { ...data.params, selected: [...chosen], token: data.preview.token, actor }
    wait(true)
    fail('')
    try {
      if (!impact) show(await askInterview<Impact>(project, 'impact', inputs))
      else {
        const r = await askInterview<{ version: number }>(project, 'apply', {
          ...inputs,
          note,
          stamp: impact.stamp,
          confirmed,
          acceptImpact: risk,
        })
        done(r.version)
      }
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  return (
    <Overlay
      title={entry?.title || plan?.title}
      size="qa-wizard"
      onClose={() => !busy && close()}
      footer={
        <>
          <button className="secondary" disabled={busy} onClick={close}>
            {saved ? '关闭记录' : '取消'}
          </button>
          {!saved && !!plan?.eligible && (
            <button
              className="primary"
              disabled={
                busy ||
                !chosen.size ||
                (!!impact && (!note.trim() || !confirmed || (!!risks.length && !risk)))
              }
              onClick={submit}
            >
              {busy ? <Spinner /> : impact ? <FileCheck2 size={16} /> : <ArrowRight size={16} />}
              {impact ? '确认并保存 V' + (from + 1) : '预检所选 ' + chosen.size + ' 行'}
            </button>
          )}
        </>
      }
    >
      <div className="qa qa-stack iv-review">
        {entry ? (
          <>
            <div>
              <h2>
                V{from} → V{entry.version} · {entry.actor}
              </h2>
              <p>{entry.note}</p>
            </div>
            <Scope s={entry.summary} />
          </>
        ) : (
          <div className="qa-bar">
            <div>
              <h2>逐行审核 · 项目现版 V{from}</h2>
              <p>
                {source
                  ? '仅补空缺。核实中文含义、系统及来源后再采纳。'
                  : '空白保留现值。同一行不同列的并发修改按列合并；同一列冲突仍不覆盖现版。'}
              </p>
            </div>
            <span className="qa-tag hold">
              {plan?.eligible} 行可回填 · 已选 {chosen.size} 行
            </span>
          </div>
        )}
        <FormulaList items={formulas} />
        {source && (
          <div className="qa-note">
            {source.system} V{source.version}　
            {Object.entries(source.skipped || {})
              .map(([k, v]) => k + ' ' + v)
              .join(' · ')}
            <details>
              <summary>查看字典指纹</summary>
              <code>SHA-256　{source.digest}</code>
            </details>
          </div>
        )}
        {items.length ? (
          <>
            <div className="qa-bar">
              <div className="qa-line iv-filters">
                <input
                  aria-label="搜索回填"
                  placeholder="查找场景、字段、答复"
                  value={search}
                  onChange={(e) => {
                    find(e.target.value)
                    turn(0)
                  }}
                />
                {!saved && (
                  <select
                    aria-label="回填状态"
                    value={filter}
                    onChange={(e) => {
                      status(e.target.value)
                      turn(0)
                    }}
                  >
                    <option value="全部">全部状态 · {items.length}</option>
                    {Object.entries(counts).map(([k, n]) => (
                      <option value={k} key={k}>
                        {k} · {n}
                      </option>
                    ))}
                  </select>
                )}
              </div>
              <Pages page={page} turn={turn} count={shown.length} />
            </div>
            {!saved && !!plan?.eligible && (
              <div className="qa-bar">
                <label className="qa-consent">
                  <input
                    type="checkbox"
                    checked={all}
                    disabled={busy || !usable.length}
                    onChange={(e) => toggle(usable, e.target.checked)}
                  />
                  选择筛选结果中可回填的 {usable.length} 行（含其他页）
                </label>
                <button
                  className="link"
                  disabled={!chosen.size || busy}
                  onClick={() => toggle([...chosen], false)}
                >
                  清空选择
                </button>
              </div>
            )}
            <fieldset className="iv-field" disabled={busy}>
              <div className="qa-scroll iv-delta" key={page + filter + search}>
                <table>
                  <thead>
                    <tr>
                      <th>处理</th>
                      <th>对象与依据</th>
                      <th>
                        <div className="iv-values">
                          <span>字段</span>
                          <span>{source ? '匹配前' : '发出时'}</span>
                          <span>项目 V{from}</span>
                          <span>{source ? '建议值' : '答复'}</span>
                        </div>
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {shown.slice(page * 25, page * 25 + 25).map((i) => (
                      <Delta
                        key={i.id}
                        item={i}
                        readonly={saved}
                        chosen={chosen.has(i.id)}
                        onChange={(on) => toggle([i.id], on)}
                        inspect={
                          saved
                            ? undefined
                            : () => {
                                close()
                                inspect(i.sheet, i.row)
                              }
                        }
                      />
                    ))}
                  </tbody>
                </table>
                {!shown.length && <div className="qa-nothing">没有符合筛选条件的行</div>}
              </div>
            </fieldset>
          </>
        ) : (
          <div className="qa-nothing">
            {source ? '所选字典中没有可补录的字段。' : '未发现新答复，请确认回传的工作表和填写内容。'}
          </div>
        )}
        {impact && (
          <>
            <Scope s={impact.summary} />
            {risks.length > 0 && (
              <label className="qa-consent qa-warn">
                <input type="checkbox" checked={risk} onChange={(e) => accept(e.target.checked)} />
                确认以下场景需要重新修正后才能联调　{risks.join('、')}
              </label>
            )}
            <label>
              采纳依据
              <input
                ref={proof}
                value={note}
                maxLength={500}
                onChange={(e) => why(e.target.value)}
                placeholder="填写答复部门、确认单号或数据字典核验结论"
              />
            </label>
            <label className="qa-consent">
              <input type="checkbox" checked={confirmed} onChange={(e) => agree(e.target.checked)} />
              已核实全部 {chosen.size} 行及影响范围，同意归档新版本，保留原工作簿。
            </label>
          </>
        )}
        {error && (
          <div className="qa-warn" role="alert">
            {error}
          </div>
        )}
      </div>
    </Overlay>
  )
}
