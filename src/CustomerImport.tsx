import { useEffect, useState } from 'react'
import {
  ArrowLeft,
  ArrowRight,
  Database,
  Download,
  FileCheck2,
  LockKeyhole,
  TriangleAlert,
} from 'lucide-react'
import { MaterialSide } from './BatchWizard'
import { Overlay, Spinner } from './common'
import { useAccess } from './Access'
import { batchApi, blankSource, count, type Material, type Sample } from './batch'
import { customer, columnNames, example, infer, template, type Config, type Preview } from './customer'

type Props = {
  project: string
  actor: string
  systems: string[]
  initial?: string
  collect?: { id: string; schema: string; tables: string[]; book: number }
  close: () => void
  saved: (id: string) => void
}

export function Findings({ info }: { info: Preview }) {
  const s = info.summary
  return (
    <>
      <div className="md-stats">
        {[
          ['源表', s.tables],
          ['字段', s.fields],
          ['新增', s.added],
          ['变更', s.modified],
          ['移除', s.removed],
          ['高风险变化', s.high],
        ].map(([label, n]) => (
          <div key={label}>
            <small>{label}</small>
            <b>{count(+n)}</b>
          </div>
        ))}
      </div>
      <small>
        读取 {count(s.rows)} 行，合并 {count(s.duplicates)} 行重复定义，忽略 {count(s.blanks)}{' '}
        行无有效列内容的记录。{s.keys} 个字段声明主键。
      </small>
      {!!s.invalid && (
        <div className="bw-error">
          <TriangleAlert size={16} />
          {count(s.invalid)} 行阻断，请修复后重新预检。{s.invalid > 25 && '列出前 25 行。'}
        </div>
      )}
      {info.errors.map((item, i) => (
        <div key={i} className="md-error">
          第 {item.line} 行　{item.message}
        </div>
      ))}
      {!!s.warnCount && (
        <details className="md-warnings">
          <summary>有 {count(s.warnCount)} 个字段的类型、含义、约束或 Mapping 名称上限需核实</summary>
          {info.warnings.map((item, i) => (
            <small key={i}>
              第 {item.line} 行　{item.field}　{item.message}
            </small>
          ))}
          {s.warnCount > 25 && <small>已列出前 25 项。</small>}
        </details>
      )}
      {info.duplicate ? (
        <div className="bw-note">字段定义和当前版本完全一致，无需重复归档。</div>
      ) : (
        !s.invalid && (
          <>
            <b>
              {info.parent ? '变化样本' : '首次登记样本'} · {info.samples.length} 项
            </b>
            <div className="bw-sample md-preview">
              <table>
                <thead>
                  <tr>
                    <th>表 / 字段</th>
                    <th>字段名称</th>
                    <th>变化</th>
                    <th>原数据类型</th>
                    <th>本版类型</th>
                    <th>检查结果</th>
                  </tr>
                </thead>
                <tbody>
                  {info.samples.map((v) => (
                    <tr key={v.table + '.' + v.field}>
                      <td>
                        {v.table}.{v.field}
                      </td>
                      <td>{v.name || '—'}</td>
                      <td>{v.status}</td>
                      <td>{v.old || '—'}</td>
                      <td>{v.type || '—'}</td>
                      <td title={v.reason} className={v.level === '高' ? 'md-danger' : ''}>
                        {v.reason}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="bw-note">
              <LockKeyhole size={15} />
              归档保留项目内原始文件和定义，其他项目不可直接检索。仅上传授权的数据字典，不使用含客户交易行的文件。
            </div>
          </>
        )
      )}
    </>
  )
}

export function CustomerImport({ project, actor, systems, initial, collect, close, saved }: Props) {
  const rights = useAccess()
  const [system, name] = useState(initial || '')
  const [operator, assign] = useState(actor)
  const [note, explain] = useState('')
  const [docs, update] = useState<Material[]>([])
  const [source, pick] = useState(blankSource)
  const [sample, preview] = useState<Sample>()
  const [columns, bind] = useState<Record<string, string>>({})
  const [fixed, single] = useState('')
  const [fillDown, cascade] = useState(false)
  const [busy, wait] = useState('')
  const [turn, bump] = useState(0)
  const [exercise, demo] = useState<File>()
  const [error, fail] = useState('')
  const [info, review] = useState<Preview>()
  const [ok, ack] = useState(false)
  const [removed, allow] = useState(false)
  const [missing, accept] = useState(false)
  useEffect(() => {
    let active = true
    batchApi<{ items: Material[] }>(project, 'materials')
      .then((r) => {
        if (active)
          update((previous) => [...previous, ...r.items.filter((d) => !previous.some((p) => p.id === d.id))])
      })
      .catch((e) => {
        if (active) fail(e.message)
      })
    return () => {
      active = false
    }
  }, [project])
  function ready(s?: Sample) {
    if (s !== undefined && s.source.id !== source.id) return
    preview(s)
    if (s && !sample) {
      const mapped = infer(s.headers)
      bind(mapped)
      if (!system.trim() && mapped.system && s.rows.length) {
        const index = s.headers.indexOf(mapped.system)
        const names = new Set(s.rows.map((r) => r.values[index]?.trim()).filter(Boolean))
        if (names.size === 1) name([...names][0])
      }
    }
  }
  function change(next: typeof source) {
    if (JSON.stringify(next) === JSON.stringify(source)) return
    preview(undefined)
    pick(next)
    single('')
    cascade(false)
    fail('')
  }
  async function sampleFile(second: boolean) {
    wait('sample')
    fail('')
    try {
      const f = await example(project, second)
      bump((v) => v + 1)
      demo(f)
      name('核心')
      change(blankSource())
      explain(second ? '合成演练 · 账户编号缩短，币种允许为空，科目改为业务编码' : '合成演练 · 首次导入')
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait('')
    }
  }
  const cfg: Config = {
    system,
    collect: collect?.id,
    source,
    columns,
    fixed: columns.table ? '' : fixed,
    fillDown: !!columns.table && fillDown,
  }
  async function submit() {
    wait(info ? 'save' : 'preview')
    fail('')
    try {
      if (info) {
        const r = await customer<{ id: string }>(project, 'save', {
          ...cfg,
          actor: operator,
          note,
          confirmed: ok,
          acceptRemoved: removed,
          acceptMissing: missing,
          token: info.token,
          parent: info.parent,
        })
        saved(r.id)
      } else {
        const detail = await customer<Preview>(project, 'preview', cfg)
        review(detail)
        ack(false)
        allow(false)
        accept(false)
      }
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait('')
    }
  }
  const canPreview = !!(
    system.trim() &&
    operator.trim() &&
    sample &&
    (collect || (columns.field && columns.type && (columns.table || fixed.trim())))
  )
  const canSave = !!(
    info &&
    (collect || !info.duplicate) &&
    (!info.coverage?.missing || missing) &&
    !info.summary.invalid &&
    (info.pendingMerge || removed || !info.summary.removed) &&
    ok
  )
  return (
    <Overlay
      title={
        <>
          <Database size={18} />{' '}
          {collect ? '采集回收 · ' + collect.id.slice(0, 10) : info ? '预检与归档' : '导入客户字典'}
        </>
      }
      size="results md-import"
      onClose={() => {
        if (!busy) close()
      }}
      footer={
        <>
          {error ? (
            <span className="bw-error" role="alert">
              {error}
            </span>
          ) : (
            <small>{info ? '2 / 2　预检与归档' : '1 / 2　选择材料与字段'}</small>
          )}
          <button
            className="secondary"
            disabled={!!busy}
            onClick={() => {
              if (info) {
                review(undefined)
                demo(undefined)
                fail('')
              } else close()
            }}
          >
            {info ? (
              <>
                <ArrowLeft size={14} />
                上一步
              </>
            ) : (
              '取消'
            )}
          </button>
          <button className="primary" onClick={submit} disabled={!!busy || !(info ? canSave : canPreview)}>
            {busy ? <Spinner /> : info ? <FileCheck2 size={15} /> : null}
            {info
              ? info.pendingMerge
                ? '登记本单回收'
                : collect
                  ? '验收回传'
                  : '确认归档 V' + info.version
              : collect
                ? '核验回传'
                : '预检字典'}
            {!info && <ArrowRight size={14} />}
          </button>
        </>
      }
    >
      <div className="bw bc-form md-form">
        {info ? (
          <>
            <div>
              <h3>
                {info.system} ·{' '}
                {info.pendingMerge
                  ? '本单待齐套合并'
                  : info.duplicate
                    ? '沿用 V' + (info.version - 1)
                    : '待归档 V' + info.version}
              </h3>
              <small>
                {operator}　{docs.find((d) => d.id === source.id)?.name}　{source.sheet} · 表头第{' '}
                {source.header} 行
              </small>
            </div>
            {info.pendingMerge && (
              <div className="gc-coverage">
                <b>本单已核验，等待同批其余采集单</b>
                <span>还剩 {info.remaining || 0} 张采集单未回收。全部回传后才会合并归档字典版本。</span>
              </div>
            )}
            {info.coverage && (
              <div className="gc-coverage">
                <b>取数引用核对{collect?.book ? ' · 工作簿 V' + collect.book : ''}</b>
                <span>
                  范围内匹配 {info.coverage.matched} 项 · 缺少 {info.coverage.missing} 项 · 沿用{' '}
                  {info.coverage.inherited} 项已有业务定义
                </span>
                {!!info.coverage.preserved && (
                  <small>
                    有 {info.coverage.preserved} 项列注释与业务定义不同，已保留原有定义。请核对原件。
                  </small>
                )}
                {!!info.coverage.missing && (
                  <small>
                    未找到的引用（前 18 项）　{info.coverage.examples.map((c) => c.join('.')).join('、')}
                  </small>
                )}
              </div>
            )}
            <Findings info={info} />
            {!info.summary.invalid && (collect || !info.duplicate) && (
              <>
                <label>
                  变更说明
                  <input
                    value={note}
                    maxLength={240}
                    onChange={(e) => explain(e.target.value)}
                    placeholder="如数据平台 3.2 接口变更"
                  />
                </label>
                {!!info.coverage?.missing && (
                  <label className="bw-check md-danger">
                    <input type="checkbox" checked={missing} onChange={(e) => accept(e.target.checked)} />
                    已知悉未匹配的取数字段，验收后仍需核查映射与权限
                  </label>
                )}
                {!!info.summary.removed && !info.pendingMerge && (
                  <label className="bw-check md-danger">
                    <input type="checkbox" checked={removed} onChange={(e) => allow(e.target.checked)} />
                    已确认本次为该系统完整清单，{info.summary.removed} 个旧字段在本版中移除
                  </label>
                )}
                <label className="bw-check">
                  <input type="checkbox" checked={ok} onChange={(e) => ack(e.target.checked)} />
                  {info.pendingMerge
                    ? '已核实本单回传与授权范围，同意先登记回收，待同批采集单齐后再合并验收'
                    : '已核实数据授权、字段对应及全量范围，同意保留字典版本'}
                </label>
              </>
            )}
          </>
        ) : (
          <>
            <div className="md-matrix">
              <label>
                源系统名称
                <input
                  required
                  disabled={!!collect}
                  value={system}
                  maxLength={64}
                  onChange={(e) => name(e.target.value)}
                  list="md-systems"
                  placeholder="与映射中的源系统一致"
                />
                <datalist id="md-systems">
                  {systems.map((v) => (
                    <option value={v} key={v} />
                  ))}
                </datalist>
              </label>
              <label>
                登记人
                <input
                  disabled={rights.team || !!busy}
                  maxLength={40}
                  value={operator}
                  onChange={(e) => assign(e.target.value)}
                />
              </label>
            </div>
            {collect ? (
              <div className="gc-coverage">
                <b>
                  {collect.schema} · {collect.tables.length} 张表
                </b>
                <small>上传本单 SQL 的完整查询结果，保留原始表头和任务编号。只接收已获授权的结构信息。</small>
              </div>
            ) : (
              <div className="md-actions">
                <small>每次只登记一个源系统的全量字典。</small>
                {project === 'huadong' && (
                  <button
                    className="link"
                    disabled={!!busy}
                    onClick={() => sampleFile(systems.includes('核心'))}
                  >
                    {systems.includes('核心') ? '载入合成变更' : '载入合成字典'}
                  </button>
                )}
                <button className="link" onClick={template}>
                  <Download size={14} />
                  下载模板
                </button>
              </div>
            )}
            <MaterialSide
              key={turn}
              caption="客户字典"
              ordinal={1}
              project={project}
              side="left"
              docs={docs}
              selected={source}
              initial={exercise}
              pick={change}
              sample={sample}
              ready={ready}
              uploaded={(item) => update((d) => [item, ...d.filter((v) => v.id !== item.id)])}
              loading={(v) => wait(v ? 'upload' : '')}
              locked={busy === 'preview'}
            />
            {sample && !collect && (
              <>
                <div className="md-actions">
                  <b>字典列对应</b>
                  <small>
                    已匹配 {Object.values(columns).filter(Boolean).length}{' '}
                    列，星号项必填。数字取精度，文本取字符长度。请核实物理名称。
                  </small>
                </div>
                <div className="md-matrix md-bindings">
                  {columnNames.map(([key, label]) => (
                    <label key={key}>
                      {label}
                      {['field', 'type'].includes(key) ? ' *' : ''}
                      <select
                        aria-label={'字典列 · ' + label}
                        value={columns[key] || ''}
                        onChange={(e) => bind({ ...columns, [key]: e.target.value })}
                      >
                        <option value="">
                          {key === 'table'
                            ? '使用固定表名'
                            : ['field', 'type'].includes(key)
                              ? '选择对应列'
                              : '不导入'}
                        </option>
                        {sample.headers.map((h) => (
                          <option key={h} disabled={h !== columns[key] && Object.values(columns).includes(h)}>
                            {h}
                          </option>
                        ))}
                      </select>
                    </label>
                  ))}
                </div>
                {!columns.table ? (
                  <label>
                    固定表名 *
                    <input
                      value={fixed}
                      onChange={(e) => single(e.target.value)}
                      placeholder="如 ODS.T_LEDGER"
                    />
                  </label>
                ) : (
                  <label className="bw-check">
                    <input type="checkbox" checked={fillDown} onChange={(e) => cascade(e.target.checked)} />
                    空白表名沿用上一行，仅用于连续合并表名的字典
                  </label>
                )}
              </>
            )}
          </>
        )}
      </div>
    </Overlay>
  )
}
