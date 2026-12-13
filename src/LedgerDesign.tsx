import { useEffect, useState } from 'react'
import {
  ArrowRight,
  BadgeCheck,
  BookOpenCheck,
  Database,
  FileSpreadsheet,
  Layers3,
  Plus,
  SlidersHorizontal,
  Sparkles,
  Trash2,
} from 'lucide-react'
import { MaterialSide } from './BatchWizard'
import { blankSource, batchApi, type Source, type Sample, type Material } from './batch'
import {
  column,
  type Edit,
  type Initial,
  type Act,
  type Call,
  type Workspace,
  type Draft,
  type Column,
  type Form,
  type Advice,
} from './ledgers'

function Input({
  project,
  value,
  change,
  loading,
}: {
  project: string
  value?: Source
  change: (v?: Source) => void
  loading: (v: boolean) => void
}) {
  const [selection, pick] = useState(value || blankSource)
  const [sample, ready] = useState<Sample>()
  const [docs, list] = useState<Material[]>([]),
    [error, fail] = useState('')
  useEffect(() => {
    let live = true
    batchApi<{ items: Material[] }>(project, 'materials')
      .then((r) => {
        if (live) list((d) => [...d.filter((x) => !r.items.some((y) => y.id === x.id)), ...r.items])
      })
      .catch((e) => {
        if (live) fail(e.message)
      })
    return () => {
      live = false
    }
  }, [project])
  return (
    <div className="bw">
      {error && (
        <p role="alert" className="mt-alert">
          {error}
        </p>
      )}
      <MaterialSide
        ordinal={1}
        project={project}
        caption="未补录的系统明细"
        side="left"
        docs={docs}
        selected={selection}
        sample={sample}
        pick={(s) => {
          pick(s)
          ready(undefined)
          change(undefined)
        }}
        ready={(s) => {
          ready(s)
          change(s?.source)
        }}
        uploaded={(m) => list((all) => [m, ...all.filter((v) => v.id !== m.id)])}
        loading={loading}
      />
      {sample && <small>共 {sample.headers.length} 列 · 请核实表头、单位及快照时点</small>}
    </div>
  )
}

type Common = { project: string; db: Workspace; act: Act; call: Call }
type Start = Common & { start: (v: Initial) => void; inspect: () => void }
export function Begin({ project, db, call, act, start, inspect }: Start) {
  const [method, choose] = useState('source'),
    [source, load] = useState<Source>(),
    [busy, wait] = useState(false)
  const [asset, setAsset] = useState(db.assets[0]?.id || ''),
    [q, find] = useState('')
  const [tables, put] = useState<{ table: string; name: string; size: number }[]>([]),
    [table, select] = useState('')
  const [target, pick] = useState(db.book.tables[0]?.id || '')
  const [error, fail] = useState('')
  useEffect(() => {
    if (!asset || method !== 'dictionary') return
    let live = true
    const token = setTimeout(() => {
      fail('')
      call<{ items: typeof tables }>('tables', { asset, q })
        .then((r) => {
          if (live) {
            put(r.items)
            select(r.items[0]?.table || '')
          }
        })
        .catch((e) => {
          if (live) fail(e.message)
        })
    }, 200)
    return () => {
      live = false
      clearTimeout(token)
    }
  }, [asset, method, call, q])
  function plan() {
    const origin =
      method === 'mapping'
        ? { kind: method, version: db.book.version, id: target }
        : method === 'dictionary'
          ? { kind: method, asset, table }
          : null
    act(async () =>
      start(await call<Initial>('plan', { source: method === 'source' ? source : null, origin })),
    )
  }
  const options = [
    { id: 'source', label: '系统明细', icon: FileSpreadsheet, hint: '原表查重，补入缺失记录' },
    { id: 'mapping', label: 'IT-Mapping', icon: Layers3, hint: '采用目标表和业务键' },
    { id: 'dictionary', label: '客户字典', icon: Database, hint: '按物理表继承字段' },
    { id: 'manual', label: '自定义', icon: SlidersHorizontal, hint: '手动设计专用台账' },
  ]
  const ok =
    method === 'source'
      ? !!source
      : method === 'mapping'
        ? !!target
        : method === 'dictionary'
          ? !!asset && !!table
          : true
  return (
    <div className="lg-start">
      <div className="mt-card">
        <div className="mt-card-head">
          <h2>
            <BookOpenCheck size={17} /> 台账字段来源
          </h2>
          <small>可按期复用已发布的字段设计</small>
        </div>
        <div className="lg-kinds">
          {options.map(({ id, label, icon: Icon, hint }) => (
            <button
              key={id}
              disabled={busy}
              className={method === id ? 'active' : ''}
              onClick={() => {
                if (id !== method) {
                  choose(id)
                  load(undefined)
                  fail('')
                }
              }}
            >
              <Icon size={18} />
              <b>{label}</b>
              <small>{hint}</small>
            </button>
          ))}
        </div>
        {method === 'source' ? (
          <Input project={project} change={load} loading={wait} />
        ) : method === 'manual' ? (
          <p className="lg-explain">
            从业务编号、数据日期和金额起步，可增减列或设置组合键。独立台账须注明覆盖范围和与系统数据的边界。
          </p>
        ) : method === 'mapping' ? (
          db.book.tables.length ? (
            <label>
              目标表 · 工作簿 V{db.book.version}
              <select value={target} onChange={(e) => pick(e.target.value)}>
                {db.book.tables.map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.table} · {t.label} · {t.fields} 列
                  </option>
                ))}
              </select>
            </label>
          ) : (
            <p className="mt-caution">
              {db.book.warning || '本项目尚未保存 Mapping，请先到 ETL 开发保存目标定义。'}
            </p>
          )
        ) : db.assets.length ? (
          <div className="lg-form">
            <label>
              客户字典
              <select
                value={asset}
                onChange={(e) => {
                  setAsset(e.target.value)
                  select('')
                  put([])
                }}
              >
                {db.assets.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.system} · V{a.version}
                  </option>
                ))}
              </select>
            </label>
            <label>
              检索物理表
              <input
                value={q}
                maxLength={80}
                onChange={(e) => {
                  find(e.target.value)
                  select('')
                  put([])
                }}
              />
            </label>
            <label className="lg-wide">
              选择物理表
              <select value={table} onChange={(e) => select(e.target.value)}>
                {tables.map((t) => (
                  <option key={t.table} value={t.table}>
                    {t.table} · {t.name} · {t.size} 列
                  </option>
                ))}
              </select>
            </label>
          </div>
        ) : (
          <p className="mt-caution">项目尚未导入字典，请先在「项目资产」中维护客户元数据。</p>
        )}
        {error && (
          <p role="alert" className="mt-alert">
            {error}
          </p>
        )}
        <div className="mt-subhead">
          <small>2 至 80 个字段 · 一期最多 5,000 笔台账</small>
          <button className="primary" disabled={!ok || busy} onClick={plan}>
            生成台账设计
            <ArrowRight size={15} />
          </button>
        </div>
      </div>
      <div className="mt-card lg-guide">
        <h2>
          <BadgeCheck size={17} /> 已有测试差异
        </h2>
        <p>调查确认手工台账缺口后，可从调查记录带入来源和本次缺失的业务键。</p>
        <button className="link" onClick={inspect}>
          前往差异调查
          <ArrowRight size={14} />
        </button>
        <hr />
        <h3>发布时如何处理</h3>
        <div>
          <span className="lg-bit positive">系统缺失</span>按业务凭据补录
        </div>
        <div>
          <span className="lg-bit">已入账一致</span>保留原行，跳过补录
        </div>
        <div>
          <span className="lg-bit negative">同键冲突</span>暂停发布，逐项核实
        </div>
        <p>发布仅在项目中生成新材料。原文件、数据库和历史报送均保持原状。</p>
      </div>
    </div>
  )
}

export function Design({
  project,
  db,
  d,
  act,
  call,
  edit,
  model,
}: { d: Draft; edit: Edit; model: boolean } & Common) {
  const { form: f, record } = d
  const [replace, toggle] = useState(false),
    [suggestions, advise] = useState<Advice>()
  const [candidate, select] = useState<Source>(),
    [loading, wait] = useState(false)
  const [raw, write] = useState<Record<number, string>>({})
  const change = (v: Partial<Form>) => edit({ form: { ...f, ...v } })
  const frozen = !!record?.published
  const fixed = !!f.origin || !!record || !!f.source || !!d.rows.length
  const cols = f.columns
  const patch = (i: number, v: Partial<Column>) =>
    change({ columns: cols.map((c, j) => (i === j ? { ...c, ...v } : c)) })
  const details = [
    ['scope', '覆盖范围与系统边界', '列出机构、币种、场景和不应重复计算的范围'],
    ['purpose', '补录事由与依据', '对应业务凭据和未入账原因'],
    ['exit', '退出机制', '何时核实入账、由谁停用及转由哪个系统维护'],
  ] as const
  const tips = () => act(async () => advise(await call<Advice>('advise', { source: f.source, model })))
  function accept() {
    if (!candidate) return
    act(async () => {
      const updated = await call<Initial>('plan', { source: candidate })
      if (
        updated.form.columns.length !== cols.length ||
        updated.form.columns.some((v, i) => v.field !== cols[i].field)
      )
        throw Error('快照列名或顺序与当前台账不一致')
      change({ source: candidate })
      advise(undefined)
      select(undefined)
      toggle(false)
    })
  }
  return (
    <>
      <div className="mt-card">
        <div className="mt-card-head">
          <h2>本期范围</h2>
          <span className={'lg-bit ' + (f.source ? 'positive' : 'caution')}>
            {f.source ? '与系统明细查重' : '独立登记 · 未与系统查重'}
          </span>
        </div>
        {f.inquiry && (
          <p className="lg-explain">
            调查来源　{f.inquiry.title} · R{f.inquiry.revision}　仅从缺失明细带入业务键，金额须另行核实。
          </p>
        )}
        <div className="lg-form">
          <label>
            台账编号
            <input
              placeholder="如 TB_ACCEPT"
              className="mt-code"
              value={f.code}
              disabled={!!record}
              maxLength={40}
              onChange={(e) => change({ code: e.target.value })}
            />
          </label>
          <label>
            台账名称
            <input
              value={f.name}
              maxLength={120}
              onChange={(e) => change({ name: e.target.value })}
              placeholder="如 分行承兑补录"
            />
          </label>
          <label>
            责任岗位
            <input
              value={f.owner}
              maxLength={60}
              placeholder="部门与经办岗位"
              onChange={(e) => change({ owner: e.target.value })}
            />
          </label>
          <label>
            数据日期
            <input
              type="date"
              disabled={!!record || !!f.inquiry}
              value={f.date}
              onChange={(e) => change({ date: e.target.value })}
            />
          </label>
          <label>
            停止使用日
            <input
              type="date"
              min={f.date}
              value={f.expires}
              onChange={(e) => change({ expires: e.target.value })}
            />
          </label>
          {details.map(([k, label, hint]) => (
            <label key={k} className="lg-wide">
              {label}
              <input
                value={f[k]}
                maxLength={600}
                placeholder={hint}
                onChange={(e) => change({ [k]: e.target.value })}
              />
            </label>
          ))}
        </div>
        <div className="mt-subhead">
          <small>
            {f.origin
              ? f.origin.label + ' · V' + f.origin.version
              : '系统快照须使用同一期、同结构且未合并补录的明细。'}
          </small>
          <button
            className="link"
            disabled={loading}
            onClick={() => {
              toggle(!replace)
              select(undefined)
            }}
          >
            {replace ? '取消选择' : f.source ? '更新系统快照' : '加载系统明细查重'}
          </button>
        </div>
        {replace && (
          <>
            <Input project={project} change={select} loading={wait} />
            <div className="mt-opts">
              <button className="secondary" disabled={!candidate || loading} onClick={accept}>
                核对列名并采用
              </button>
            </div>
          </>
        )}
      </div>
      <div className="mt-card">
        <div className="mt-card-head">
          <h2>字段约定 · {cols.length} 列</h2>
          <div>
            {f.source && !frozen && (
              <button className="secondary" onClick={tips}>
                <Sparkles size={15} />
                研判业务键
              </button>
            )}
            {!fixed && (
              <button
                className="secondary"
                disabled={cols.length >= 80}
                onClick={() => change({ columns: [...cols, column()] })}
              >
                <Plus size={15} />
                增加字段
              </button>
            )}
          </div>
        </div>
        <small>
          {frozen
            ? '发布过的台账已固定字段约定。变更结构请另建台账。'
            : '请逐列核实类型、单位和业务键。机构、日期和币种可能参与组合。单据编号和长号码建议按代码填写。'}
        </small>
        {suggestions && (
          <div className="lg-suggest">
            <div className="mt-subhead">
              <h3>业务键候选 · {suggestions.sample.toLocaleString()} 行</h3>
              <small>{suggestions.mode}</small>
            </div>
            {suggestions.items.map((s) => (
              <div key={s.fields.join('|')} className="mt-subhead">
                <b>{s.fields.join(' ＋ ')}</b>
                <div>
                  <small>
                    不同组合 {s.distinct} · 空或无效 {s.empty} · 重复 {s.duplicates}
                  </small>
                  <button
                    className="link"
                    disabled={!!s.duplicates || !!s.empty || !!f.origin || !!f.inquiry}
                    onClick={() => {
                      change({
                        columns: cols.map((c, i) =>
                          s.keys.includes(i)
                            ? {
                                ...c,
                                key: true,
                                kind: ['金额', '整数', '小数'].includes(c.kind) ? '代码' : c.kind,
                                required: true,
                              }
                            : { ...c, key: false },
                        ),
                      })
                    }}
                  >
                    选择组合
                  </button>
                </div>
              </div>
            ))}
            <small>{suggestions.alerts.join(' · ')}</small>
          </div>
        )}
        <div className="mt-scroll">
          <table className="mt-table lg-cols">
            <thead>
              <tr>
                {['字段名', '业务含义', '业务键', '必填', '类型', '长度', '精度、单位或值域', ''].map((k) => (
                  <th key={k}>{k}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {cols.map((c, i) => (
                <tr key={i}>
                  <td>
                    <input
                      aria-label={'字段名 ' + (i + 1)}
                      disabled={fixed}
                      value={c.field}
                      maxLength={128}
                      onChange={(e) => patch(i, { field: e.target.value })}
                    />
                  </td>
                  <td>
                    <input
                      aria-label={'含义 ' + (i + 1)}
                      value={c.label}
                      disabled={frozen}
                      maxLength={160}
                      placeholder="填写业务名称"
                      onChange={(e) => patch(i, { label: e.target.value })}
                    />
                  </td>
                  <td>
                    <input
                      aria-label={'业务键 ' + (i + 1)}
                      type="checkbox"
                      disabled={frozen}
                      checked={c.key}
                      onChange={(e) =>
                        patch(i, { key: e.target.checked, required: e.target.checked || c.required })
                      }
                    />
                  </td>
                  <td>
                    <input
                      aria-label={'必填 ' + (i + 1)}
                      type="checkbox"
                      disabled={frozen || c.key || c.kind === '数据日期'}
                      checked={c.required}
                      onChange={(e) => patch(i, { required: e.target.checked })}
                    />
                  </td>
                  <td>
                    <select
                      aria-label={'类型 ' + (i + 1)}
                      value={c.kind}
                      disabled={frozen}
                      onChange={(e) => {
                        const kind = e.target.value
                        patch(i, {
                          kind,
                          required: kind === '数据日期' || c.required,
                          unit: kind === '金额' ? c.unit || '元' : '',
                          scale: ['金额', '小数'].includes(kind) ? c.scale || 2 : 0,
                        })
                      }}
                    >
                      {db.kinds.map((k) => (
                        <option key={k}>{k}</option>
                      ))}
                    </select>
                  </td>
                  <td>
                    <input
                      aria-label={'长度 ' + (i + 1)}
                      type="number"
                      min={1}
                      max={1024}
                      value={c.length}
                      disabled={frozen}
                      onChange={(e) => patch(i, { length: Number(e.target.value) })}
                    />
                  </td>
                  <td>
                    {c.kind === '枚举' ? (
                      <input
                        aria-label={'枚举 ' + (i + 1)}
                        disabled={frozen}
                        value={raw[i] ?? c.options.join('、')}
                        placeholder="CNY、USD"
                        onChange={(e) => {
                          write({ ...raw, [i]: e.target.value })
                          patch(i, {
                            options: e.target.value
                              .split(/[、，,|]/)
                              .map((v) => v.trim())
                              .filter(Boolean),
                          })
                        }}
                      />
                    ) : ['金额', '小数'].includes(c.kind) ? (
                      <div className="lg-inline">
                        <input
                          aria-label={'小数位 ' + (i + 1)}
                          type="number"
                          disabled={frozen}
                          min={0}
                          max={10}
                          value={c.scale}
                          onChange={(e) => patch(i, { scale: Number(e.target.value) })}
                        />{' '}
                        位
                        {c.kind === '金额' && (
                          <input
                            aria-label={'金额单位 ' + (i + 1)}
                            value={c.unit}
                            maxLength={20}
                            disabled={frozen}
                            onChange={(e) => patch(i, { unit: e.target.value })}
                          />
                        )}
                      </div>
                    ) : c.kind.includes('日期') ? (
                      'YYYY-MM-DD'
                    ) : (
                      '—'
                    )}
                  </td>
                  <td>
                    {!fixed && (
                      <button
                        className="icon-btn"
                        aria-label={'移除字段 ' + (i + 1)}
                        disabled={cols.length <= 2}
                        onClick={() => {
                          write({})
                          change({ columns: cols.filter((_, j) => j !== i) })
                        }}
                      >
                        <Trash2 size={14} />
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="mt-subhead">
          <small>
            当前业务键　
            {cols
              .filter((c) => c.key)
              .map((c) => c.field)
              .join(' ＋ ') || '请勾选业务唯一键'}
          </small>
          <small>首笔登记后固定字段名和列序，首次发布后固定全部字段约定。</small>
        </div>
      </div>
    </>
  )
}
