import { useState, useEffect } from 'react'
import {
  Archive,
  ChevronRight,
  Database,
  FolderOpen,
  FileCheck2,
  HardDrive,
  LockKeyhole,
  RotateCcw,
  ShieldCheck,
} from 'lucide-react'
import { Overlay, Spinner } from './common'
import './vault.css'

const modes = {
  check: {
    label: '资产检查',
    icon: ShieldCheck,
    verb: '开始检查',
    summary: '检查当前主库、台账登记的原始材料和每次运行的结果文件。核验每项摘要，检查期间请勿增删材料。',
  },
  create: {
    label: '加密备份',
    icon: Archive,
    verb: '选择存放位置',
    summary: '保存整个本机工作区。包含所有项目、客户数据和内部知识，请存放到有访问控制的独立位置。',
  },
  verify: {
    label: '验证备份',
    icon: FileCheck2,
    verb: '选择备份验证',
    summary: '核对加密文件、主库和登记的每项材料，查看归档时的资产数量。验证完成后清理临时文件。',
  },
  restore: {
    label: '恢复副本',
    icon: RotateCcw,
    verb: '选择备份恢复',
    summary: '选择来源可信、已获授权的本机备份。校验通过后在本机生成独立工作区，原工作区保留。',
  },
}
type Op = keyof typeof modes
type Progress = { phase: string; current?: number; total?: number }
type Details = {
  created: number
  size: number
  files: number
  encryptedSize?: number
  counts: Record<string, number> & { team: boolean }
}
type List = { items: { id: string; name: string }[]; current: string; next: string; external: boolean }
type Answer = {
  list?: List
  details?: Details
  error?: string
  canceled?: boolean
  label?: string
  copyId?: string
}
declare global {
  interface Window {
    regpilotVault?: {
      workspaces: () => Promise<Answer>
      select: (id: string) => Promise<Answer>
      reveal: (id: string) => Promise<Answer>
      run: (op: Op, password: string) => Promise<Answer>
      subscribe: (fn: (x: Progress) => void) => () => void
    }
  }
}
const phaseTitle: Record<string, string> = {
  key: '派生密钥',
  snapshot: '核查主库与关联',
  files: '核对材料与证据',
  authenticate: '读取加密文件',
  inventory: '确认台账',
  verify: '复查每项登记文件',
  start: '等待本机确认',
}
const results: Record<Op, string> = {
  check: '工作区检查通过',
  create: '加密备份已保存',
  restore: '已恢复为独立副本',
  verify: '备份验证通过',
}
const groups = [
  ['projects', '项目'],
  ['tasks', '实施任务'],
  ['issues', '问题记录'],
  ['books', '映射版本'],
  ['rules', '发文要求'],
  ['dictionaries', '客户字典版本'],
  ['materials', '登记材料'],
  ['extracts', '联调结果'],
  ['quality', '测试结果'],
  ['reconciliation', '比对结果'],
  ['deliveries', '交接清单'],
  ['releases', '发布记录'],
]
const pretty = (bytes: number) =>
  bytes >= 1024 ** 3
    ? (bytes / 1024 ** 3).toFixed(2) + ' GiB'
    : bytes >= 1024 ** 2
      ? (bytes / 1024 ** 2).toFixed(1) + ' MiB'
      : Math.ceil(bytes / 1024) + ' KiB'
const commands: Record<Op, string> = {
  check: 'python3 -m server.vault check --data "$DATA"',
  create: 'python3 -m server.vault create --data "$DATA" --file "$ARCHIVE"',
  verify: 'python3 -m server.vault verify --file "$ARCHIVE"',
  restore: 'python3 -m server.vault restore --file "$ARCHIVE" --to "$NEW_DIR"',
}

function Summary({ op, details, label }: { op: Op; details: Details; label?: string }) {
  return (
    <section className="vt-result" role="status">
      <strong>
        <FileCheck2 size={17} />
        {results[op]}
      </strong>
      {label && <small>{label}</small>}
      <small>
        {new Date(details.created * 1000).toLocaleString('zh-CN', { hour12: false })}　·　{details.files}{' '}
        个文件　·　原始 {pretty(details.size)}
        {details.encryptedSize ? '　·　备份 ' + pretty(details.encryptedSize) : ''}
      </small>
      <div className="vt-counters">
        {groups.map(([key, title]) => (
          <div key={key}>
            <span>{title}</span>
            <strong>{details.counts[key].toLocaleString()}</strong>
          </div>
        ))}
      </div>
      {op === 'create' && <small>请分开保管口令与文件。可在「验证备份」独立复查保存的副本。</small>}
      {op === 'restore' && <small>已生成新副本。可在「本机工作区」选择下次启动使用的目录。</small>}
      {details.counts.team && <small>团队工作区需要服务器管理员执行恢复，并重新签发成员凭证。</small>}
    </section>
  )
}
export default function VaultDesk({ close, unsaved }: { close: () => void; unsaved: boolean }) {
  const api = window.regpilotVault
  const [list, setList] = useState<List>()
  const [op, set] = useState<Op>('check')
  const [answer, show] = useState<Answer>()
  const [busy, working] = useState(false)
  const [progress, step] = useState<Progress>()
  const [error, fail] = useState('')
  const [password, type] = useState('')
  const [duplicate, repeat] = useState('')
  const [confirmed, confirm] = useState(false)
  const [expanded, expand] = useState(false)
  const mode = modes[op]
  const number = Array.from(password.trim()).length
  const allowed =
    op === 'check' ||
    (number >= 12 &&
      Array.from(password).length <= 256 &&
      (op !== 'create' || duplicate === password) &&
      (['create', 'restore'].includes(op) ? confirmed : true))
  const take = (response: Answer) => {
    if (response.list) setList(response.list)
    if (response.error) fail(response.error)
  }
  useEffect(() => {
    if (!api) return
    api
      .workspaces()
      .then(take)
      .catch(() => fail('读取工作区列表失败，请检查本机设置'))
    return api.subscribe(step)
  }, [api])
  function clear() {
    type('')
    repeat('')
    confirm(false)
  }
  function change(next: Op) {
    if (next === op || busy) return
    clear()
    fail('')
    show(undefined)
    set(next)
  }
  async function operate() {
    if (!api || busy || !allowed) return
    fail('')
    show(undefined)
    working(true)
    step({ phase: 'start' })
    const secret = password
    clear()
    try {
      const result = await api.run(op, secret)
      take(result)
      if (result.details) show(result)
      if (result.copyId) {
        take(await api.workspaces())
        expand(true)
      }
    } catch {
      fail('本机操作未完成，请核对目录和口令')
    } finally {
      working(false)
      step(undefined)
    }
  }
  async function select(id: string, reveal = false) {
    if (!api || busy) return
    working(true)
    fail('')
    try {
      take(await (reveal ? api.reveal(id) : api.select(id)))
    } catch {
      fail('无法查看或选择此目录')
    } finally {
      working(false)
    }
  }
  const status = progress
    ? (phaseTitle[progress.phase] || '处理中') +
      (progress.total ? '　' + (progress.current || 0) + ' / ' + progress.total : '')
    : ''
  return (
    <Overlay
      title={
        <>
          <HardDrive size={21} />
          工作区备份与恢复
        </>
      }
      size="vt-window"
      onClose={() => {
        if (!busy) close()
      }}
      footer={
        <>
          {error && (
            <span role="alert" className="vt-error">
              {error}
            </span>
          )}
          {busy && (
            <span className="vt-wait">
              <Spinner />
              {status || '正在检查工作区'}
            </span>
          )}
          <button className="secondary" onClick={close} disabled={busy}>
            返回
          </button>
          {api && (
            <button
              className="primary"
              disabled={busy || !allowed || !list || (op === 'restore' && list.external)}
              onClick={operate}
            >
              {mode.verb}
            </button>
          )}
        </>
      }
    >
      <div className="vt-layout">
        <div className="vt-left">
          <div className="vt-scope">
            <Database size={18} />
            {api ? '本机沙箱' : '服务器管理'}
          </div>
          <div className="vt-links">
            {(Object.keys(modes) as Op[]).map((k) => {
              const Icon = modes[k].icon
              return (
                <button key={k} onClick={() => change(k)} disabled={busy} className={k === op ? 'on' : ''}>
                  <Icon size={16} />
                  {modes[k].label}
                </button>
              )
            })}
          </div>
          <small>涵盖整个工作区。客户资料仅限授权环境保存和恢复。</small>
        </div>
        <section className="vt-content">
          <h3>{mode.label}</h3>
          <p>{mode.summary}</p>
          {api ? (
            <>
              <div className="vt-locations">
                <button
                  className="vt-toggle"
                  onClick={() => expand(!expanded)}
                  disabled={busy}
                  aria-expanded={expanded}
                >
                  <FolderOpen size={16} />
                  本机工作区 <span>{list?.items.find((v) => v.id === list.current)?.name || '读取中'}</span>
                  <ChevronRight size={14} />
                </button>
                {expanded && list && (
                  <div className="vt-choose">
                    {list.items.map((item) => (
                      <div key={item.id}>
                        <span>
                          {item.name}
                          {list.current === item.id && <b>使用中</b>}
                          {list.next === item.id && list.current !== list.next && <b>下次启动</b>}
                        </span>
                        <button className="link" onClick={() => select(item.id, true)} disabled={busy}>
                          定位
                        </button>
                        {list.next !== item.id && !list.external && (
                          <button className="link" disabled={busy} onClick={() => select(item.id)}>
                            {list.current === item.id ? '取消切换' : '下次启用'}
                          </button>
                        )}
                      </div>
                    ))}
                  </div>
                )}
                {list && list.current !== list.next && (
                  <small className="vt-saved">
                    切换已登记。保存工作并在任务结束后退出应用，下次启动生效。
                  </small>
                )}
              </div>
              {unsaved && (
                <div className="vt-error">有工作簿改动尚未保存，检查与备份只包含已归档的版本。</div>
              )}
              {op !== 'check' && !(op === 'restore' && list?.external) && !busy && (
                <div className="vt-keys">
                  <label>
                    {op === 'create' ? '设置备份口令' : '备份口令'}
                    <input
                      autoComplete="new-password"
                      type="password"
                      maxLength={512}
                      value={password}
                      placeholder="至少 12 个字符"
                      onChange={(e) => type(e.target.value)}
                    />
                  </label>
                  {op === 'create' && (
                    <label>
                      再次输入口令
                      <input
                        type="password"
                        autoComplete="new-password"
                        maxLength={512}
                        value={duplicate}
                        onChange={(e) => repeat(e.target.value)}
                      />
                    </label>
                  )}
                  {password && number < 12 && <small>还需 {12 - number} 个字符</small>}
                  {password && duplicate && password !== duplicate && <small>两次口令不一致</small>}
                  {['create', 'restore'].includes(op) && (
                    <label className="vt-ack">
                      <input
                        type="checkbox"
                        checked={confirmed}
                        onChange={(e) => confirm(e.target.checked)}
                      />
                      {op === 'create'
                        ? '口令已另行保存，遗失后无法找回备份内容'
                        : '已确认备份来源、客户数据授权及本机存储空间'}
                    </label>
                  )}
                </div>
              )}
              {op === 'restore' && list?.external && (
                <small>当前由管理员固定了数据目录，恢复请使用服务器命令。</small>
              )}
              {busy && progress?.total ? (
                <progress aria-label="已完成" max={progress.total} value={progress.current || 0} />
              ) : null}
              {answer?.details && <Summary op={op} details={answer.details} label={answer.label} />}
              {!answer?.details && (
                <div className="vt-limits">
                  <LockKeyhole size={16} />
                  <div>
                    原始材料、任务、问题、项目知识、映射和联调证据随主库保存。
                    <small>
                      未提交的修改、原始 PDF、外部制品和连接密钥不包含在内。恢复后需重新预检远程发布。
                    </small>
                  </div>
                </div>
              )}
            </>
          ) : (
            <>
              <div className="vt-guide">
                <strong>在沙箱服务器本机操作</strong>
                <small>
                  在已解压的服务目录中，由管理员设置数据目录 DATA、备份文件 ARCHIVE 和不存在的目标目录
                  NEW_DIR。
                </small>
                <code>{commands[op]}</code>
                <p>
                  工作台网页不提供整库下载。加密文件操作需要 Node.js 22.13+，终端交互输入口令。打包的 Mac
                  本地模式可直接使用图形界面。
                </p>
                {op === 'restore' && (
                  <small>
                    恢复后旧会话、成员凭证及 SSH 预检失效。团队管理员先执行 python3 -m server.team rotate
                    --data "$NEW_DIR"，再重新分发凭证。
                  </small>
                )}
              </div>
            </>
          )}
        </section>
      </div>
    </Overlay>
  )
}
