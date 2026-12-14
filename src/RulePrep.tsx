import { useState, useEffect } from 'react'
import { ArrowUpRight, BookOpenCheck, Database, FlaskConical, Search, Sparkles, Table2 } from 'lucide-react'
import { type Input, type Call, type Workspace, type Target, type Source } from './rulebook'

function columns(text: string) {
  const lines = text.split(/\r?\n/).filter((l) => l.trim())
  if (lines.length === 1 && !text.includes('\t')) return lines[0].split(/[,，、]/).map((s) => [s.trim()])
  return lines.map((l) => l.split('\t').map((s) => s.trim()))
}
type Tables = { total: number; items: { name: string; table: string; size: number }[] }
function Dictionary({
  db,
  call,
  value,
  set,
}: {
  db: Workspace
  call: Call
  value: string
  set: (v: string, table: string) => void
}) {
  const [filter, search] = useState(''),
    [result, found] = useState<Tables>(),
    [error, fail] = useState('')
  const [chosen, choose] = useState('')
  useEffect(() => {
    let live = true
    const timer = setTimeout(() => {
      if (value)
        call<Tables>('tables', { asset: value, q: filter })
          .then((t) => {
            if (live) found(t)
          })
          .catch((e) => {
            if (live) fail(e.message)
          })
    }, 180)
    return () => {
      live = false
      clearTimeout(timer)
    }
  }, [value, filter, call])
  const clear = (id: string, q: string) => {
    set(id, '')
    choose('')
    search(q)
    found(undefined)
    fail('')
  }
  return (
    <>
      <label>
        客户数据字典
        <select value={value} onChange={(e) => clear(e.target.value, '')}>
          {db.assets.map((r) => (
            <option key={r.id} value={r.id}>
              {r.system} · V{r.version}
            </option>
          ))}
        </select>
      </label>
      <label className="mt-search">
        <Search size={14} />
        <input
          maxLength={80}
          value={filter}
          placeholder="查找物理表或中文名称"
          onChange={(e) => clear(value, e.target.value)}
        />
      </label>
      {error && <p className="mt-alert">{error}</p>}
      <label>
        选择物理表{result ? ' · ' + result.total + ' 张' : ''}
        <select
          value={chosen}
          onChange={(e) => {
            choose(e.target.value)
            set(value, e.target.value)
          }}
        >
          <option value="">选择一张表</option>
          {result?.items.map((t) => (
            <option key={t.table} value={t.table}>
              {t.table} {t.name} · {t.size} 字段
            </option>
          ))}
        </select>
      </label>
      {(result?.total || 0) > 150 && <small>显示匹配的前 150 张表，可缩小范围。</small>}
    </>
  )
}
export function RulePrep({
  db,
  asset,
  call,
  analyze,
  sourceTask,
  didEdit,
}: {
  db: Workspace
  asset?: string
  call: Call
  analyze: (input: Input) => void
  sourceTask: (id: string) => void
  didEdit: () => void
}) {
  const [mode, switchMode] = useState(db.documents.length ? 'asset' : 'paste')
  const [doc, pick] = useState(asset || db.documents[0]?.id || '')
  const [title, name] = useState(''),
    [text, write] = useState('')
  const [kind, setKind] = useState(
    db.book.tables.length ? 'mapping' : db.assets.length ? 'dictionary' : 'manual',
  )
  const [mapping, select] = useState(db.book.tables[0]?.id || '')
  const [system, change] = useState(db.assets[0]?.id || ''),
    [table, sheet] = useState('')
  const [file, rename] = useState(''),
    [definition, define] = useState('')
  const [first, from] = useState(''),
    [last, to] = useState('')
  const document = db.documents.find((d) => d.id === doc)
  const target = db.book.tables.find((t) => t.id === mapping)
  const active = mode === 'asset' ? !!document : !!title.trim() && !!text.trim()
  const ready =
    active &&
    (kind === 'mapping' ? !!target : kind === 'dictionary' ? !!table : !!file.trim() && !!definition.trim())
  function begin() {
    const source: Source = mode === 'asset' ? { kind: 'asset', asset: doc } : { kind: 'paste', title, text }
    const target: Target =
      kind === 'mapping'
        ? { kind, id: mapping, version: db.book.version }
        : kind === 'dictionary'
          ? { kind, asset: system, table }
          : { kind: 'manual', name: file, columns: columns(definition) }
    analyze({
      source,
      target,
      start: first ? Number(first) : undefined,
      end: last
        ? Number(last)
        : first && mode === 'asset' && document
          ? Math.min(document.total, Number(first) + 119)
          : undefined,
    })
  }
  return (
    <div className="rb-prep" onChange={didEdit}>
      <section className="mt-card">
        <header className="mt-card-head">
          <h2>
            <BookOpenCheck size={17} /> 发文依据
          </h2>
          <div className="qa-line">
            <button
              className="link"
              onClick={() =>
                analyze({
                  source: { kind: 'demo', example: 'blank' },
                  target: { kind: 'demo', example: 'blank' },
                })
              }
              title="同一列的条件必填、禁填与授权例外，含三轮复测样本"
            >
              <FlaskConical size={14} />
              禁填演练
            </button>
            <button
              className="link"
              onClick={() => analyze({ source: { kind: 'demo' }, target: { kind: 'demo' } })}
            >
              <FlaskConical size={14} />
              贷款明细演练
            </button>
          </div>
        </header>
        <div className="mt-tabs">
          {['asset', 'paste'].map((v, i) => (
            <button
              key={v}
              disabled={!i && !db.documents.length}
              className={v === mode ? 'on' : ''}
              onClick={() => {
                if (v !== mode) didEdit()
                switchMode(v)
                from('')
                to('')
              }}
            >
              {i ? '粘贴条款' : '已解读发文 · ' + db.documents.length}
            </button>
          ))}
        </div>
        {mode === 'asset' ? (
          <>
            <label>
              项目发文
              <select
                value={doc}
                onChange={(e) => {
                  pick(e.target.value)
                  from('')
                  to('')
                }}
              >
                {db.documents.map((d) => (
                  <option key={d.id} value={d.id}>
                    V{d.version} · {d.title}
                  </option>
                ))}
              </select>
            </label>
            {document && (
              <div className="mt-preview">
                <strong>已登记 {document.total} 条原文</strong>
                <p>保留原文行号、追踪编号与 PDF 页码。已标记不适用的条款需单独核对。</p>
                <button className="link" onClick={() => sourceTask(document.task)}>
                  打开原文与解读
                  <ArrowUpRight size={14} />
                </button>
              </div>
            )}
          </>
        ) : (
          <>
            <label>
              文件名称及文号
              <input
                maxLength={120}
                value={title}
                onChange={(e) => name(e.target.value)}
                placeholder="填写正式文件名、文号和版本"
              />
            </label>
            <label>
              条款原文
              <textarea
                rows={8}
                maxLength={50000}
                value={text}
                onChange={(e) => write(e.target.value)}
                placeholder={
                  '每行一段，保留条号与例外说明。例如\n第一条 合同号不得为空且唯一。\n第二条 贷款余额应等于本金与应收利息之和。'
                }
              />
            </label>
            <small>需要留存正式文件及追踪记录时，先到「法规与需求」解读发文。</small>
          </>
        )}
        <div className="mt-two rb-range">
          <label>
            起始段
            <input
              type="number"
              min={1}
              value={first}
              placeholder="1"
              onChange={(e) => from(e.target.value)}
            />
          </label>
          <label>
            结束段
            <input
              type="number"
              min={1}
              value={last}
              placeholder={
                mode === 'asset' && document
                  ? String(Math.min(document.total, Number(first || 1) + 119))
                  : '默认至第 120 段或末段'
              }
              onChange={(e) => to(e.target.value)}
            />
          </label>
        </div>
        <small>按段落顺序选取，含首尾，单次最多 120 段。原始条号会随记录保留。</small>
      </section>
      <section className="mt-card">
        <header className="mt-card-head">
          <h2>
            <Database size={17} /> 数据接口
          </h2>
          <small>按字段名与业务含义匹配</small>
        </header>
        <div className="mt-tabs">
          {['mapping', 'dictionary', 'manual'].map((v, i) => (
            <button
              key={v}
              className={kind === v ? 'on' : ''}
              disabled={i === 0 ? !db.book.tables.length : i === 1 ? !db.assets.length : false}
              onClick={() => {
                if (v !== kind) didEdit()
                setKind(v)
                sheet('')
              }}
            >
              {['IT-Mapping', '客户字典', '自定义'][i]}
            </button>
          ))}
        </div>
        {db.book.warning && <p className="mt-alert">{db.book.warning}</p>}
        {kind === 'mapping' ? (
          <>
            <label>
              目标表 · 工作簿 V{db.book.version}
              <select value={mapping} onChange={(e) => select(e.target.value)}>
                {db.book.tables.map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.table} · {t.label}
                  </option>
                ))}
              </select>
            </label>
            {target && (
              <div className="mt-preview">
                <strong>
                  <Table2 size={14} /> {target.label || target.id}
                </strong>
                <p>
                  {target.table} · {target.fields} 个目标字段
                </p>
                <p>引用保存过的目标表结构和主键。工作簿更新后，执行前需重新核实对应版本。</p>
              </div>
            )}
          </>
        ) : kind === 'dictionary' ? (
          <Dictionary
            value={system}
            set={(v, t) => {
              change(v)
              sheet(t)
            }}
            db={db}
            call={call}
          />
        ) : (
          <>
            <label>
              表名或文件名
              <input
                value={file}
                maxLength={120}
                onChange={(e) => rename(e.target.value)}
                placeholder="例如 LOAN_DETAIL"
              />
            </label>
            <label>
              检查字段 · {columns(definition).length} 个
              <textarea
                rows={7}
                onChange={(e) => define(e.target.value)}
                value={definition}
                placeholder={
                  '可从 Excel 粘贴四列，首列必填\nLOAN_NO\t合同号\tVARCHAR(32)\tY\nAMT\t贷款余额\tDECIMAL(18,2)\tN'
                }
              />
            </label>
            <small>
              每行依次为物理字段、业务含义、类型、主键 Y/N，列间用制表符分隔。也可逐行只填字段名。
            </small>
          </>
        )}
        <div className="rb-foot">
          <small>先生成候选，再逐条确认。涉及例外、跨期或缺失字段的原文会保留下来。</small>
          <button className="primary" disabled={!ready} onClick={begin}>
            <Sparkles size={15} />
            研判条款
          </button>
        </div>
      </section>
    </div>
  )
}
