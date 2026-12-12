import { useEffect, useState } from 'react'
import {
  ArrowLeft,
  BookOpenCheck,
  CheckCircle2,
  Download,
  FilePenLine,
  History,
  Lightbulb,
  Link,
  RefreshCw,
} from 'lucide-react'
import { useAccess } from './Access'
import { api, formatTime } from './domain'
import { Overlay, Spinner } from './common'
import type { Publish } from './Knowledge'
import { Observations } from './DiagnosisForm'
import {
  contentNames,
  contentKeys,
  dx,
  downloadDx,
  reference,
  shortId,
  stateLabel,
  type RecordDetail,
  type Ref,
} from './diagnosis'

type Props = {
  project: string
  actor: string
  data: RecordDetail
  cancel: () => void
  refresh: () => Promise<void>
  edit: () => Promise<void>
  publish: (v: Publish) => void
  message: (s: string) => void
  busy: boolean
}
const actions = {
  approve: '通过复核',
  return: '退回补充',
  withdraw: '撤回提报',
  link: '并入已有需求',
  export: '导出复盘底稿',
}
type Action = keyof typeof actions
type Demand = Ref & { title: string; status: string; area: string }
export function DiagnosisDetail({
  project,
  actor,
  data: d,
  cancel,
  refresh,
  edit,
  publish,
  message,
  busy,
}: Props) {
  const access = useAccess()
  const [action, request] = useState<Action>()
  const [note, change] = useState('')
  const [operator, name] = useState(actor)
  const [confirmed, sign] = useState(false)
  const [demands, list] = useState<Demand[]>([])
  const [target, pick] = useState('')
  const [error, fail] = useState('')
  const [loading, wait] = useState(false)
  const lock = busy || loading
  const data = d.data
  const stage = stateLabel(d)
  const pending = d.stage === '待复核'
  const canReview = access.can('accept') && !d.selfReview
  const linked = d.linked[0]
  const same = d.linked.every((r) => r.item === linked?.item)
  const released = (kind: string) => d.shared.some((x) => x.version === d.version && x.kind === kind)
  const proposal = async (kind: string) => {
    fail('')
    wait(true)
    try {
      publish(await dx<Publish>(project, 'proposal', { ...reference(d), kind }))
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  function begin(op: Action) {
    fail('')
    sign(false)
    change('')
    request(op)
    pick('')
  }
  useEffect(() => {
    if (action !== 'link') return
    let live = true
    api<{ items: Demand[] }>('collaboration', { op: 'products', project })
      .then((r) => {
        if (live) list(r.items.filter((x) => !linked || x.id === linked.item))
      })
      .catch((e) => {
        if (live) fail(e.message)
      })
    return () => {
      live = false
    }
  }, [project, action, linked?.item])
  async function submit() {
    if (!action || lock || !confirmed) return
    wait(true)
    fail('')
    try {
      if (action === 'export') await downloadDx(project, d)
      else {
        await dx(project, action, {
          ...reference(d),
          actor: operator,
          comment: note,
          confirmed,
          item: target,
          edition: demands.find((x) => x.id === target)?.version,
        })
        message(actions[action] + '已完成')
        await refresh()
      }
      request(undefined)
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  return (
    <>
      <div className="dx-between">
        <div className="dx-line">
          <button aria-label="返回复盘记录" className="icon-btn" disabled={lock} onClick={cancel}>
            <ArrowLeft size={18} />
          </button>
          <h2>归因详情</h2>
          <span className="dx-stage" data-state={stage}>
            {stage}
          </span>
          <small>{shortId(d)}</small>
        </div>
        <div className="dx-line">
          <button className="icon-btn" aria-label="刷新复盘" disabled={lock} onClick={() => void refresh()}>
            <RefreshCw size={16} />
          </button>
          <button
            className="secondary"
            disabled={lock || !access.can('internal')}
            onClick={() => begin('export')}
          >
            <Download size={15} />
            复盘底稿
          </button>
          {(!pending || d.stale) && access.can('issue') && (
            <button className="secondary" disabled={lock} onClick={() => void edit()}>
              <FilePenLine size={15} />
              修订复盘
            </button>
          )}
          {pending && d.mine && access.can('issue') && (
            <button className="secondary" disabled={lock} onClick={() => begin('withdraw')}>
              撤回提报
            </button>
          )}
          {pending && canReview && (
            <>
              <button className="secondary" disabled={lock} onClick={() => begin('return')}>
                退回补充
              </button>
              <button className="primary" disabled={lock || d.stale} onClick={() => begin('approve')}>
                <CheckCircle2 size={16} />
                通过复核
              </button>
            </>
          )}
        </div>
      </div>
      {d.stale ? (
        <div className="dx-warn">
          来源问题版本已变化。原结论保留在历史中，重新核实前不会用于推荐和新共享。
        </div>
      ) : pending ? (
        <div className="dx-notice">
          {d.selfReview
            ? '团队模式下由未参与撰写的复核成员确认。'
            : '请核对关联问题、依据和防复发措施，复核本记录不会关闭问题。'}
        </div>
      ) : null}
      {error && !action && (
        <div className="form-error" role="alert">
          {error}
        </div>
      )}
      <div className="dx-columns">
        <div className="dx-stack">
          <section className="card dx-pad dx-narrative">
            <h2>{d.title}</h2>
            <p>
              {d.theme} · {d.layer}　责任人 {d.owner}　{d.due ? '计划整改 ' + d.due : '未定期限'}
            </p>
            {contentKeys.map((k) => (
              <div key={k}>
                <h3>{contentNames[k]}</h3>
                <p>{data[k] || '待补充'}</p>
              </div>
            ))}
          </section>
          <section className="card dx-pad dx-log">
            <h3>
              <History size={16} />
              决策历史 · {d.history.length}
            </h3>
            {d.history.map((v) => (
              <details key={v.version}>
                <summary>
                  V{v.version} · {v.stage}　{v.actor}　{formatTime(v.created)}
                  <p>{v.comment}</p>
                </summary>
                <p>
                  {v.data.title} · {v.data.theme} · {v.data.layer} · {v.data.owner} {v.data.due}
                </p>
                {contentKeys.map((k) => (
                  <p key={k}>
                    <b>{contentNames[k]}　</b>
                    {v.data[k] || '—'}
                  </p>
                ))}
                {v.facts.map((f) => (
                  <p key={f.id}>
                    {f.title} · V{f.version} · {f.status} · {f.owner}
                  </p>
                ))}
              </details>
            ))}
          </section>
        </div>
        <div className="dx-stack">
          <section className="card dx-pad dx-stack">
            <h3>知识复用与研发反馈</h3>
            {stage === '已复核' ? (
              <>
                <p>
                  可从通用排查指引生成脱敏草稿。并入已有需求时，关联本次复盘的全部 {d.count}{' '}
                  条问题，原始证据留在项目内。
                </p>
                <div className="dx-line">
                  <button
                    className="secondary"
                    disabled={lock || !access.can('share') || released('解决方案')}
                    onClick={() => void proposal('解决方案')}
                  >
                    <BookOpenCheck size={15} />
                    提炼方案
                  </button>
                  <button
                    className="secondary"
                    disabled={lock || !access.can('share') || !!linked}
                    onClick={() => void proposal('产品需求')}
                  >
                    <Lightbulb size={15} />
                    提报研发
                  </button>
                  <button
                    className="link"
                    disabled={lock || !access.can('share') || !same || d.linked.length === d.count}
                    onClick={() => begin('link')}
                  >
                    <Link size={14} />
                    并入已有需求
                  </button>
                </div>
              </>
            ) : (
              <p>本次归因复核通过后可提报需求、关联已有版本或发布脱敏方案。</p>
            )}
            {d.shared.map((x) => (
              <p key={x.version + x.item}>
                复盘 V{x.version} · {x.kind} · {x.title} · {x.status}
              </p>
            ))}
            {linked && (
              <p>
                已关联 {d.linked.length} 条问题 ·{' '}
                {same ? linked.title + ' · ' + linked.status : '涉及多个需求，请检查分组'}
              </p>
            )}
          </section>
          <section className="card dx-pad">
            <Observations items={d.items} record={d} />
          </section>
        </div>
      </div>
      {action && (
        <Overlay
          title={actions[action]}
          onClose={() => {
            if (!lock) {
              request(undefined)
              fail('')
            }
          }}
          footer={
            <>
              <button
                className="secondary"
                disabled={lock}
                onClick={() => {
                  request(undefined)
                  fail('')
                }}
              >
                取消
              </button>
              <button
                className="primary"
                disabled={
                  lock ||
                  !confirmed ||
                  (action === 'link' ? !target : action !== 'export' && (!note.trim() || !operator.trim()))
                }
                onClick={() => void submit()}
              >
                {loading ? <Spinner /> : null}确认{actions[action]}
              </button>
            </>
          }
        >
          <div className="dx">
            <b>
              {d.title}　V{d.version} · {d.count} 条问题
            </b>
            {action === 'link' ? (
              <label>
                目标需求
                <select
                  value={target}
                  onChange={(e) => {
                    pick(e.target.value)
                    sign(false)
                  }}
                >
                  <option value="">{demands.length ? '请选择关联的研发需求' : '暂无可用需求'}</option>
                  {demands.map((x) => (
                    <option key={x.id} value={x.id}>
                      {x.title} · {x.area} · {x.status}
                    </option>
                  ))}
                </select>
              </label>
            ) : action === 'export' ? (
              <div className="dx-warn">
                工作簿包含客户信息、原始证据、内部联系人和历次处置。仅限项目内使用。
              </div>
            ) : (
              <>
                <label>
                  经办人
                  <input
                    value={operator}
                    disabled={access.team}
                    onChange={(e) => {
                      name(e.target.value)
                      sign(false)
                    }}
                    maxLength={40}
                  />
                </label>
                <label>
                  核实依据或原因
                  <textarea
                    value={note}
                    onChange={(e) => {
                      change(e.target.value)
                      sign(false)
                    }}
                    rows={4}
                    maxLength={1000}
                  />
                </label>
              </>
            )}
            <label className="dx-check">
              <input type="checkbox" checked={confirmed} onChange={(e) => sign(e.target.checked)} />
              {action === 'export'
                ? '我有权导出并将按项目要求保管。'
                : action === 'link'
                  ? '已核对全部关联问题属于同一项研发需求。'
                  : '已核对关联问题与处理依据。'}
            </label>
            {error && (
              <div role="alert" className="form-error">
                {error}
              </div>
            )}
          </div>
        </Overlay>
      )}
    </>
  )
}
