import { useEffect, useState } from 'react'
import {
  ArrowRight,
  Braces,
  ChevronRight,
  CodeXml,
  Database,
  Download,
  FileCode2,
  FileSpreadsheet,
  FolderTree,
  Hash,
  KeyRound,
  LockKeyhole,
  ShieldCheck,
  Terminal,
} from 'lucide-react'
import { Overlay, Spinner } from './common'
import { useAccess } from './Access'
import { extract, exportFile, type Design, type Plan } from './extract'
import './postgres.css'
import { Controls } from './PgAssembly'

type File = { file: string; length: number; sha: string; text: string; limited: boolean }
type Preview = {
  program: string
  periodRows: number[]
  keys: string[]
  views: string[]
  metadata: Design['metadata']
  metaTag: string
  scripts: File[]
}
type Props = {
  actor: string
  project: string
  book: Design
  date: string
  plan: Plan
  locate?: (row: number) => void
  close: () => void
}
const descriptions: Record<string, string> = {
  '01_prepare.sql': '临时表与列定义',
  '02_inputs.sql': '来源与关联基数',
  '03_transform.sql': '映射与加工',
  '04_validate.sql': '目标数据校验',
  '05_output.sql': '通过后输出',
  'run.psql': '执行与回滚',
  'views.psql': '授权视图快照',
}
const names = ['SQL 预览', '字段契约', '执行说明'] as const
type Mode = (typeof names)[number] | '组合核验'
function SQL({ files, locate }: { files: File[]; locate?: Props['locate'] }) {
  const [wrap, switchWrap] = useState(true)
  const [key, select] = useState('03_transform.sql')
  const file = files.find((f) => f.file === key) || files[0]
  return (
    <div className="pg-code">
      <div className="pg-files">
        <h4>
          <FolderTree size={15} />
          工程脚本 · {files.length}
        </h4>
        {files.map((s) => (
          <button key={s.file} aria-pressed={key === s.file} onClick={() => select(s.file)}>
            <FileCode2 size={15} />
            <span>
              <b>{descriptions[s.file]}</b>
              <code>{s.file}</code>
            </span>
            <ChevronRight size={14} />
          </button>
        ))}
      </div>
      <div className="pg-editor">
        <div>
          <b>
            <CodeXml size={16} /> {file.file}
          </b>
          <small>{file.length.toLocaleString('zh-CN')} 字节</small>
          <button className="pg-wrap" aria-pressed={wrap} onClick={() => switchWrap((v) => !v)}>
            自动折行
          </button>
        </div>
        <pre className={wrap ? 'wrap' : ''} key={file.file} tabIndex={0} aria-label="脚本内容">
          {file.text
            .trimEnd()
            .split('\n')
            .map((s, i) => (
              <span key={i}>
                <i>{i + 1}</i>
                <code>
                  {s
                    .split(
                      /(\/\* [^*]* \*\/|'(?:[^']|'')*'|\b(?:ON|SELECT|CROSS|LEFT|JOIN|ORDER|BY|WHERE|FROM|CASE|WHEN|THEN|END|AS|ELSE|AND|OR|CREATE|TEMP|INSERT|TABLE|SET|ROLLBACK|BEGIN|INTO|LOCAL|NOT|NULL|IS|EXISTS|VALUES|LATERAL)\b)/g,
                    )
                    .map((part, j) =>
                      j % 2 && locate && part.startsWith('/*') && / · \d+ \*\/$/.test(part) ? (
                        <button
                          key={j}
                          className="pg-jump"
                          title="定位字段映射行"
                          onClick={() => locate(Number(part.split(' · ').pop()?.split(' ')[0]))}
                        >
                          {part}
                        </button>
                      ) : j % 2 ? (
                        <em
                          key={j}
                          className={part.startsWith('/*') ? 'comment' : part.startsWith("'") ? 'value' : ''}
                        >
                          {part}
                        </em>
                      ) : (
                        part
                      ),
                    )}
                </code>
              </span>
            ))}
        </pre>
        <div>
          <Hash size={13} />
          <small title={file.sha}>
            {file.limited ? '长脚本仅预览前 64,000 字符 · ' : ''}SHA-256　{file.sha}
          </small>
        </div>
      </div>
    </div>
  )
}

function Contract({ plan: p, data: d, locate }: { plan: Plan; data: Preview; locate?: Props['locate'] }) {
  return (
    <div className="pg-contract">
      <h4>
        <Database size={16} /> 来源字段与视图
      </h4>
      <small>视图另需提供唯一正整数 rp_order。编号与来源契约逐列对应。</small>
      {p.sources.map((source, i) => (
        <section key={source.key}>
          <div>
            <b>
              {source.role} · {source.table}
            </b>
            <code>source_{i + 1}.csv</code>
            <code>{d.views[i]}</code>
          </div>
          {source.join.length > 0 && <small>关联条件　{source.join.join(' = ')}</small>}
          <div className="pg-fields">
            {source.fields.map((name, n) => (
              <span key={name}>
                <code>c{String(n + 1).padStart(3, '0')}</code>
                {name}
              </span>
            ))}
          </div>
        </section>
      ))}
      <h4>
        <FileSpreadsheet size={16} /> 目标字段 · {p.target}
      </h4>
      <div className="pg-table">
        <table>
          <thead>
            <tr>
              {['映射行', '来源字段', '加工规则', '目标列', '目标字段', '类型'].map((k) => (
                <th key={k}>{k}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {p.mappings.map((m, i) => (
              <tr key={m.rowNo}>
                <td>
                  {locate ? (
                    <button
                      aria-label={'定位映射第 ' + m.rowNo + ' 行'}
                      className="link"
                      onClick={() => locate(m.rowNo)}
                    >
                      {m.rowNo}
                      <ChevronRight size={12} />
                    </button>
                  ) : (
                    m.rowNo
                  )}
                </td>
                <td>
                  {[m.sourceTable, m.sourceField].filter(Boolean).join('.') ||
                    (p.terms?.some((x) => x.target === m.targetField) ? '参见组合核验' : '—')}
                </td>
                <td>{d.periodRows.includes(m.rowNo) ? '动态报告日' : m.rule}</td>
                <td>f{String(i + 1).padStart(3, '0')}</td>
                <td>
                  {d.keys.includes(m.targetField) && <KeyRound size={13} />}
                  {m.targetField}
                </td>
                <td>{m.targetType}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}
function Guide({ day, combined }: { day: string; combined?: boolean }) {
  const [views, switchMode] = useState(false)
  return (
    <div className="pg-guide">
      <h4>
        <Terminal size={16} />
        在客户批准的环境中执行
      </h4>
      <p>
        确认 Python 3.10+、psql 16+ 和 UTF-8 PostgreSQL 16+。使用 DBA 批准的 libpq
        连接配置，权限限定在连接、创建临时对象和读取已授权视图。工作台不收集数据库口令。
      </p>
      <div className="pg-method">
        <button aria-pressed={!views} onClick={() => switchMode(false)}>
          本地 CSV
        </button>
        <button aria-pressed={views} onClick={() => switchMode(true)}>
          授权视图
        </button>
      </div>
      <p>
        {views
          ? '请 DBA 按字段契约建立只读视图，限定允许取出的范围。核实模式名后替换 approved_views。程序在同一个只读事务中读取指定列，会在运行主机暂存快照。'
          : '按模板准备 inputs/source_1.csv 等 UTF-8 文件，第一行为列名，保留前导零。程序会将所选列发送到已配置的实例，请先确认数据授权。'}
      </p>
      <pre>
        python3 run.py {views ? '--source-schema approved_views' : '--source-dir inputs'} --date {day} --out
        check-01
      </pre>
      <h4>
        <ShieldCheck size={16} />
        核对结果文件
      </h4>
      <p>执行后在「源表联调 → 工程回执」中选择回执 JSON 及对应的结果或异常底稿。</p>
      <dl>
        <dt>退出码 0</dt>
        <dd>
          逐行核对通过，检查 <code>output.csv</code> 及回执 <code>receipt.json</code>
          。原始值按文本导入，禁止直接执行可能触发公式的内容。
          {combined && (
            <p>
              执行机保留 <code>contributions.zip</code>。先用 links.csv 将主表原行对应到各路组首行，再看
              subtotals.csv 的带符号贡献、members.csv 的原行和 outside.csv
              的选外行。工作台接收结果和回执，核查包留在现场。
            </p>
          )}
        </dd>
        <dt>退出码 2</dt>
        <dd>
          检查拦截，先看合并后的 <code>triage.csv</code>，再用 <code>issues.csv</code> 对照两个引擎的记录。
        </dd>
        <dt>退出码 1</dt>
        <dd>执行失败或结果不同，请先修正。复测指定新的输出目录。</dd>
      </dl>
    </div>
  )
}

export default function PostgresDesk({ actor, project, book, date, plan, close, locate }: Props) {
  const access = useAccess()
  const [preview, set] = useState<Preview>()
  const tabs: readonly Mode[] = plan.combined ? ['组合核验', ...names] : names
  const [mode, show] = useState<Mode>(tabs[0])
  const [confirmed, accept] = useState(false)
  const [busy, wait] = useState(false)
  const [error, fail] = useState('')
  const [ready, done] = useState(false)
  const args = { scene: plan.id, version: book.version, date }
  useEffect(() => {
    let live = true
    set(undefined)
    fail('')
    accept(false)
    done(false)
    extract<Preview>(project, 'pgPreview', args)
      .then((d) => {
        if (live) set(d)
      })
      .catch((e) => {
        if (live) fail(e.message)
      })
    return () => {
      live = false
    }
  }, [project, plan.id, book.version, date])
  const can = access.can('internal')
  async function download() {
    if (!preview || !confirmed) return
    wait(true)
    fail('')
    try {
      await exportFile(project, 'pgPackage', { ...args, actor, confirmed, program: preview.program })
      done(true)
      show('执行说明')
      accept(false)
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  return (
    <Overlay
      title={
        <>
          <Database size={18} />
          PostgreSQL 取数工程
        </>
      }
      size="results pg-window"
      onClose={() => {
        if (!busy) close()
      }}
      footer={
        <>
          {error ? (
            <span role="alert">{error}</span>
          ) : ready ? (
            <small>工程已生成，请在授权环境解压。</small>
          ) : can ? (
            <label>
              <input
                type="checkbox"
                checked={confirmed}
                disabled={!preview || busy}
                onChange={(e) => accept(e.target.checked)}
              />
              已确认工程、码表和元数据仅在本项目授权范围使用
            </label>
          ) : (
            <small>
              <LockKeyhole size={14} />
              下载需要内部底稿权限
            </small>
          )}
          <button className="secondary" onClick={close} disabled={busy}>
            {ready ? '完成' : '关闭预览'}
          </button>
          {can && !ready && (
            <button className="primary" disabled={busy || !confirmed || !preview} onClick={download}>
              {busy ? <Spinner /> : <Download size={15} />}下载 PostgreSQL 工程
            </button>
          )}
        </>
      }
    >
      <section className="pg-heading">
        <div>
          <b>
            {plan.id} · {plan.label || plan.name}
          </b>
          <ArrowRight size={15} />
          <code>{plan.target}</code>
          <span>
            V{book.version} · {date}
          </span>
        </div>
        <small>
          {plan.sources.length} 张来源表　·　{plan.total} 个目标字段　·　{preview?.keys.length || 0}{' '}
          个主键列　·　{preview?.metadata.length || 0} 份字典　·　{plan.warnings} 项提示
        </small>
      </section>
      {preview ? (
        <>
          <nav className="pg-nav" aria-label="工程核对">
            {tabs.map((t) => (
              <button key={t} aria-pressed={mode === t} onClick={() => show(t)}>
                {t}
              </button>
            ))}
            <small title={preview.program}>
              <Braces size={14} />
              工程摘要 {preview.program.slice(0, 14)}
            </small>
          </nav>
          {mode === '组合核验' ? (
            <Controls plan={plan} />
          ) : mode === 'SQL 预览' ? (
            <SQL files={preview.scripts} locate={locate} />
          ) : mode === '字段契约' ? (
            <Contract plan={plan} data={preview} locate={locate} />
          ) : (
            <Guide day={date} combined={plan.combined} />
          )}
          <div className="pg-foot">
            <ShieldCheck size={15} />
            临时表计算 · 结果逐列复算 · 不写入正式业务表
          </div>
        </>
      ) : !error ? (
        <div className="pg-guide">
          <Spinner />
        </div>
      ) : null}
    </Overlay>
  )
}
