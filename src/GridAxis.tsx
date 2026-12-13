import { useState } from 'react'
import { ArrowRight, ArrowLeft, FileSpreadsheet, Layers, Search } from 'lucide-react'
import { Overlay, Spinner } from './common'
import { useAccess } from './Access'
import { amount, count, batchApi } from './batch'
import { colLabel, download, type OriginProps, type Source, type Result } from './grid-breakdown'
import {
  blank,
  complete,
  codeTarget,
  downloadAxis,
  type Inspection,
  type Query,
  type Choice,
  type Outcome,
  type Group,
} from './grid-axis'
import ResultTable from './GridResults'
import Contributions from './GridContributions'
import { SaveFormula, Prior, type Comparison } from './GridHistory'
import './grid-axis.css'

type Props = Pick<OriginProps, 'project' | 'investigate' | 'row'> & {
  base: Query
  source: Source
  close: () => void
}
const PAGE = 20
type Drill = { result: Result; args: Query; target: Group }
export default function GridAxis({ project, row, investigate, base, source, close }: Props) {
  const { can } = useAccess()
  const choices = source.columns.filter((c) => !c.currency && ![base.org, base.currency].includes(c.id))
  const [field, setField] = useState(
    choices.find((c) => base.filters.some((f) => f.id === c.id))?.id ||
      choices.find((c) => c.id[0] === 'g')?.id ||
      '',
  )
  const [note, setNote] = useState('')
  const [view, setView] = useState<Inspection>()
  const [picks, select] = useState<Choice[]>([])
  const [used, reference] = useState<Comparison>()
  const [out, setOut] = useState<Outcome>()
  const [drilled, see] = useState<Drill>()
  const [filter, choose] = useState(false)
  const [term, find] = useState('')
  const [page, jump] = useState(0)
  const [confirmed, sign] = useState(false)
  const [error, warn] = useState('')
  const [busy, lock] = useState('')
  const axis = choices.find((c) => c.id === field)
  const common = base.filters.filter((x) => x.id !== field)
  const parameters = { ...base, filters: common, axis: field, note }
  const args = {
    ...parameters,
    confirmed,
    stamp: view?.stamp,
    assign: view?.codes.map((r, i) => ({ value: r.value, code: picks[i].code, reason: picks[i].reason })),
  }
  const left = picks.filter((i) => !complete(i)).length
  const unknown = view?.sides.some((s) => s.unknown > 0)
  const targets = view?.targets.filter((t) => !t.hold) || []
  const items =
    view?.codes
      .map((r, i) => ({ r, i }))
      .filter(({ r, i }) => (!filter || !complete(picks[i])) && r.value.includes(term.trim())) || []
  const offset = Math.max(0, Math.min(Math.ceil(items.length / PAGE) - 1, page)) * PAGE
  const safe = () => {
    if (!busy) close()
  }
  async function execute(msg: string, fn: () => Promise<void>) {
    if (busy) return
    lock(msg)
    warn('')
    try {
      await fn()
    } catch (e) {
      warn((e as Error).message)
    } finally {
      lock('')
    }
  }
  async function read() {
    const v = await batchApi<Inspection>(project, 'gridAxis', parameters)
    setView(v)
    reference(undefined)
    select(v.codes.map(() => blank()))
    sign(false)
    jump(0)
    choose(false)
    find('')
  }
  function mark(i: number, value: Choice) {
    select(picks.map((p, n) => (i === n ? value : p)))
    if (used?.inherited?.includes(i)) reference({ ...used, inherited: used.inherited.filter((n) => n !== i) })
    sign(false)
  }
  function back() {
    warn('')
    sign(false)
    if (drilled) see(undefined)
    else if (out) setOut(undefined)
    else if (view) setView(undefined)
    else close()
  }
  async function drill(c: Group) {
    const ref = { ...parameters, k: c.k, filters: [...common, { id: field, values: c.values }] }
    const res = await batchApi<Result>(project, 'gridExplain', ref)
    if (
      c.net !== null &&
      (c.net !== res.net || c.initialGap !== res.initialGap || c.priorGap !== res.priorGap)
    )
      throw Error('逐键复算与本列的金额不一致，请重新核对范围')
    see({ result: res, args: ref, target: c })
  }
  return (
    <Overlay
      size="gi-modal ga-modal"
      title={
        <>
          <Layers size={19} />
          同列分项复算
          <small>
            {row.key[1]} · 列 {row.key[3]} · {row.key[0]} · {row.key[4]}
          </small>
        </>
      }
      onClose={safe}
      footer={
        <>
          {error && (
            <div className="gi-error" role="alert">
              {error}
            </div>
          )}
          {busy ? (
            <span>
              <Spinner /> {busy}
            </span>
          ) : view && !out ? (
            <label className="ga-check">
              <input
                type="checkbox"
                checked={confirmed}
                disabled={!!left || unknown}
                onChange={(e) => sign(e.target.checked)}
              />
              已核对口径、排除项和分项互斥性
            </label>
          ) : (
            <small>{out ? '项目内部 · 未改变原表或问题状态' : '以同一个分类字段对应本列多个报表行'}</small>
          )}
          <button disabled={!!busy} className="secondary" onClick={back}>
            <ArrowLeft size={14} />
            {drilled ? '回到本列' : out ? '调整归类' : view ? '修改条件' : '返回单格'}
          </button>
          {drilled ? (
            can('internal') && (
              <button
                className="primary"
                disabled={!!busy}
                onClick={() =>
                  execute('生成逐笔底稿', () => download(project, drilled.args, drilled.result.token))
                }
              >
                导出内部底稿
              </button>
            )
          ) : out ? (
            can('internal') && (
              <button
                className="primary"
                disabled={!!busy}
                onClick={() =>
                  execute('重核后生成分项工作簿', () =>
                    downloadAxis(project, { ...args, confirmed: true }, out.token),
                  )
                }
              >
                <FileSpreadsheet size={15} />
                导出分项底稿
              </button>
            )
          ) : view ? (
            <button
              className="primary"
              disabled={!!busy || !!left || !!unknown || !confirmed || !picks.some((p) => p.code)}
              onClick={() =>
                execute('核实本列全部项目', async () =>
                  setOut(await batchApi<Outcome>(project, 'gridAxisRun', args)),
                )
              }
            >
              复算 {new Set(picks.map((c) => c.code).filter(Boolean)).size} 个分项
            </button>
          ) : (
            <button
              className="primary"
              disabled={
                !!busy ||
                !axis ||
                note.trim().length < 8 ||
                common.length > 7 ||
                common.some((c) => !c.id || !c.values.length)
              }
              onClick={() => execute('检查报表列和明细原值', read)}
            >
              读取两侧分类 <ArrowRight size={15} />
            </button>
          )}
        </>
      }
    >
      <header className="gi-title">
        <div>
          <b>{drilled ? codeTarget(drilled.target) : source.name + ' · V' + source.revision}</b>
          <small>
            {axis ? colLabel(axis) : '选择分类字段'}　{view?.cell.date}　{view?.plan.note}
          </small>
        </div>
        {view && (
          <span>
            {view.sides.map((v, i) => (
              <small key={i}>
                {i ? '基准' : '本次'}　归类 {count(v.included)}　范围外 {count(v.excluded)}　待核{' '}
                {count(v.unknown)}
              </small>
            ))}
          </span>
        )}
      </header>
      {drilled ? (
        <Contributions
          result={drilled.result}
          investigate={
            investigate
              ? (ref) => {
                  close()
                  investigate(ref)
                }
              : undefined
          }
        />
      ) : out ? (
        <fieldset disabled={!!busy} className="gh-field">
          {view && <SaveFormula {...{ project, args, execute, view, out }} match={used} />}
          <ResultTable out={out} drill={(c) => execute('核对原格并逐笔复算', () => drill(c))} />
        </fieldset>
      ) : view ? (
        <fieldset className="gh-field" disabled={!!busy}>
          <Prior
            {...{ project, args, execute, view, picks, used }}
            refill={(v) => {
              select(v)
              sign(false)
            }}
            apply={reference}
          />
          {unknown && (
            <div className="gi-warning">
              存在无法确定范围或分类的记录。请先核对机构、币种和分类值，补全明细后重新核对。
            </div>
          )}
          <div className="ga-filter">
            <b>
              分类原值 {picks.length} · 待定 {left}
            </b>
            <button
              className="link"
              disabled={!!used || !view.codes.some((r, i) => r.proposed && !picks[i].code && !picks[i].skip)}
              onClick={() => {
                select(picks.map((x, i) => (x.skip || x.code ? x : { ...x, code: view.codes[i].proposed })))
                sign(false)
              }}
            >
              填入未定项的唯一候选
            </button>
            <label>
              <Search size={14} />
              <input
                type="search"
                aria-label="检索分类原值"
                placeholder="查分类原值"
                value={term}
                onChange={(e) => {
                  find(e.target.value)
                  jump(0)
                }}
              />
            </label>
            <label>
              <input
                type="checkbox"
                checked={filter}
                onChange={(e) => {
                  choose(e.target.checked)
                  jump(0)
                }}
              />
              只看待定
            </label>
          </div>
          <div className="ga-wrap">
            <table>
              <thead>
                <tr>
                  <th>分类原值</th>
                  <th>本次金额与行数</th>
                  <th>基准金额与行数</th>
                  <th>名称或编码候选</th>
                  <th>归入报表行</th>
                </tr>
              </thead>
              <tbody>
                {items.slice(offset, offset + PAGE).map(({ r, i }) => {
                  const pick = picks[i]
                  return (
                    <tr key={r.value}>
                      <td>
                        <b>{r.value}</b>
                      </td>
                      {r.counts.map((n, j) => (
                        <td key={j}>
                          {amount(r.amounts[j])}
                          <small>
                            {count(n)} 行 {r.blocked[j] ? ' · 待核 ' + r.blocked[j] : ''}
                          </small>
                        </td>
                      ))}
                      <td>
                        {r.proposed && <b>{r.proposed}</b>}
                        <small>{r.hint}</small>
                        {used && (
                          <small className={used.items[i].usable ? 'ga-ok' : 'ga-attn'}>
                            {used.items[i].state} {used.items[i].code}
                          </small>
                        )}
                      </td>
                      <td>
                        <select
                          aria-label={'归入行码 ' + r.value}
                          value={pick.skip ? 'skip' : pick.code ? 'r' + pick.code : ''}
                          onChange={(e) => {
                            const x = e.target.value
                            mark(i, {
                              ...blank(),
                              code: x.startsWith('r') ? x.slice(1) : '',
                              skip: x === 'skip',
                            })
                          }}
                        >
                          <option value="">指定行码</option>
                          {targets.map((t) => (
                            <option key={t.k} value={'r' + t.code}>
                              {codeTarget(t)}
                            </option>
                          ))}
                          <option value="skip">说明原因并排除</option>
                        </select>
                        {pick.skip && (
                          <input
                            aria-label={'排除原因 ' + r.value}
                            placeholder="逐项说明排除原因"
                            maxLength={200}
                            value={pick.reason}
                            onChange={(e) => mark(i, { ...pick, reason: e.target.value })}
                          />
                        )}
                      </td>
                    </tr>
                  )
                })}
                {!items.length && (
                  <tr>
                    <td colSpan={5}>当前没有匹配的分类原值</td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
          {items.length > PAGE && (
            <div className="ga-filter">
              <button className="link" disabled={!offset} onClick={() => jump(offset / PAGE - 1)}>
                上一页
              </button>
              {offset + 1} – {Math.min(offset + PAGE, items.length)} / {items.length}
              <button
                className="link"
                disabled={offset + PAGE >= items.length}
                onClick={() => jump(offset / PAGE + 1)}
              >
                下一页
              </button>
            </div>
          )}
          <p className="ga-note">
            一个原值只能指定一行，同一行可以接收多个原值。合计、交叉口径及金额不全的行需另核。建议仅依据名称或行码，核实业务范围后再确认。
          </p>
        </fieldset>
      ) : (
        <fieldset className="gi-form" disabled={!!busy}>
          <div className="gi-caption">
            <b>按明细分类，对应同一报表列的分项</b>
          </div>
          <label>
            用来归类的明细字段
            <select value={field} onChange={(e) => setField(e.target.value)}>
              <option value="">选择贷款类别、科目或业务分类</option>
              {choices.map((c) => (
                <option key={c.id} value={c.id}>
                  {colLabel(c)}
                </option>
              ))}
            </select>
          </label>
          <div className="gi-none">
            沿用机构与币种条件。所选分类字段将读取全部原值，原有该字段的单格筛选不再生效。
            <br />
            其余公共筛选　
            {common
              .map((v) => {
                const c = source.columns.find((c) => c.id === v.id)
                return (c ? colLabel(c) : '未指定') + ' = ' + v.values.join('、')
              })
              .join(' · ') || '无'}
          </div>
          <label>
            分项口径与依据
            <input
              placeholder="核对期间、币种、取数依据，以及各分项互不重叠的业务定义"
              maxLength={500}
              value={note}
              onChange={(e) => setNote(e.target.value)}
            />
          </label>
          <small>
            适用于明细按单个字段互斥分类的报表。公共条件至多 7
            列。合计、重叠行或不同加工逻辑，请回到单格分别核算。
          </small>
        </fieldset>
      )}
    </Overlay>
  )
}
