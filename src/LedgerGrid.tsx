import { useMemo, useState } from 'react'
import { Check, ClipboardPaste, FileDown, FileUp, ListFilter, Plus, Search, Trash2 } from 'lucide-react'
import { Overlay } from './common'
import { Pager } from './BatchRecords'
import { useAccess } from './Access'
import { toFile } from './meeting'
import {
  empty,
  source,
  workbook,
  bad,
  enumerate,
  type Draft,
  type Row,
  type Proof,
  type Changes,
  type Call,
  type Act,
  type Edit,
  type Finding,
  type Packet,
} from './ledgers'

export function Mark({ value }: { value: string }) {
  const c =
    bad.includes(value) || value === '已退回' || value === '已到期'
      ? 'negative'
      : ['待复核', '待补录', '草稿'].includes(value)
        ? 'caution'
        : ['已发布', '已入账一致'].includes(value)
          ? 'positive'
          : ''
  return <span className={'lg-bit ' + c}>{value}</span>
}
export function Totals({ proof: p }: { proof: Proof }) {
  return (
    <>
      <div className="mt-card lg-kpi">
        {[
          ['系统快照', p.stats?.rows ?? '未加载'],
          ['台账笔数', p.rows],
          ['已入账跳过', p.counts['已入账一致'] || 0],
          [p.stats ? '需补录' : '独立登记', p.add],
          ['待核实', p.blocked],
          ['预计输出', p.output],
        ].map(([k, n], i) => (
          <div key={k} className={i === 4 && n ? 'negative' : i === 3 ? 'positive' : ''}>
            <small>{k}</small>
            <strong>{n.toLocaleString()}</strong>
          </div>
        ))}
      </div>
      {p.stats && !!(p.stats.invalid || p.stats.duplicates) && (
        <div className="mt-alert">
          <b>
            系统明细中有 {p.stats.invalid} 条键或日期异常，{p.stats.duplicates} 条重复记录
          </b>
          <p>{p.stats.examples.join(' / ')}</p>
        </div>
      )}
      {p.missing.length > 0 && (
        <p className="mt-alert" role="alert">
          {p.missing.join(' · ')}
        </p>
      )}
      {p.alerts.length > 0 && <p className="mt-caution">{p.alerts.join(' · ')}</p>}
    </>
  )
}

function Compare({ v }: { v: Finding }) {
  return (
    <div className="lg-inspect">
      <div className="mt-subhead">
        <div>
          <Mark value={v.state} />
          <b>
            第 {v.line} 笔 · {v.key.join(' / ')}
          </b>
        </div>
        <small>{v.system.length ? '系统行 ' + v.system.join('、') : '未匹配系统行'}</small>
      </div>
      {v.issues.map((x, i) => (
        <p className="lg-issue" key={i}>
          {x}
        </p>
      ))}
      {!!v.differences.length && (
        <div className="mt-scroll">
          <table className="mt-table">
            <thead>
              <tr>
                <th>冲突字段</th>
                <th>系统原值 · 最多 1,024 字</th>
                <th>台账填写值</th>
              </tr>
            </thead>
            <tbody>
              {v.differences.map((x) => (
                <tr key={x.field}>
                  <td>{x.field}</td>
                  <td>{x.system || '（空）'}</td>
                  <td className="lg-issue">{x.value || '（空）'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}

export function Delta({ rows, changes }: { rows: Row[]; changes: Changes }) {
  const [page, turn] = useState(1)
  const { items, fields } = changes
  const size = 20,
    pages = Math.max(1, Math.ceil(items.length / size)),
    n = Math.min(page, pages)
  return (
    <div className="lg-diff">
      {fields?.map((c) => (
        <p key={c.field}>
          {
            (
              {
                name: '名称',
                expires: '停止使用日',
                owner: '责任岗位',
                scope: '覆盖范围',
                exit: '退出机制',
                purpose: '补录事由',
              } as Record<string, string>
            )[c.field]
          }
          　{c.old || '（空）'} → {c.value || '（空）'}
        </p>
      ))}
      {items.slice((n - 1) * size, n * size).map((x) => (
        <div key={x.id}>
          <strong>
            第 {x.line} 笔 · {x.kind}
          </strong>
          {x.changes.length ? (
            x.changes.map((c) => (
              <p key={c.field}>
                {c.field}　{c.old || '（空）'} → {c.value || '（空）'}
              </p>
            ))
          ) : (
            <p>
              {[
                ...rows[x.line - 1].values,
                rows[x.line - 1].receipt,
                rows[x.line - 1].note,
                rows[x.line - 1].stop,
              ]
                .map((s) => s || '—')
                .join(' / ')}
            </p>
          )}
        </div>
      ))}
      {!items.length && !fields?.length && <small>没有记录变化</small>}
      {pages > 1 && <Pager page={n} pages={pages} go={turn} />}
    </div>
  )
}

type Editor = { d: Draft; edit: Edit; call: Call; project: string; act: Act }
type Returned = { rows: Row[]; changes: Changes }
function Paste({ d, close, add }: { d: Draft; close: () => void; add: (v: Returned) => void }) {
  const [text, write] = useState('')
  const names = [...d.form.columns.map((c) => c.field), '原始凭据', '核实说明']
  const parsed = useMemo(() => {
    const items: Row[] = []
    let error = ''
    if (text)
      for (const [n, line] of text.replace(/\r\n?/g, '\n').split('\n').entries()) {
        if (!line.trim()) continue
        const cells = line.split('\t')
        if (cells.length !== names.length && cells.length !== names.length - 1) {
          error = '第 ' + (n + 1) + ' 行列数不一致。按字段顺序粘贴，末尾加原始凭据，核实说明可省略。'
          break
        }
        if (d.rows.length + items.length >= 5000) {
          error = '超过一期 5,000 笔上限'
          break
        }
        if (cells.some((x) => x.length > 1024 || x.startsWith('=') || x === '【清空】')) {
          error = '第 ' + (n + 1) + ' 行含公式、保留标记或过长单元格'
          break
        }
        const c = d.form.columns.length
        items.push({ ...empty(c), values: cells.slice(0, c), receipt: cells[c], note: cells[c + 1] || '' })
      }
    return { items, error }
  }, [d, text])
  return (
    <Overlay
      title="从 Excel 粘贴新增行"
      onClose={close}
      size="wide"
      footer={
        <>
          <button className="secondary" onClick={close}>
            取消
          </button>
          <button
            className="primary"
            disabled={!!parsed.error || !parsed.items.length}
            onClick={() =>
              add({
                rows: [...d.rows, ...parsed.items],
                changes: {
                  counts: { 新增: parsed.items.length },
                  items: parsed.items.map((r, i) => ({
                    id: r.id,
                    line: d.rows.length + i + 1,
                    kind: '新增',
                    changes: [],
                  })),
                },
              })
            }
          >
            查看 {parsed.items.length} 条新增
          </button>
        </>
      }
    >
      <div className="mt-work lg-paste">
        <p>按以下顺序粘贴数据，不含表头。每行一笔，用制表符分隔，最后的核实说明可省略。</p>
        <b>{names.join('　/　')}</b>
        <textarea
          aria-label="粘贴新增台账行"
          autoFocus
          rows={11}
          value={text}
          maxLength={4000000}
          onChange={(e) => write(e.target.value)}
        />
        {parsed.error && (
          <p role="alert" className="mt-alert">
            {parsed.error}
          </p>
        )}
      </div>
    </Overlay>
  )
}

function Tools({ setup, reset }: { setup: Editor; reset: () => void }) {
  const { can } = useAccess()
  const { d, call, act, edit, project } = setup
  const [returned, receive] = useState<Returned>(),
    [paste, show] = useState(false)
  const add = (rows: Row[]) => {
    reset()
    edit({ rows })
  }
  return (
    <div className="mt-opts">
      {can('internal') && (
        <button className="secondary" onClick={() => act(() => workbook(project, 'template', source(d)))}>
          <FileDown size={14} />
          回填模板
        </button>
      )}
      <label className="mt-file">
        <FileUp size={14} />
        回收 Excel
        <input
          type="file"
          hidden
          aria-label="导入台账回填表"
          accept=".xlsx"
          onChange={(e) => {
            const file = e.target.files?.[0]
            e.target.value = ''
            if (file)
              act(async () =>
                receive(await call<Returned>('import', { ...source(d), data: (await toFile(file)).encoded })),
              )
          }}
        />
      </label>
      <button className="secondary" onClick={() => show(true)} disabled={d.rows.length >= 5000}>
        <ClipboardPaste size={14} />
        批量粘贴
      </button>
      <button
        className="secondary"
        onClick={() => add([...d.rows, empty(d.form.columns.length)])}
        disabled={d.rows.length >= 5000}
      >
        <Plus size={14} />
        增加一笔
      </button>
      {paste && (
        <Paste
          d={d}
          close={() => show(false)}
          add={(r) => {
            show(false)
            receive(r)
          }}
        />
      )}
      {returned && (
        <Overlay
          title="回收变更核查"
          onClose={() => receive(undefined)}
          size="wide"
          footer={
            <>
              <button className="secondary" onClick={() => receive(undefined)}>
                取消
              </button>
              <button
                className="primary"
                disabled={!returned.changes.items.length}
                onClick={() => {
                  add(returned.rows)
                  receive(undefined)
                }}
              >
                <Check size={14} />
                采用 {returned.changes.items.length} 笔变更
              </button>
            </>
          }
        >
          <div className="mt-work lg-paste">
            <h3>{enumerate(returned.changes.counts) || '内容未变化'}</h3>
            <p>采用后仅更新当前编辑内容。请继续核实单据并运行查重。</p>
            <Delta rows={returned.rows} changes={returned.changes} />
          </div>
        </Overlay>
      )}
    </div>
  )
}

export function Grid({ value, setup }: { value: Packet | Draft; setup?: Editor }) {
  const { form, rows, proof } = value
  const cols = form.columns
  const [q, find] = useState(''),
    [page, turn] = useState(1),
    [status, filter] = useState(''),
    [pinned, pin] = useState('')
  const byId = useMemo(() => new Map(setup?.d.stored.map((x) => [x.id, x])), [setup?.d.stored])
  const size = 20
  const scope = proof ? status : ''
  const indexes = useMemo(() => {
    const search = q.trim().toLowerCase()
    return rows.flatMap((v, i) => {
      const result = proof?.items[i].state
      if (scope && !(scope === '待核实' ? bad.includes(result || '') : scope === result)) return []
      if (search && ![...v.values, v.receipt, v.note, v.stop].some((x) => x.toLowerCase().includes(search)))
        return []
      return [i]
    })
  }, [q, scope, rows, proof])
  const pages = Math.max(1, Math.ceil(indexes.length / size)),
    n = Math.min(pages, page)
  const visible = indexes.slice((n - 1) * size, n * size)
  const chosen =
    visible.map((i) => proof?.items[i]).find((v) => v?.id === pinned) ??
    visible.map((i) => proof?.items[i]).find((v) => v && bad.includes(v.state))
  function reset() {
    find('')
    turn(10000)
    filter('')
    pin('')
  }
  const edit = (i: number, r: Partial<Row>) => {
    if (scope || q) {
      turn(Math.floor(i / size) + 1)
      filter('')
      find('')
    }
    setup?.edit({ rows: rows.map((v, k) => (i === k ? { ...v, ...r } : v)) })
  }
  return (
    <div className="mt-card">
      <header className="mt-card-head">
        <h2>
          {setup ? '逐笔登记' : '核对明细'} · {rows.length} 笔
        </h2>
        {setup && <Tools setup={setup} reset={reset} />}
      </header>
      <div className="mt-subhead">
        <div className="lg-filters">
          <label className="mt-search">
            <Search size={14} />
            <input
              type="search"
              placeholder="查业务键、凭据或取值"
              maxLength={120}
              value={q}
              onChange={(e) => {
                find(e.target.value)
                turn(1)
              }}
            />
          </label>
          {proof && (
            <>
              <ListFilter size={15} />
              <select
                aria-label="核对结果筛选"
                value={scope}
                onChange={(e) => {
                  filter(e.target.value)
                  turn(1)
                  pin('')
                }}
              >
                <option value="">全部状态</option>
                {!!proof.blocked && <option value="待核实">待核实 · {proof.blocked}</option>}
                {Object.entries(proof.counts).map(([k, count]) => (
                  <option key={k} value={k}>
                    {k} · {count}
                  </option>
                ))}
              </select>
            </>
          )}
        </div>
        <small>
          {setup ? '星号为必填。要移除已保存行，请填写停用原因。' : '点击核对状态查看系统行及字段差异。'}
        </small>
      </div>
      <div className="mt-scroll lg-grid">
        <table className="mt-table">
          <thead>
            <tr>
              <th>行</th>
              {proof && <th>核对状态</th>}
              {cols.map((c, i) => (
                <th key={i} title={c.label}>
                  {c.field}
                  {c.required && <em>*</em>}
                  <small>{[c.key ? '业务键' : '', c.kind, c.unit].filter(Boolean).join(' · ')}</small>
                </th>
              ))}
              <th>
                原始凭据<em>*</em>
              </th>
              <th>核实说明</th>
              <th>停用原因</th>
              {setup && <th />}
            </tr>
          </thead>
          <tbody>
            {visible.map((i) => {
              const v = rows[i],
                known = byId.get(v.id),
                state = proof?.items[i]
              return (
                <tr
                  key={v.id}
                  className={(v.stop ? 'lg-retired ' : '') + (v.id === chosen?.id ? 'active' : '')}
                >
                  <td>{i + 1}</td>
                  {state && (
                    <td>
                      <button className="lg-status" onClick={() => pin(v.id)}>
                        <Mark value={state.state} />
                      </button>
                    </td>
                  )}
                  {cols.map((c, j) => {
                    const lock = !!v.stop || !!(known && setup?.d.record?.published && c.key)
                    const set = (t: string) =>
                      edit(i, { values: v.values.map((val, k) => (k === j ? t : val)) })
                    const input = {
                      'aria-label': '第' + (i + 1) + '笔 ' + c.field,
                      value: v.values[j],
                      disabled: lock,
                    }
                    return (
                      <td
                        key={j}
                        className={
                          state?.issues.some((x) => x.startsWith(c.field + ' ·')) ||
                          state?.differences.some((x) => x.field === c.field)
                            ? 'lg-cellbad'
                            : ''
                        }
                      >
                        {!setup ? (
                          v.values[j] || '—'
                        ) : c.kind === '枚举' ? (
                          <select {...input} onChange={(e) => set(e.target.value)}>
                            <option value="">请选择</option>
                            {v.values[j] && !c.options.includes(v.values[j]) && (
                              <option value={v.values[j]}>{v.values[j]} · 无效</option>
                            )}
                            {c.options.map((s) => (
                              <option key={s} value={s}>
                                {s}
                              </option>
                            ))}
                          </select>
                        ) : (
                          <input
                            {...input}
                            placeholder={c.kind.includes('日期') ? 'YYYY-MM-DD' : c.label || c.field}
                            maxLength={1024}
                            onChange={(e) => set(e.target.value)}
                          />
                        )}
                      </td>
                    )
                  })}
                  {(['receipt', 'note', 'stop'] as const).map((k, j) => {
                    const label = ['原始凭据', '核实说明', '停用原因'][j]
                    return (
                      <td key={k}>
                        {setup ? (
                          <input
                            aria-label={'第' + (i + 1) + '笔 ' + label}
                            value={v[k]}
                            disabled={!!known?.stop || (!!v.stop && k === 'receipt')}
                            maxLength={[240, 500, 300][j]}
                            placeholder={['单号或单据位置', '选填', '在用时留空'][j]}
                            onChange={(e) => edit(i, { [k]: e.target.value })}
                          />
                        ) : (
                          v[k] || '—'
                        )}
                      </td>
                    )
                  })}
                  {setup && (
                    <td>
                      {!known && (
                        <button
                          className="icon-btn"
                          aria-label={'删除未保存行 ' + (i + 1)}
                          onClick={() => setup.edit({ rows: rows.filter((x) => x.id !== v.id) })}
                        >
                          <Trash2 size={14} />
                        </button>
                      )}
                    </td>
                  )}
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      {!visible.length && (
        <p className="mt-empty">
          {rows.length ? '没有符合条件的记录。' : '可逐笔添加、批量粘贴或通过 Excel 回收业务条线填写的台账。'}
        </p>
      )}
      <div className="mt-subhead">
        <small>
          共 {indexes.length.toLocaleString()} 笔 · 业务键　
          {cols
            .filter((c) => c.key)
            .map((c) => c.field)
            .join(' ＋ ')}
        </small>
        {pages > 1 && <Pager page={n} pages={pages} go={turn} />}
      </div>
      {chosen && <Compare v={chosen} />}
    </div>
  )
}
