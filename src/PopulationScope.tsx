import { useEffect, useState } from 'react'
import { batchApi, type Material } from './batch'
import { qa } from './quality'
import {
  ChevronDown,
  FileCheck2,
  Filter,
  ListFilter,
  Plus,
  ScanLine,
  ShieldAlert,
  Sparkles,
  Trash2,
} from 'lucide-react'
import type { GroupFilter, Perimeter, PopulationStats } from './quality'
import './population.css'
import { RosterEditor, RosterTable } from './PopulationRoster'

type Col = { field: string; name?: string }
const pretty = (x: Col) => (x.name && x.name !== x.field ? x.field + ' · ' + x.name : x.field)
const modes = { strict: '整份核对', select: '按范围取数' }
const blank: Perimeter = { mode: 'strict', field: '', format: 'date8', asOf: '', groups: [] }
const CODE_LIMIT = 5000
const n = (v: number) => v.toLocaleString('zh-CN')
const identify = (x: Col, re: RegExp) => re.test(x.field) || (!!x.name && re.test(x.name))
const dates =
  /^(报告日|报告日期|报送时点|数据日期|数据日|统计日期|统计日|报表日|AS_?OF(_DATE)?|REPORT_?DATE|DATA_?DATE|STAT_?DATE)$/i
const org = /^(机构(号|编码|代码)|报送机构(号|代码)?|分行号|ORG_?(NO|ID|CODE)|BRANCH(_?(NO|ID|CODE))?)$/i

function Codes({
  item,
  index,
  put,
}: {
  item: GroupFilter
  index: number
  put: (x: Partial<GroupFilter>) => void
}) {
  const [text, write] = useState(item.codes.join('、'))
  const unique = new Set(item.codes).size
  useEffect(() => {
    write((current) => {
      const parsed = current
        .split(/[,，、；;\n\t]/)
        .map((s) => s.trim())
        .filter(Boolean)
      return parsed.length === item.codes.length && parsed.every((code, i) => code === item.codes[i])
        ? current
        : item.codes.join('、')
    })
  }, [item.codes])
  return (
    <div className="qp-codes">
      <label>
        范围代码
        <textarea
          aria-label={'第 ' + index + ' 组范围代码'}
          rows={2}
          maxLength={400000}
          placeholder="可粘贴 Excel 一列，例如 0001、0002"
          value={text}
          onChange={(e) => {
            const raw = e.target.value
            write(raw)
            put({
              codes: raw
                .split(/[,，、；;\n\t]/)
                .map((s) => s.trim())
                .filter(Boolean),
            })
          }}
        />
      </label>
      <small>
        {n(unique)} 个代码 · 上限 {n(CODE_LIMIT)}　
        {item.codes.length !== unique ? '含重复项，请核对' : '保留前导零，区分大小写'}
      </small>
    </div>
  )
}

type Editor = {
  project: string
  value?: Perimeter
  fields: Col[]
  fromBook?: boolean
  update: (p?: Perimeter) => void
}

function OrgImport({
  project,
  day,
  format,
  fromBook,
  take,
}: {
  project: string
  day: string
  format: Perimeter['format']
  fromBook?: boolean
  take: (codes: string[]) => void
}) {
  const [docs, list] = useState<Material[]>([])
  const [id, pick] = useState('')
  const [sheet, choose] = useState('')
  const [headers, names] = useState<string[]>([])
  const [field, column] = useState('')
  const [dateField, dateColumn] = useState('')
  const [importDay, setImportDay] = useState(day)
  const [importFormat, setImportFormat] = useState<Perimeter['format']>(format)
  const [error, fail] = useState('')
  const [note, say] = useState('')
  const [busy, wait] = useState(false)
  useEffect(() => {
    if (day) setImportDay(day)
  }, [day])
  const doc = docs.find((item) => item.id === id)
  useEffect(() => {
    batchApi<{ items: Material[] }>(project, 'materials')
      .then((data) => list(data.items.filter((item) => item.format !== 'xml')))
      .catch((e) => fail(e.message))
  }, [project])
  async function heads(next: string, nextSheet: string) {
    pick(next)
    choose(nextSheet)
    names([])
    column('')
    dateColumn('')
    fail('')
    if (!next) return
    wait(true)
    try {
      const data = await qa<{ headers: string[]; sheet: string }>(project, 'scopeHeads', {
        source: { id: next, sheet: nextSheet },
      })
      names(data.headers)
      choose(data.sheet)
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  async function load() {
    fail('')
    wait(true)
    try {
      const data = await qa<{ codes: string[]; count: number; asOf: string; name: string }>(project, 'scopeCodes', {
        source: { id, sheet },
        field,
        dateField,
        format: importFormat,
        asOf: importDay,
      })
      const bound = data.asOf || (fromBook ? '启动时的报告日' : '未指定报告日')
      take(data.codes)
      say(`已从 ${data.name} 导入 ${n(data.count)} 个代码，绑定报告日 ${bound}`)
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  return (
    <div className="qp-import">
      <strong>从机构表导入</strong>
      <small>读取本项目已上传的合成或授权机构表。按报告日筛选后去重，保留前导零。</small>
      <div className="qp-row">
        <label>
          机构表
          <select aria-label="机构表材料" value={id} onChange={(e) => void heads(e.target.value, '')}>
            <option value="">选择材料</option>
            {docs.map((item) => (
              <option key={item.id} value={item.id}>
                {item.name}
              </option>
            ))}
          </select>
        </label>
        {doc?.format === 'xlsx' && (
          <label>
            工作表
            <select
              aria-label="机构表工作表"
              value={sheet}
              onChange={(e) => void heads(id, e.target.value)}
            >
              <option value="">选择工作表</option>
              {doc.sheets.map((item) => (
                <option key={item.name} value={item.name}>
                  {item.name}
                </option>
              ))}
            </select>
          </label>
        )}
        <label>
          代码列
          <select aria-label="机构表代码列" value={field} onChange={(e) => column(e.target.value)}>
            <option value="">选择代码列</option>
            {headers.map((name) => (
              <option key={name} value={name}>
                {name}
              </option>
            ))}
          </select>
        </label>
        <label>
          报告日列
          <select aria-label="机构表报告日列" value={dateField} onChange={(e) => dateColumn(e.target.value)}>
            <option value="">不按日期筛选</option>
            {headers.map((name) => (
              <option key={name} value={name}>
                {name}
              </option>
            ))}
          </select>
        </label>
        {dateField && (
          <>
            <label>
              机构表日期格式
              <select
                aria-label="机构表日期格式"
                value={importFormat}
                onChange={(e) => setImportFormat(e.target.value as Perimeter['format'])}
              >
                <option value="date8">YYYYMMDD</option>
                <option value="date">YYYY-MM-DD</option>
              </select>
            </label>
            <label>
              导入报告日
              <input
                type="date"
                aria-label="导入报告日"
                value={importDay}
                onChange={(e) => setImportDay(e.target.value)}
              />
            </label>
          </>
        )}
        <button className="secondary" disabled={busy || !id || !field} onClick={() => void load()}>
          导入范围代码
        </button>
      </div>
      {dateField && !importDay && <small>按报告日取码前，请填写导入报告日。该日期只用于筛选机构表，不改写规则版本的执行报告日。</small>}
      {note && <small>{note}</small>}
      {error && (
        <small className="qp-risk" role="alert">
          {error}
        </small>
      )}
    </div>
  )
}

export function PopulationScope({ project, value: v, fields, fromBook, update }: Editor) {
  const rest = fields.filter(
    (x) =>
      x.field !== v?.field &&
      !v?.roster?.fields.includes(x.field) &&
      !v?.groups.some((g) => g.field === x.field),
  )
  const exactDay = rest.filter((x) => identify(x, dates))
  const exactOrg = rest.filter((x) => identify(x, org))
  function group(field = '') {
    update({ ...v!, groups: [...v!.groups, { field, codes: [], requireAll: true }] })
  }
  function change(index: number, x: Partial<GroupFilter>) {
    update({ ...v!, groups: v!.groups.map((g, i) => (i === index ? { ...g, ...x } : g)) })
  }
  const options = (k: string) => (
    <>
      {k && !fields.some((f) => f.field === k) && <option value={k}>{k} · 本材料中未找到</option>}
      {fields
        .filter((x) => x.field === k || rest.includes(x))
        .map((x) => (
          <option key={x.field} value={x.field}>
            {pretty(x)}
          </option>
        ))}
    </>
  )
  return (
    <section className="qp-box qp-input">
      <div className="qp-row">
        <ScanLine size={16} />
        <strong>送测范围核对</strong>
        <small>
          {v
            ? fromBook
              ? '随规则版本锁定'
              : '同组复测沿用初测范围'
            : '未设置时检查整份材料，不核对实际归属'}
        </small>
        <div className="qp-push" />
        <select
          aria-label="范围核对方式"
          value={v?.mode || ''}
          onChange={(e) =>
            update(
              e.target.value ? { ...(v || blank), mode: e.target.value as Perimeter['mode'] } : undefined,
            )
          }
        >
          <option value="">暂不设置</option>
          {(['strict', 'select'] as const).map((k) => (
            <option key={k} value={k}>
              {modes[k]}
            </option>
          ))}
        </select>
      </div>
      {v && (
        <>
          <p>
            {v.mode === 'strict'
              ? '全部数据行须符合以下条件，存在范围外记录时暂停。'
              : '只检查同时满足以下条件的记录。预检列出排除量和原因，人工确认后执行。'}
            日期无效、代码缺失或参检数为零时暂停。
          </p>
          {((!v.field && exactDay.length === 1) ||
            (!v.roster &&
              v.groups.length < 3 &&
              exactOrg.length === 1 &&
              !v.groups.some((g) => !g.field))) && (
            <div className="qp-row qp-suggest">
              <Sparkles size={14} />
              <span>表头候选</span>
              {!v.field && exactDay.length === 1 && (
                <button className="link" onClick={() => update({ ...v, field: exactDay[0].field })}>
                  用 {exactDay[0].field} 核对日期
                </button>
              )}
              {!v.roster &&
                v.groups.length < 3 &&
                exactOrg.length === 1 &&
                !v.groups.some((g) => !g.field) && (
                  <button className="link" onClick={() => group(exactOrg[0].field)}>
                    用 {exactOrg[0].field} 核对机构
                  </button>
                )}
            </div>
          )}
          <div className="qp-date">
            <label>
              报告日字段
              <select
                value={v.field}
                aria-label="报告日字段"
                onChange={(e) => update({ ...v, field: e.target.value, asOf: e.target.value ? v.asOf : '' })}
              >
                <option value="">不核对日期列</option>
                {options(v.field)}
              </select>
            </label>
            {v.field && (
              <>
                <label>
                  文件日期格式
                  <select
                    aria-label="文件日期格式"
                    value={v.format}
                    onChange={(e) => update({ ...v, format: e.target.value as Perimeter['format'] })}
                  >
                    <option value="date8">YYYYMMDD</option>
                    <option value="date">YYYY-MM-DD</option>
                  </select>
                </label>
                {fromBook ? (
                  <small>与每次启动规则选择的报告日逐行核对，不能使用起息日或到期日代替。</small>
                ) : (
                  <label>
                    本次报告日
                    <input
                      type="date"
                      value={v.asOf}
                      onChange={(e) => update({ ...v, asOf: e.target.value })}
                    />
                  </label>
                )}
              </>
            )}
          </div>
          {v.roster ? (
            <RosterEditor
              value={v.roster}
              columns={fields.map((x) => x.field).filter((k) => k !== v.field)}
              day={v.asOf}
              fromBook={fromBook}
              edit={(roster) => update({ ...v, roster })}
            />
          ) : (
            <>
              {v.groups.map((g, i) => (
                <div className="qp-group" key={i + '-' + g.field}>
                  <label>
                    范围字段 {i + 1}
                    <select
                      value={g.field}
                      aria-label={'范围字段 ' + (i + 1)}
                      onChange={(e) => change(i, { field: e.target.value, codes: [] })}
                    >
                      <option value="">选择机构或分类列</option>
                      {options(g.field)}
                    </select>
                  </label>
                  <Codes item={g} index={i + 1} put={(x) => change(i, x)} />
                  <OrgImport
                    project={project}
                    day={v.asOf}
                    format={v.format}
                    fromBook={fromBook}
                    take={(codes) => change(i, { codes })}
                  />
                  <label>
                    覆盖要求
                    <select
                      value={g.requireAll ? 'required' : 'allow'}
                      aria-label={'覆盖要求 ' + (i + 1)}
                      onChange={(e) => change(i, { requireAll: e.target.value === 'required' })}
                    >
                      <option value="required">每个代码都须有数据</option>
                      <option value="allow">允许个别代码无数据</option>
                    </select>
                  </label>
                  <button
                    className="link"
                    aria-label={'移除范围字段 ' + (i + 1)}
                    onClick={() => update({ ...v, groups: v.groups.filter((_, idx) => idx !== i) })}
                  >
                    <Trash2 size={15} />
                  </button>
                </div>
              ))}
              <div className="qp-row">
                <button
                  className="link"
                  disabled={!rest.length || v.groups.length >= 3 || v.groups.some((g) => !g.field)}
                  onClick={() => group()}
                >
                  <Plus size={14} />
                  增加范围字段
                </button>
                {!v.groups.length && (
                  <button
                    className="link"
                    disabled={rest.length < 2}
                    onClick={() => update({ ...v, roster: { basis: '', fields: [], entries: [] } })}
                  >
                    <Plus size={14} />
                    按应报组合核对
                  </button>
                )}
                <small>
                  {!v.groups.length && !v.field
                    ? '至少设置一项。可核对报告日、报送机构、币种等。'
                    : '最多三组，逐列覆盖。要核实机构与币种的配对，请先移除逐列条件，再按应报组合核对。'}
                </small>
              </div>
            </>
          )}
        </>
      )}
    </section>
  )
}

export function PopulationRead({ value: v, day }: { value?: Perimeter; day?: string }) {
  if (!v) return null
  return (
    <div className="qp-box qp-locked">
      <div className="qp-row">
        <Filter size={15} />
        <strong>送测范围 · {modes[v.mode]}</strong>
        {v.field && (
          <span>
            {v.field} · {v.format === 'date' ? 'YYYY-MM-DD' : 'YYYYMMDD'} · {v.asOf || day || '随执行报告日'}
          </span>
        )}
      </div>
      {v.roster && <RosterTable value={v.roster} />}
      {v.groups.map((g) => (
        <details key={g.field} open={g.codes.length <= 8}>
          <summary>
            {g.field} · {g.codes.length} 个代码 · {g.requireAll ? '须逐码覆盖' : '允许缺码'}
          </summary>
          <p>{g.codes.join('、')}</p>
        </details>
      ))}
      <small>
        {v.mode === 'strict' ? '发现范围外记录时暂停。' : '只运行范围内记录，排除明细可按行号核实。'}{' '}
        记录归属不明时暂停。
      </small>
    </div>
  )
}

function CodesSummary({ g }: { g: PopulationStats['groups'][number] }) {
  const [missing, only] = useState(false)
  const [filter, find] = useState('')
  const rows = g.counts.filter(
    (x) => (!missing || !x.rows) && x.code.toLowerCase().includes(filter.trim().toLowerCase()),
  )
  return (
    <details className="qp-coverage" open={!!g.missing.length || g.counts.length <= 6}>
      <summary>
        <b>{g.field}</b> · 覆盖 {g.counts.length - g.missing.length} / {g.counts.length}
        {g.missing.length > 0 && (
          <span className="qp-risk">
            　{g.requireAll ? '缺少必需代码' : '允许缺码'} {g.missing.length} 项
          </span>
        )}
      </summary>
      {g.counts.length > 6 && (
        <div className="qp-row">
          <input
            type="search"
            placeholder="查找代码"
            aria-label={'查找' + g.field + '代码'}
            value={filter}
            onChange={(e) => find(e.target.value)}
          />
          {g.missing.length > 0 && (
            <button className="link" onClick={() => only(!missing)}>
              <ListFilter size={14} />
              {missing ? '显示全部' : '仅缺少项'}
            </button>
          )}
        </div>
      )}
      <div className="qp-counts">
        {rows.map((x) => (
          <div key={x.code} className={!x.rows ? 'qp-absent' : ''}>
            <span>{x.code}</span>
            <b>{n(x.rows)} 行</b>
          </div>
        ))}
        {!rows.length && <small>未找到匹配代码</small>}
      </div>
    </details>
  )
}
function Samples({ v, label }: { v: PopulationStats['examples']['invalid']; label: string }) {
  if (!v.length) return null
  return (
    <details className="qp-examples" open={label === '无法判定'}>
      <summary>
        {label} · 前 {v.length} 个原行号
      </summary>
      {v.map((x) => (
        <div key={x.line}>
          <strong>第 {n(x.line)} 行</strong>
          <span>{x.reason}</span>
        </div>
      ))}
    </details>
  )
}
export function PopulationReview({
  report: r,
  value: v,
  history = false,
  returned,
}: {
  report?: PopulationStats
  value?: Perimeter
  history?: boolean
  returned?: number
}) {
  if (!r || !v) return null
  const blocked = r.blocks.length > 0
  const body = (
    <>
      <div className="qp-metrics">
        {(
          [
            ['材料总行', r.total],
            ['范围内', r.included],
            ['范围外', r.outside],
            ['无法判定', r.invalid],
          ] as const
        ).map(([key, value]) => (
          <div key={key}>
            <span>{key}</span>
            <strong className={value > 0 && key === '无法判定' ? 'qp-risk' : ''}>{n(value)}</strong>
          </div>
        ))}
      </div>
      {r.blocks.length > 0 && (
        <div className="qp-blocks" role="alert">
          {r.blocks.map((x) => (
            <b key={x}>{x}</b>
          ))}
        </div>
      )}
      {v.roster && r.roster && <RosterTable value={v.roster} report={r.roster} />}
      {r.groups.map((g) => (
        <CodesSummary g={g} key={g.field} />
      ))}
      {!!r.reasons.length && (
        <div className="qp-reasons">
          {r.reasons.map((x) => (
            <div key={x.mask}>
              <span>{x.reason}</span>
              <b>{n(x.rows)} 行</b>
            </div>
          ))}
        </div>
      )}
      <Samples v={r.examples.invalid} label="无法判定" />
      <Samples v={r.examples.outside} label="范围外" />
      <small>
        {blocked
          ? returned
            ? '此处为该次退回时的预检记录，未执行规则。重送情况在上方单独列出。'
            : '检查尚未启动，不产生通过结论或质量工单。'
          : '质量指标以参检记录为分母。每条范围外记录只计一次，不参与规则或业务键检查。'}
      </small>
    </>
  )
  const intro = (
    <>
      <span className="qp-row">
        {blocked ? <ShieldAlert size={17} /> : <FileCheck2 size={17} />}
        <strong>
          {returned
            ? '第 ' + returned + ' 次退回时的范围差异'
            : blocked
              ? '送测范围未通过'
              : history
                ? '范围核对记录'
                : '送测范围已核对'}
        </strong>
        <span>
          {modes[v.mode]}
          {v.field ? ' · ' + v.field + ' · ' + r.day : ''}
        </span>
        {history && (
          <>
            <div className="qp-push" />
            <b>
              参检 {n(r.included)} / {n(r.total)} 行　范围外 {n(r.outside)} 行
            </b>
            <ChevronDown size={15} />
          </>
        )}
      </span>
    </>
  )
  if (history)
    return (
      <details className="qp-report qp-box">
        <summary>{intro}</summary>
        <div className="qp-inside">{body}</div>
      </details>
    )
  return (
    <section className={'qp-box qp-report' + (blocked ? ' qp-problem' : '')}>
      {intro}
      {body}
    </section>
  )
}
