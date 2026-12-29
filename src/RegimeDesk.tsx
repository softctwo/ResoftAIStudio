import { useEffect, useMemo, useState } from 'react'
import { Download, Landmark, Play, ShieldCheck } from 'lucide-react'
import { Overlay, Spinner } from './common'
import { downloadRegime, regime, type Finding, type Index, type TableRow } from './regime'
import './regime.css'

type Props = {
  project: string
  close: () => void
}

export default function RegimeDesk({ project, close }: Props) {
  const [index, setIndex] = useState<Index>()
  const [catalog, setCatalog] = useState('ybt-2.0')
  const [query, setQuery] = useState('')
  const [picked, setPicked] = useState('T_1_1')
  const [kind, setKind] = useState('全国性银行')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [findings, setFindings] = useState<Finding[]>([])
  const [summary, setSummary] = useState('')
  const [drillMark, setDrillMark] = useState('')
  const [packText, setPackText] = useState('')

  const reload = () => {
    setBusy(true)
    return regime<Index>(project, 'index')
      .then(setIndex)
      .catch((e: Error) => setError(e.message))
      .finally(() => setBusy(false))
  }

  useEffect(() => {
    void reload()
  }, [project])

  const tables = useMemo(() => {
    if (!index) return []
    const rows: TableRow[] =
      catalog === 'ybt-2.0'
        ? index.tables
        : index.trustedTables.map((item) => ({
            catalog: 'trusted-2.0',
            code: '',
            table: item.table,
            label: item.label,
            domain: item.domain,
            fields: item.fields,
            schedule: {
              national: { load: '', freq: '', sla: '' },
              local: { load: '', freq: '', sla: '' },
              note: '',
            },
          }))
    const q = query.trim().toLowerCase()
    return rows.filter((item) => !q || `${item.code} ${item.table} ${item.label} ${item.domain}`.toLowerCase().includes(q))
  }, [index, catalog, query])

  const current = tables.find((item) => item.table === picked) || tables[0]

  async function run(op: string, args: object = {}) {
    setBusy(true)
    setError('')
    try {
      return await regime<Record<string, unknown>>(project, op, args)
    } catch (e) {
      setError((e as Error).message)
      return undefined
    } finally {
      setBusy(false)
    }
  }

  function showCheckResult(result: Record<string, unknown>, text: string, nextFindings: Finding[]) {
    const mark = result.drill ? String(result.drillMark || '') : ''
    setDrillMark(mark)
    setFindings(nextFindings)
    setSummary(mark ? `${mark}。${text}` : text)
  }

  return (
    <Overlay
      title={
        <>
          <Landmark size={19} />
          监管口径
        </>
      }
      onClose={close}
      size="results rg-window"
    >
      {error && <div className="rg-banner rg-error">{error}</div>}
      {index && (
        <div className="rg-banner">
          {index.notice || '内置目录为示例/非正式口径，不能代替银行现行有效制度。'}
          {index.adoption?.status === 'official'
            ? ` 当前项目已导入正式口径：${index.adoption.source} · ${index.adoption.versionDate}`
            : index.adoption?.status === 'sample'
              ? ' 当前项目仍使用示例/非正式口径，发布前须导入正式口径包。'
              : ''}
        </div>
      )}
      {index && <div className="rg-note">{index.crossSample}</div>}
      <div className="rg-actions">
        <textarea
          value={packText}
          onChange={(e) => setPackText(e.target.value)}
          placeholder='导入正式口径包 JSON，须含 source 与 versionDate，例如 {"title":"合成正式口径","source":"项目组确认的合成口径","versionDate":"2026-06-30","catalog":"ybt-2.0"}'
          rows={3}
        />
        <button
          className="secondary"
          onClick={() =>
            void run('import', { pack: packText }).then((result) => {
              if (!result) return
              setSummary(`已导入正式口径：${String(result.source)} · ${String(result.versionDate)}`)
              void reload()
            })
          }
        >
          导入正式口径包
        </button>
      </div>
      <div className="rg-toolbar">
        <button className={catalog === 'ybt-2.0' ? 'primary' : 'secondary'} onClick={() => setCatalog('ybt-2.0')}>
          一表通 2.0
        </button>
        <button
          className={catalog === 'trusted-2.0' ? 'primary' : 'secondary'}
          onClick={() => setCatalog('trusted-2.0')}
        >
          可信区 2.0
        </button>
        <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="搜索表号、表名或主题" />
        {busy && <Spinner />}
      </div>
      <div className="rg-actions">
        <button
          className="secondary"
          onClick={() =>
            void downloadRegime(project, 'standard', catalog, current ? [current.table] : undefined).then(() =>
              reload(),
            )
          }
        >
          <Download size={15} />
          下载当前表标准接口
        </button>
        <button
          className="secondary"
          onClick={() => void downloadRegime(project, 'standard', catalog).then(() => reload())}
        >
          下载全量标准接口
        </button>
        <button
          className="secondary"
          onClick={() =>
            void downloadRegime(project, 'mapping', catalog, current ? [current.table] : undefined).then(() =>
              reload(),
            )
          }
        >
          下载 Mapping 模板
        </button>
        <button
          className="secondary"
          onClick={() =>
            void downloadRegime(project, 'interview', catalog, current ? [current.table] : undefined).then(() =>
              reload(),
            )
          }
        >
          下载访谈模板
        </button>
        <button className="secondary" onClick={() => void downloadRegime(project, 'sample').then(() => reload())}>
          下载合成样例
        </button>
      </div>
      <div className="rg-grid">
        <div className="rg-list">
          {tables.map((item) => (
            <button
              key={item.table}
              className={current?.table === item.table ? 'on' : ''}
              onClick={() => setPicked(item.table)}
            >
              <b>{item.table}</b> {item.label}
              <div>
                {item.fields} 个字段
                {item.schedule.national.sla ? ` · ${item.schedule.national.freq} ${item.schedule.national.sla}` : ''}
              </div>
            </button>
          ))}
        </div>
        <div className="rg-panel">
          {current && (
            <>
              <h3>
                {current.table} {current.label}
              </h3>
              <p>
                {current.domain} · {current.fields} 个字段
              </p>
              {current.schedule.national.sla && (
                <table>
                  <thead>
                    <tr>
                      <th>机构类型</th>
                      <th>方式</th>
                      <th>频度</th>
                      <th>时效</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr>
                      <td>全国性银行</td>
                      <td>{current.schedule.national.load}</td>
                      <td>{current.schedule.national.freq}</td>
                      <td>{current.schedule.national.sla}</td>
                    </tr>
                    <tr>
                      <td>地方法人机构</td>
                      <td>{current.schedule.local.load}</td>
                      <td>{current.schedule.local.freq}</td>
                      <td>{current.schedule.local.sla}</td>
                    </tr>
                  </tbody>
                </table>
              )}
            </>
          )}
          <div className="rg-actions">
            <label>
              机构类型
              <select value={kind} onChange={(e) => setKind(e.target.value)}>
                <option>全国性银行</option>
                <option>地方法人机构</option>
              </select>
            </label>
            <button
              className="secondary"
              onClick={() =>
                void run('schedule', {
                  kind,
                  rows: [
                    { table: 'T_1_1', dataDate: '2026-11-30', submitDate: '2026-12-03' },
                    { table: 'T_1_3', dataDate: '2026-11-30', submitDate: '2026-12-03' },
                  ],
                }).then((result) => {
                  if (!result) return
                  showCheckResult(
                    result,
                    `报送安排核对 ${result.checked} 张表，异常 ${result.issues} 项。`,
                    (result.findings as Finding[]) || [],
                  )
                })
              }
            >
              <ShieldCheck size={15} />
              核对示例时效
            </button>
            <button
              className="secondary"
              onClick={() =>
                void run('inspect').then((result) => {
                  if (!result) return
                  showCheckResult(
                    result,
                    `资源层示例规则检出 ${result.issues} 项。`,
                    (result.findings as Finding[]) || [],
                  )
                })
              }
            >
              运行资源层规则
            </button>
            <button
              className="primary"
              onClick={() =>
                void run('journey').then((result) => {
                  if (!result) return
                  const inspect = result.inspect as { issues: number; findings: Finding[] }
                  const reconcile = result.reconcile as { issues: number }
                  showCheckResult(
                    result,
                    `${result.path}。规则异常 ${inspect.issues} 项，历史差异 ${reconcile.issues} 项。`,
                    inspect.findings || [],
                  )
                })
              }
            >
              <Play size={15} />
              跑通合成核对路径
            </button>
          </div>
          {drillMark && (
            <div className="rg-banner rg-drill" role="status">
              {drillMark}
            </div>
          )}
          {summary && <p>{summary}</p>}
          {!!findings.length && (
            <ul className="rg-findings">
              {findings.slice(0, 12).map((item, i) => (
                <li key={i}>
                  {item.level} · {item.table || item.rule || item.field} · {item.message}
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </Overlay>
  )
}
