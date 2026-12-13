import { useEffect, useState, type ChangeEvent } from 'react'
import {
  ArrowUpRight,
  BookOpenCheck,
  Database,
  FileInput,
  FileSpreadsheet,
  ListPlus,
  MessagesSquare,
  Table2,
  Upload,
} from 'lucide-react'
import { MeetingColumns } from './MeetingColumns'
import {
  exportRecord,
  newTable,
  toFile,
  type Action,
  type Call,
  type Index,
  type Inputs,
  type Source,
  type Tab,
} from './meeting'

type Props = {
  project: string
  data: Index
  value: Inputs
  update: (v: Partial<Inputs>) => void
  open: (kind: string, id?: string) => void
  act: Action
  call: Call
  prepare: () => void
}
type Sources = { total: number; items: { table: string; name: string; size: number }[] }
export function MeetingPrep({ prepare, project, data, value: v, update, open, act, call }: Props) {
  const [grid, setGrid] = useState<'target' | 'source'>()
  const [tabs, setTabs] = useState<Tab[]>([])
  const [assetQuery, search] = useState('')
  const [tables, list] = useState<Sources>()
  const [hint, hintFile] = useState('')
  const [problem, fail] = useState('')
  const [index, focus] = useState(0)
  const related = v.related || []
  const sources = [v.source, ...related]
  const c = sources[index] || {}
  function updateSource(src: Source) {
    if (!index) update({ source: src })
    else update({ related: related.map((value, i) => (i === index - 1 ? src : value)) })
  }
  function switchTo(n: number) {
    search('')
    list(undefined)
    fail('')
    focus(n)
  }
  const manual = !!c.columns || !!c.system
  const target = data.scenes.find((s) => s.id === v.scene)
  const stale = c.asset && !data.assets.some((src) => src.id === c.asset)
  useEffect(() => {
    let alive = true
    list(undefined)
    fail('')
    if (!c.asset || stale) return
    const timer = window.setTimeout(
      () =>
        call<Sources>('tables', { asset: c.asset, q: assetQuery })
          .then((r) => {
            if (alive) list(r)
          })
          .catch((e) => {
            if (alive) fail(e.message)
          }),
      120,
    )
    return () => {
      alive = false
      window.clearTimeout(timer)
    }
  }, [c.asset, assetQuery, call, stale, index])
  function choose(e: ChangeEvent<HTMLInputElement>, type: 'target' | 'text') {
    const file = e.target.files?.[0]
    e.target.value = ''
    if (!file) return
    act(async () => {
      if (type === 'text') {
        const parsed = await call<{ text: string; hash: string; hint: string }>('file', await toFile(file, 4))
        update({
          text: [v.text, parsed.text].filter(Boolean).join('\n'),
          title: v.title || file.name.replace(/\.[^.]+$/, '').slice(0, 100),
        })
        hintFile(file.name + ' · ' + parsed.hint + '   SHA-256 ' + parsed.hash.slice(0, 12))
      } else {
        const opts = await call<Tab[]>('target', { file: await toFile(file) })
        setTabs(opts)
        if (opts.length === 1) update({ table: opts[0], scene: '' })
      }
    })
  }
  const supplement = () =>
    update({
      text: [
        v.text,
        ...data.topics.filter((t) => !v.text.includes(t.label + '：')).map((t) => t.label + '：'),
      ]
        .filter(Boolean)
        .join('\n'),
    })
  const showWords = v.text.split(/\n/).filter((k) => k.trim()).length
  return (
    <div className="mt-prep">
      <section className="mt-card mt-paper">
        <div className="mt-card-head">
          <div>
            <MessagesSquare size={17} />
            <h2>访谈纪要</h2>
          </div>
          <label className="mt-file secondary">
            <Upload size={14} />
            导入纪要
            <input
              aria-label="导入纪要"
              type="file"
              accept=".txt,.md,.docx"
              onChange={(e) => choose(e, 'text')}
            />
          </label>
        </div>
        <div className="mt-two">
          <label>
            访谈主题
            <input
              value={v.title}
              placeholder="如 对公贷款余额取数口径"
              maxLength={100}
              onChange={(e) => update({ title: e.target.value })}
            />
          </label>
          <label>
            访谈日期
            <input type="date" value={v.day} onChange={(e) => update({ day: e.target.value })} />
          </label>
          <label>
            参与人员
            <input
              value={v.participants}
              maxLength={180}
              placeholder="记录业务、数据和实施人员"
              onChange={(e) => update({ participants: e.target.value })}
            />
          </label>
          <label>
            业务确认人
            <input
              value={v.owner}
              maxLength={40}
              placeholder="姓名或岗位"
              onChange={(e) => update({ owner: e.target.value })}
            />
          </label>
        </div>
        <div className="bf-invite">
          <div>
            <b>会前准备</b>
            <small>根据接口、来源和已有口径生成岗位问题，可留空纪要。</small>
          </div>
          <button className="secondary" onClick={prepare}>
            <BookOpenCheck size={15} />
            生成访谈提纲
          </button>
        </div>
        <div className="mt-editor-head">
          <b>业务原话</b>
          <button className="link" onClick={supplement}>
            <ListPlus size={15} />
            插入五项标题
          </button>
        </div>
        <textarea
          className="mt-text"
          aria-label="业务原话"
          value={v.text}
          maxLength={90000}
          onChange={(e) => update({ text: e.target.value })}
          placeholder={
            '请粘贴脱敏后的访谈记录，每个议题或字段单独一行。\n\n记录粒度：同一报告日每笔借据一条。\n业务人员：本金余额取自 PRIN_FEN，按分转元。\n线下调整额由手工台账维护，是否已入库待确认。'
          }
        />
        <div className="mt-caption">
          <span>DOCX、TXT、MD · 每次导入追加到文末</span>
          <span>
            {showWords} 段　{v.text.length.toLocaleString()} 字
          </span>
        </div>
        {hint && <small className="mt-file-hint">{hint}</small>}
        <details className="mt-focus">
          <summary>
            <BookOpenCheck size={15} />
            访谈时重点核实的 5 个问题
          </summary>
          {data.topics.map((t) => (
            <p key={t.id}>
              <b>{t.label}</b>　{t.question}
            </p>
          ))}
        </details>
      </section>
      <div className="mt-scope">
        <section className="mt-card">
          <div className="mt-card-head">
            <div>
              <Table2 size={17} />
              <h2>目标接口</h2>
            </div>
            <span className="mt-label">工作簿 V{v.version}</span>
          </div>
          <label>
            取数范围
            <select
              value={v.scene}
              onChange={(e) =>
                update({ scene: e.target.value, table: e.target.value ? undefined : newTable() })
              }
            >
              {v.scene && !target && <option value={v.scene}>已有场景已变动</option>}
              {data.scenes.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name} / {s.target} · {s.count} 项
                </option>
              ))}
              <option value="">新建目标接口</option>
            </select>
          </label>
          {v.scene ? (
            <div className="mt-preview">
              <b>{target?.target || '请重新选择'}</b>
              <small>{target?.predicate || '本场景尚未定义过滤条件'}</small>
            </div>
          ) : (
            <>
              {tabs.length > 1 && (
                <label>
                  模板内有 {tabs.length} 张表
                  <select
                    value={v.table?.table}
                    onChange={(e) => update({ table: tabs.find((x) => x.table === e.target.value) })}
                  >
                    <option value="">选择本次访谈的接口</option>
                    {tabs.map((t) => (
                      <option key={t.table} value={t.table}>
                        {t.table} / {t.label}
                      </option>
                    ))}
                  </select>
                </label>
              )}
              {!!v.table?.fields.length && (
                <div className="mt-preview">
                  <b>
                    {v.table.table} · {v.table.label}
                  </b>
                  <small>
                    {v.table.sceneName} / {v.table.fields.length} 个字段
                  </small>
                </div>
              )}
              <div className="mt-opts">
                <label className="mt-file secondary">
                  <FileSpreadsheet size={15} />
                  导入接口
                  <input
                    type="file"
                    aria-label="导入接口"
                    accept=".xlsx,.csv"
                    onChange={(e) => choose(e, 'target')}
                  />
                </label>
                <button className="link" onClick={() => act(() => exportRecord(project, 'template'))}>
                  下载模板
                </button>
                <button className="link" onClick={() => setGrid('target')}>
                  {v.table?.fields.length ? '编辑字段' : '粘贴字段'}
                </button>
              </div>
            </>
          )}
          <small>{data.hint || '每轮聚焦一个取数场景。录入不改变现有工作簿。'}</small>
        </section>
        <section className="mt-card">
          <div className="mt-card-head">
            <div>
              <Database size={17} />
              <h2>来源核实</h2>
            </div>
            <button className="link" onClick={() => open('dictionary')}>
              客户元数据
              <ArrowUpRight size={14} />
            </button>
          </div>
          {related.length > 0 && (
            <div className="ml-switch">
              {sources.map((item, i) => (
                <button type="button" key={i} aria-pressed={i === index} onClick={() => switchTo(i)}>
                  <small>{i ? '关联 ' + i : '主表'}</small>
                  <b>{item.table || '待登记'}</b>
                </button>
              ))}
            </div>
          )}
          <label>
            来源依据
            <select
              value={manual ? 'manual' : c.asset || ''}
              onChange={(e) => {
                const val = e.target.value
                search('')
                updateSource(val === 'manual' ? { columns: [] } : val ? { asset: val, table: '' } : {})
              }}
            >
              <option value="">暂不指定，先整理待追问项</option>
              {stale && <option value={c.asset}>旧字典版本，请重选</option>}
              {data.assets.map((a) => (
                <option value={a.id} key={a.id}>
                  {a.system} / 字典 V{a.version}
                </option>
              ))}
              <option value="manual">访谈提供的源字段</option>
            </select>
          </label>
          {manual ? (
            <>
              <div className="mt-subhead">
                {c.columns?.length ? (
                  <div>
                    <b>
                      {c.system} / {c.table}
                    </b>
                    <small>{c.columns.length} 个字段 · 待客户字典核实</small>
                  </div>
                ) : (
                  <small>按五列粘贴来源字段</small>
                )}
                <button className="secondary" onClick={() => setGrid('source')}>
                  <FileInput size={14} />
                  {c.columns?.length ? '编辑来源' : '登记字段'}
                </button>
              </div>
              <small>手工来源需要填写额外的复核依据。</small>
            </>
          ) : c.asset ? (
            <>
              <label>
                查询来源表
                <input
                  value={assetQuery}
                  onChange={(e) => search(e.target.value)}
                  placeholder="按物理名或中文名过滤"
                />
              </label>
              <label>
                物理源表
                <select value={c.table || ''} onChange={(e) => updateSource({ ...c, table: e.target.value })}>
                  <option value="">
                    {tables ? '请选择 / 共 ' + tables.total + ' 张表' : '正在读取字典'}
                  </option>
                  {c.table && !tables?.items.some((t) => t.table === c.table) && (
                    <option value={c.table}>{c.table}</option>
                  )}
                  {tables?.items.map((t) => (
                    <option key={t.table} value={t.table}>
                      {t.table} · {t.name} / {t.size} 列
                    </option>
                  ))}
                </select>
              </label>
              {tables && tables.total > 150 && <small>仅列前 150 项，请输入更具体的表名。</small>}
              {(problem || stale) && (
                <div className="mt-alert">{problem || '客户字典已更新，请重新选择。'}</div>
              )}
            </>
          ) : (
            <small>优先选择项目已归档的客户字典。来源未定时，只能记录追问或确认当期日期等独立取值。</small>
          )}
          {(v.source.table || related.length > 0) && (
            <>
              <div className="ml-add">
                <button
                  className="link"
                  type="button"
                  disabled={related.length >= 8 || !v.source.table}
                  onClick={() => {
                    update({ related: [...related, {}] })
                    switchTo(sources.length)
                  }}
                >
                  <ListPlus size={15} />
                  增加关联表
                </button>
                {index > 0 && (
                  <button
                    className="link"
                    type="button"
                    onClick={() => {
                      update({ related: related.filter((_, i) => index !== i + 1) })
                      switchTo(0)
                    }}
                  >
                    移除此表
                  </button>
                )}
              </div>
              {!!related.length && (
                <details className="ml-guide">
                  <summary>多源访谈记录示例</summary>
                  <p>每张关联表单列一段。写清两侧键、关联表唯一性和未命中处理。只使用已核实的原话。</p>
                  <p>
                    业务确认，以 A 为主表，左关联 B，A.ORG = B.SITE，A.ID =
                    B.CID，关联表按组合键唯一，未命中保留主表。
                  </p>
                  <p>业务确认，行业分类取自 B.SECTOR，直取。</p>
                  <p>业务确认，联系电话优先取 A.TEL，为空时取 B.TEL。</p>
                </details>
              )}
            </>
          )}
          <button className="mt-collab" onClick={() => open('interview')}>
            <FileSpreadsheet size={15} />
            向业务部门发放 Excel 访谈表
            <ArrowUpRight size={14} />
          </button>
        </section>
      </div>
      {grid && (
        <MeetingColumns
          value={{ ...v, source: c }}
          target={grid === 'target'}
          save={(patch) => (patch.source ? updateSource(patch.source) : update(patch))}
          close={() => setGrid(undefined)}
        />
      )}
    </div>
  )
}
