import { useState, type ReactNode } from 'react'
import { ArrowLeft, FileCheck2, LockKeyhole, CopyPlus, Download, FileBadge2 } from 'lucide-react'
import { DossierReceipt } from './DossierReceipt'
import { Overlay, Spinner } from './common'
import { useAccess } from './Access'
import { FolioReader } from './FolioReader'
import { getOffice } from './folio'
import { formatTime } from './domain'
import {
  badge,
  download,
  label,
  readiness,
  reference,
  request,
  type Checked,
  type DeskProps,
  type Detail,
  type Form,
  type Issue,
  type Listing,
  type Scope,
} from './dossier'

export function IssueRows({
  items,
  total,
  visit,
}: {
  items: Issue[]
  total: number
  visit?: DeskProps['visit']
}) {
  const [row, turn] = useState(0)
  return (
    <>
      <div className="qa-bar">
        <p>
          未关闭 {total} 项{total > items.length ? '，此处仅展示优先级靠前的 ' + items.length + ' 项' : ''}。
        </p>
        {items.length > 25 && (
          <div className="qa-line">
            <button className="link" disabled={!row} onClick={() => turn(row - 25)}>
              上一页
            </button>
            {row + 1} – {Math.min(items.length, row + 25)}
            <button className="link" disabled={row + 25 >= items.length} onClick={() => turn(row + 25)}>
              下一页
            </button>
          </div>
        )}
      </div>
      <div className="qa-scroll ds-small" key={row}>
        <table>
          <thead>
            <tr>
              <th>优先级</th>
              <th>问题</th>
              <th>类别</th>
              <th>责任人</th>
              <th>计划日期</th>
              <th>状态</th>
            </tr>
          </thead>
          <tbody>
            {items.slice(row, row + 25).map((x) => (
              <tr key={x.id}>
                <td>
                  <span
                    className={
                      'qa-tag ' + (x.priority === '高' ? 'bad' : x.priority === '中' ? 'watch' : 'hold')
                    }
                  >
                    {x.priority}
                  </span>
                </td>
                <td>
                  {visit ? (
                    <button className="link ds-break" onClick={() => visit({ kind: 'case', id: x.id })}>
                      {x.title}
                    </button>
                  ) : (
                    x.title
                  )}
                </td>
                <td>{x.category}</td>
                <td>{x.owner || '待分派'}</td>
                <td>{x.due || '待定'}</td>
                <td>{x.status}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  )
}

function Overview({ data, labels }: { data: Checked | Detail; labels: Listing['labels'] }) {
  const { info: s, public: out } = data
  const opened = 'token' in data ? data.open : data.info.open
  const [section, view] = useState(0)
  return (
    <>
      <div className="qa-bar">
        <div>
          <h2>{s.title}</h2>
          <p>
            {s.stage}　·　{label(s.scope)}　·　{s.items.length} 份成果
          </p>
        </div>
        <div className="qa-line">
          {s.sample && <span className="qa-tag watch">含合成演练</span>}
          <span className={'qa-tag ' + (s.blocks.length ? 'bad' : 'ok')}>阻断 {s.blocks.length}</span>
          <span className={'qa-tag ' + (s.warnings.length ? 'watch' : 'hold')}>提示 {s.warnings.length}</span>
        </div>
      </div>
      {s.blocks.length > 0 && (
        <div className="qa-warn ds-notes">
          <b>未满足交付条件，仅可内部移交</b>
          <p>客户摘要须先处理下列阻断项。内部移交可以继续，但须写明负责人、下一步和计划日期。</p>
          {s.blocks.map((x, i) => (
            <p key={i}>{x}</p>
          ))}
        </div>
      )}
      {!!s.warnings.length && (
        <div className="qa-note ds-notes">
          {s.warnings.map((x, i) => (
            <p key={i}>{x}</p>
          ))}
        </div>
      )}
      {s.note && (
        <div className="ds-internal">
          <b>
            <LockKeyhole size={13} />
            内部交接说明
          </b>
          <p>{s.note}</p>
        </div>
      )}
      {s.folio && <FolioReader data={s.folio} stamp={'digest' in data ? data.digest : undefined} />}
      <div className="qa-tabs">
        <div>
          <button className={section === 0 ? 'selected' : ''} onClick={() => view(0)}>
            成果索引 · {s.items.length}
          </button>
          <button className={section === 1 ? 'selected' : ''} onClick={() => view(1)}>
            遗留问题 · {s.counts.open}
          </button>
          {'events' in data && (
            <button className={section === 2 ? 'selected' : ''} onClick={() => view(2)}>
              交接记录 · {data.count}
            </button>
          )}
        </div>
      </div>
      {section === 0 ? (
        <div className="qa-scroll ds-small">
          <table>
            <thead>
              <tr>
                <th>工作项</th>
                <th>所选成果 · 版本</th>
                <th>核对结果</th>
                <th>状态</th>
                <th>成果指纹</th>
              </tr>
            </thead>
            <tbody>
              {s.items.map((x) => (
                <tr key={x.key}>
                  <td>{labels[x.kind]}</td>
                  <td>
                    <b>{x.title}</b>
                    <div>{x.revision}</div>
                  </td>
                  <td>{x.summary}</td>
                  <td>
                    <span className={badge(readiness(x))}>{readiness(x)}</span>
                  </td>
                  <td>
                    <code title={x.digest}>{x.digest.slice(0, 12)}</code>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : section === 1 ? (
        <IssueRows items={opened} total={s.counts.open} />
      ) : (
        'events' in data && (
          <>
            <div className="qa-scroll ds-small">
              <table>
                <thead>
                  <tr>
                    <th>时间</th>
                    <th>操作人</th>
                    <th>动作</th>
                    <th>记录</th>
                  </tr>
                </thead>
                <tbody>
                  {data.events.map((e, i) => (
                    <tr key={i}>
                      <td>{formatTime(e.created)}</td>
                      <td>{e.actor}</td>
                      <td>{e.state}</td>
                      <td>{e.note}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <small>清单 SHA-256　{data.digest}</small>
          </>
        )
      )}
      {out && (
        <div className="ds-public">
          <h3>
            <FileBadge2 size={17} />
            客户可见内容　{out.sample ? '合成演练 · 仅供培训' : '项目交接摘要'} · {out.stage}
          </h3>
          <p>
            本次选择 {out.amount} 份成果，共 {out.coverage.length} 类。只统计下列交接范围。
          </p>
          <div className="qa-line">
            {out.coverage.map((g) => (
              <b key={g.label}>
                {g.label}　{g.amount}
              </b>
            ))}
          </div>
          <p>
            项目累计记录 {out.total} 项问题，未关闭 {out.open} 项，其中高优先级 {out.high} 项。
          </p>
          <p>{out.warnings ? '含遗留说明' : '未发现清单阻断项'}</p>
          <p>{out.note || '无补充说明'}</p>
          <small>
            摘要编号 {out.ref}　客户版另含签字栏。内部标题、意见、清单明细、原表和人员姓名不会自动带出。
          </small>
        </div>
      )}
    </>
  )
}

type Active = { checked: Checked; form: Form } | { detail: Detail }
type Props = {
  visit: DeskProps['visit']
  project: string
  actor: string
  labels: Listing['labels']
  current: Active
  close: () => void
  reload: (id: string) => void
  copy: (d: Detail) => void
}
export function DossierReview({ project, actor, labels, current, close, reload, copy, visit }: Props) {
  const [receipt, register] = useState(false)
  const access = useAccess()
  const saved = 'detail' in current
  const d = saved ? current.detail : null
  const prep = saved ? null : current.checked
  const [busy, wait] = useState(false)
  const [error, fail] = useState('')
  const [agree, confirm] = useState(false)
  const [publicAck, ack] = useState(false)
  const [op, action] = useState('')
  const [comment, type] = useState('')
  const words: Record<string, string> = {
    sign: '确认复核',
    return: '退回修改',
    withdraw: '撤回',
    revoke: '作废',
    internal: '下载内部底稿',
    client: '下载客户摘要',
  }
  const signing = d?.state === '待复核'
  const fresh = !d?.differences.length
  const locked = !!d && (!fresh || d.state !== '已复核')
  const downloading = op === 'client' || op === 'internal'
  const canCheck = access.can('accept') && !d?.mine
  const clientStandalone = d?.info.scope === 'client' && !access.team
  const canSign = canCheck && !clientStandalone
  async function perform() {
    if (busy) return
    fail('')
    wait(true)
    try {
      if (!saved) {
        const r = await request<{ id: string }>(project, 'submit', {
          ...current.form,
          actor,
          token: current.checked.token,
          confirmed: agree,
          publicConfirmed: publicAck,
          projectConfirmed: current.form.projectConfirmed,
        })
        reload(r.id)
      } else {
        const row = current.detail
        if (downloading) await download(project, actor, row, op as Scope)
        else await request(project, op, { actor, ...reference(row), confirmed: agree, comment })
        reload(row.id)
      }
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  async function proofCopy() {
    if (saved || busy) return
    wait(true)
    fail('')
    try {
      await getOffice(project, actor, 'draftZip', {
        ...current.form,
        token: current.checked.token,
        confirmed: true,
      })
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  function act(name: string) {
    action(name)
    type('')
    fail('')
    confirm(false)
  }
  function btn(key: string, main = false, icon?: ReactNode) {
    return (
      <button className={main ? 'primary' : 'secondary'} onClick={() => act(key)}>
        {icon}
        {words[key]}
      </button>
    )
  }
  let footer: ReactNode
  if (prep) {
    footer = (
      <>
        <button className="secondary" disabled={busy} onClick={close}>
          <ArrowLeft size={14} />
          返回调整
        </button>
        {prep.info.folio && access.can('internal') && (
          <button className="secondary" disabled={busy} onClick={proofCopy}>
            下载内部校样
          </button>
        )}
        <button
          className="primary"
          disabled={busy || !!prep.errors.length || !agree || (!!prep.public && !publicAck)}
          onClick={perform}
        >
          {busy ? <Spinner /> : <FileCheck2 size={16} />}提交复核
        </button>
      </>
    )
  } else if (op) {
    footer = (
      <>
        <button className="secondary" disabled={busy} onClick={() => act('')}>
          取消操作
        </button>
        <button
          className="primary"
          disabled={busy || (!downloading && !comment.trim()) || ((op === 'sign' || downloading) && !agree)}
          onClick={perform}
        >
          {busy && <Spinner />}
          {words[op]}
        </button>
      </>
    )
  } else if (d) {
    footer = (
      <>
        {access.can('analysis') && (
          <button className="secondary" onClick={() => copy(d)}>
            <CopyPlus size={15} />
            按现版重编
          </button>
        )}
        {signing && access.can('analysis') && (d.mine || !access.team) && btn('withdraw')}
        {signing && canCheck && btn('return')}
        {signing && canSign && fresh && btn('sign', true, <FileCheck2 size={15} />)}
        {d.state === '已复核' && access.can('accept') && btn('revoke')}
        {!locked && access.can('internal') && btn('internal', !d.public, <Download size={15} />)}
        {!locked && d.public && access.can('handover') && btn('client', true, <Download size={15} />)}
        {d.state === '已复核' &&
          !d.receipt &&
          d.public &&
          d.events.some((e) => e.state === '导出摘要') &&
          access.can('handover') && (
            <button className="primary" onClick={() => register(true)}>
              登记客户回执
            </button>
          )}
        <button className="secondary" onClick={close}>
          完成
        </button>
      </>
    )
  }
  if (receipt && d)
    return (
      <DossierReceipt project={project} actor={actor} d={d} close={() => register(false)} saved={reload} />
    )
  return (
    <Overlay
      title={d ? '交接单 #' + d.number + ' · ' + d.state : '核对交接范围'}
      size="qa-wizard ds-dialog"
      onClose={() => !busy && close()}
      footer={footer}
    >
      <div className="qa qa-stack">
        {d && (
          <div className="qa-bar">
            <small>
              {d.actor} 提交 · {formatTime(d.created)}
            </small>
            <code>{d.digest.slice(0, 16)}</code>
          </div>
        )}
        {d?.receipt && (
          <div className="ds-public">
            <h3>
              客户回执 · {d.receipt.decision}　{d.receipt.unit}
            </h3>
            <b>
              {d.receipt.reference} · {d.receipt.received}
            </b>
            <p>{d.receipt.note}</p>
            <small>
              {d.receipt.actor} 登记于 {formatTime(d.receipt.recorded)}　
              {d.receipt.file_sha && 'SHA-256 ' + d.receipt.file_sha}
            </small>
            {d.receipt.ticket && (
              <div>
                <button
                  className="link"
                  onClick={() => {
                    close()
                    visit({ kind: 'case', id: d.receipt!.ticket! })
                  }}
                >
                  查看整改问题
                </button>
              </div>
            )}
          </div>
        )}
        {d && !fresh && (
          <div className="qa-warn">
            <b>证据已更新，需要重编并重新复核</b>
            <p>{d.differences.join('、')}</p>
          </div>
        )}
        {signing && d?.mine && (
          <div className="qa-note">请由另一位有复核签收权限的成员处理。提交人可以撤回。</div>
        )}
        {signing && clientStandalone && (
          <div className="qa-note">客户范围分册须启用团队模式，并由另一人复核。单机模式不能标记为已复核。</div>
        )}
        {op && (
          <div className="ds-operation qa-stack">
            {downloading ? (
              <div className={op === 'internal' ? 'qa-warn' : 'qa-note'}>
                {op === 'internal'
                  ? '内部底稿含问题原文、内部意见、项目标识、所选的 Word 原件及标准取数设计前六页。仅供授权人员使用。'
                  : '只导出下方客户可见内容、签字栏及校验清单。请再次检查手写说明。'}
              </div>
            ) : (
              <label>
                {words[op]} · 意见或原因
                <textarea
                  aria-label="操作意见"
                  maxLength={500}
                  rows={3}
                  value={comment}
                  onChange={(e) => type(e.target.value)}
                />
              </label>
            )}
            {(op === 'sign' || downloading) && (
              <label className="qa-consent">
                <input type="checkbox" checked={agree} onChange={(e) => confirm(e.target.checked)} />
                {op === 'sign'
                  ? '已核实交接范围、遗留问题与可见内容，确认内部复核意见。'
                  : '已核实授权范围和保存位置。'}
              </label>
            )}
            {error && (
              <div role="alert" className="qa-warn">
                {error}
              </div>
            )}
          </div>
        )}
        <Overview data={saved ? current.detail : current.checked} labels={labels} />
        {prep &&
          (prep.errors.length ? (
            <div className="qa-warn">{prep.errors.join('。')}</div>
          ) : (
            <>
              <label className="qa-consent">
                <input type="checkbox" checked={agree} onChange={(e) => confirm(e.target.checked)} />
                已核实项目成果范围、未闭环事项及后续安排，同意提交复核。
              </label>
              {prep.public && (
                <label className="qa-consent">
                  <input type="checkbox" checked={publicAck} onChange={(e) => ack(e.target.checked)} />
                  已核实资料来源和客户可见内容，确认可交付且未混入未标注的演练或敏感信息。
                </label>
              )}
            </>
          ))}
        {busy && (
          <div className="qa-line">
            <Spinner />
            正在校验材料及关联证据…
          </div>
        )}
        {!op && error && (
          <div role="alert" className="qa-warn">
            {error}
          </div>
        )}
      </div>
    </Overlay>
  )
}
