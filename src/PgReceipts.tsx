import { useEffect, useState } from 'react'
import {
  ArrowRight,
  ChevronLeft,
  ChevronRight,
  ClipboardList,
  Download,
  FileCheck2,
  FileWarning,
  FolderInput,
  Link2,
  Plus,
  ReceiptText,
  RotateCw,
  Search,
  ShieldCheck,
} from 'lucide-react'
import { useAccess } from './Access'
import { count } from './batch'
import { Overlay, Spinner } from './common'
import { api, formatTime, type Ticket } from './domain'
import { extract, exportFile, type DeskProps } from './extract'
import PgCheck, { Proof, Verdict } from './PgCheck'
import { outcome, resultLabel, type Detail, type Item } from './pgEvidence'
import './pgReceipts.css'

type Props = DeskProps & { selected: string; choose: (id: string) => void; result: (id: string) => void }
type DetailProps = Props & { info: Detail; reload: () => void }

function Actions({ state: { project }, info, actor, message, edit, refresh, reload }: DetailProps) {
  const access = useAccess()
  const [picked, select] = useState<number[]>([])
  const [page, turn] = useState(0)
  const [q, search] = useState('')
  const [filter, limit] = useState('')
  const [dialog, show] = useState('')
  const [owner, assign] = useState(actor)
  const [category, change] = useState(info.groups.some((g) => g.differences) ? '实施问题' : '数据问题')
  const [error, fail] = useState('')
  const [busy, wait] = useState(false)
  const [authorized, allow] = useState(false)
  const { id, groups } = info
  const can = access.can('issue')
  const visible = groups
    .map((v, i) => ({ v, i }))
    .filter(
      ({ v }) =>
        (!filter ||
          (filter === '待登记' ? !v.ticket : filter === '有差异' ? v.differences > 0 : !!v.ticket)) &&
        [v.origin, v.field, v.reason, v.ticket?.owner, v.ticket?.status]
          .join(' ')
          .toLowerCase()
          .includes(q.trim().toLowerCase()),
    )
  const pages = Math.ceil(visible.length / 40)
  const entries = visible.slice(page * 40, page * 40 + 40)
  const pending = entries.filter(({ v }) => !v.ticket).map((r) => r.i)
  const all = !!pending.length && pending.every((i) => picked.includes(i))
  const toggle = (list: number[], added: boolean) =>
    select(added ? [...new Set([...picked, ...list])].slice(0, 50) : picked.filter((i) => !list.includes(i)))
  function close() {
    if (!busy) {
      show('')
      fail('')
      allow(false)
    }
  }
  async function process(item?: string) {
    wait(true)
    fail('')
    try {
      if (item) {
        edit(await api<Ticket>('case-detail', { project, id: item }))
        return
      }
      if (dialog === 'issue') {
        const res = await extract<{ created: number; ids: string[] }>(project, 'pgIssue', {
          id,
          positions: picked,
          actor,
          owner,
          category,
        })
        message('已新增 ' + res.created + ' 项问题，关联 ' + res.ids.length + ' 组核查记录')
        select([])
        reload()
        void refresh()
      } else if (dialog === 'export' && authorized) {
        await exportFile(project, 'pgReview', { id, confirmed: true })
        message('回执核对底稿已导出')
      }
      show('')
      allow(false)
    } catch (e) {
      if (item) message((e as Error).message)
      else fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  return (
    <>
      <div className="pgr-bar">
        <b>{groups.length ? '异常与差异 · ' + count(groups.length) + ' 组' : '核对结论'}</b>
        {groups.length > 0 && can && (
          <button className="primary" disabled={!picked.length || busy} onClick={() => show('issue')}>
            <ClipboardList size={15} />
            登记问题{picked.length ? ' · ' + picked.length : ''}
          </button>
        )}
        {access.can('internal') && (
          <button className="secondary" disabled={busy} onClick={() => show('export')}>
            <Download size={15} />
            核对底稿
          </button>
        )}
      </div>
      {groups.length > 0 ? (
        <>
          <div className="ex-tools pgr-tools">
            <label>
              <Search size={14} />
              <input
                value={q}
                placeholder="来源表、字段、原因或责任人"
                maxLength={120}
                onChange={(e) => {
                  search(e.target.value)
                  turn(0)
                }}
              />
            </label>
            <select
              aria-label="核查分组"
              value={filter}
              onChange={(e) => {
                limit(e.target.value)
                turn(0)
              }}
            >
              <option value="">全部分组</option>
              <option>待登记</option>
              <option>有差异</option>
              <option>已关联</option>
            </select>
            {picked.length > 0 && (
              <button className="link" onClick={() => select([])}>
                清空所选
              </button>
            )}
            {pages > 1 && (
              <div className="ex-pager">
                <button aria-label="上一页" disabled={page === 0} onClick={() => turn(page - 1)}>
                  <ChevronLeft size={14} />
                </button>
                {page + 1} / {pages}
                <button aria-label="下一页" disabled={page + 1 >= pages} onClick={() => turn(page + 1)}>
                  <ChevronRight size={14} />
                </button>
              </div>
            )}
          </div>
          <div className="pgr-table">
            <table>
              <thead>
                <tr>
                  {can && (
                    <th>
                      <input
                        type="checkbox"
                        aria-label="选择本页待登记分组"
                        checked={all}
                        disabled={!pending.length}
                        onChange={(e) => toggle(pending, e.target.checked)}
                      />
                    </th>
                  )}
                  <th>来源表 / 字段</th>
                  <th>核查原因</th>
                  <th>数量</th>
                  <th>跟进</th>
                </tr>
              </thead>
              <tbody>
                {entries.map(({ v: g, i }) => (
                  <tr key={i}>
                    {can && (
                      <td>
                        <input
                          type="checkbox"
                          aria-label={'选择分组 ' + (i + 1)}
                          checked={picked.includes(i)}
                          disabled={!!g.ticket || (!picked.includes(i) && picked.length >= 50)}
                          onChange={(e) => toggle([i], e.target.checked)}
                        />
                      </td>
                    )}
                    <td>
                      {g.field}
                      <small>{g.origin}</small>
                    </td>
                    <td>
                      {g.reason}
                      <small>
                        {g.first ? '首个来源位置 ' + count(g.first) : '整体核对'}
                        {g.linked ? ' · 主键关联 ' + count(g.linked) : ''}
                      </small>
                    </td>
                    <td>
                      {count(g.count)}
                      {g.differences > 0 && <small className="pgr-risk">差异 {count(g.differences)}</small>}
                    </td>
                    <td>
                      {g.ticket ? (
                        <>
                          <button className="link" disabled={busy} onClick={() => process(g.ticket!.id)}>
                            <Link2 size={13} />
                            {g.ticket.status}
                          </button>
                          <small>
                            {g.ticket.reused ? '沿用联调 · ' : ''}
                            {g.ticket.owner}
                          </small>
                        </>
                      ) : (
                        <small>待登记</small>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {!entries.length && <p>未找到匹配的核查项</p>}
          </div>
          <p>每次最多登记 50 组。与联调记录相符的既有问题可直接查看和处理。</p>
        </>
      ) : (
        <p>核对通过的附件可用于后续数据测试和历史比对。回执不能单独证明执行身份或报送合规。</p>
      )}
      {dialog && (
        <Overlay
          title={dialog === 'issue' ? '登记回执问题' : '导出内部核对底稿'}
          size="pgr-action"
          onClose={close}
          footer={
            <>
              <button className="secondary" disabled={busy} onClick={close}>
                取消
              </button>
              <button
                className="primary"
                disabled={busy || (dialog === 'issue' ? !owner.trim() : !authorized)}
                onClick={() => process()}
              >
                {busy ? <Spinner /> : dialog === 'issue' ? '确认登记 ' + picked.length + ' 项' : '下载底稿'}
              </button>
            </>
          }
        >
          <div className="pgr-check">
            {dialog === 'issue' ? (
              <>
                <p>每组登记一个问题，记录来源位置、核查原因与工程摘要。重复操作不会新增相同分组的问题。</p>
                <label className="pgr-note">
                  问题分类
                  <select value={category} onChange={(e) => change(e.target.value)}>
                    {['实施问题', '数据问题', '产品问题', '口径问题'].map((c) => (
                      <option key={c}>{c}</option>
                    ))}
                  </select>
                </label>
                <label className="pgr-note">
                  责任人
                  <input
                    value={owner}
                    onChange={(e) => assign(e.target.value)}
                    maxLength={40}
                    placeholder="填写责任人"
                  />
                </label>
                <div className="pgr-sample">
                  {picked.map((i) => (
                    <div key={i}>
                      {groups[i].field} · {groups[i].reason}
                      <span>{count(groups[i].count)} 项</span>
                    </div>
                  ))}
                </div>
              </>
            ) : (
              <>
                <p>
                  包含回执 JSON、Excel 核对表、文件摘要{info.summary.state === 'blocked' ? '和异常底稿' : ''}
                  。不含源数据或报送结果文件。请仅在项目授权范围内流转。
                </p>
                <label className="pgr-consent">
                  <input type="checkbox" checked={authorized} onChange={(e) => allow(e.target.checked)} />
                  已确认导出内部底稿的授权
                </label>
              </>
            )}
            {error && (
              <div className="bw-error" role="alert">
                {error}
              </div>
            )}
          </div>
        </Overlay>
      )}
    </>
  )
}

function Evidence(props: DetailProps) {
  const access = useAccess()
  const { info, result, compare, test } = props
  const { summary: s, attachment: doc } = info
  const ready = s.state === 'matched' && s.status !== '同源不符'
  return (
    <div className="pgr-detail">
      <div className="pgr-title">
        <div>
          <strong>{s.target}</strong>
          <small>
            {s.scene} · {s.name} · 工作簿 V{s.version} · 报送日 {s.date}
          </small>
        </div>
        <span className={'ex-pill ' + (s.state === 'blocked' ? 'blocked' : 'ready')}>
          {resultLabel(s)} · {outcome(s)}
        </span>
      </div>
      <Verdict review={info} result={result} />
      <div className="pgr-note-line">
        <span>
          {info.actor} · {formatTime(info.created)} 登记
        </span>
        <p>{info.note}</p>
      </div>
      <Proof review={info} />
      {ready && access.can('batch') && (
        <div className="pgr-forward">
          <span title={doc.name}>
            <FileCheck2 size={16} />
            {doc.name}
          </span>
          <button className="secondary" onClick={() => test(doc)}>
            <ShieldCheck size={15} />
            数据测试
          </button>
          <button
            className="primary"
            onClick={() =>
              compare({
                left: doc,
                date: s.date,
                extractId: doc.extractId || '',
                name: ('工程回执 · ' + s.target + ' · ' + s.date).slice(0, 90),
              })
            }
          >
            发起历史比对
            <ArrowRight size={14} />
          </button>
        </div>
      )}
      <Actions {...props} />
    </div>
  )
}

export default function PgReceipts(props: Props) {
  const {
    state: { project },
    actor,
    selected,
    choose,
    caseRefresh,
    message,
  } = props
  const access = useAccess()
  const [list, setList] = useState<Item[]>()
  const [info, setInfo] = useState<Detail>()
  const [q, search] = useState('')
  const [filter, limit] = useState('')
  const [open, show] = useState(false)
  const [revision, update] = useState(0)
  const [error, fail] = useState('')
  const reload = () => {
    fail('')
    update((x) => x + 1)
  }
  const visible = (list || []).filter(
    (r) =>
      (!filter ||
        r.status === filter ||
        r.state === filter ||
        (filter === 'pending' && r.groupCount > r.tickets)) &&
      [r.actor, r.scene, r.target, r.date, 'V' + r.version]
        .join(' ')
        .toLowerCase()
        .includes(q.trim().toLowerCase()),
  )
  const key = visible.find((r) => r.id === selected)?.id || visible[0]?.id
  useEffect(() => {
    let live = true
    extract<{ items: Item[] }>(project, 'pgList')
      .then((v) => {
        if (live) setList(v.items)
      })
      .catch((e) => {
        if (live) fail(e.message)
      })
    return () => {
      live = false
    }
  }, [project, revision, caseRefresh])
  useEffect(() => {
    let live = true
    if (!key) return
    extract<Detail>(project, 'pgDetail', { id: key })
      .then((v) => {
        if (live) setInfo(v)
      })
      .catch((e) => {
        if (live) fail(e.message)
      })
    return () => {
      live = false
    }
  }, [key, revision, project, caseRefresh])
  return (
    <div className="pgr-root">
      <div className="ex-tools">
        <label>
          <Search size={15} />
          <input
            placeholder="目标表、场景、报送日或经办人"
            value={q}
            onChange={(e) => search(e.target.value)}
            maxLength={120}
          />
        </label>
        <select aria-label="回执范围" value={filter} onChange={(e) => limit(e.target.value)}>
          <option value="">全部回执</option>
          <option value="blocked">异常拦截</option>
          <option value="matched">双引擎通过</option>
          <option value="pending">有待登记项</option>
          <option>同源一致</option>
          <option>同源不符</option>
          <option>仅核对附件</option>
        </select>
        <button className="icon-btn" aria-label="刷新回执" onClick={reload}>
          <RotateCw size={15} />
        </button>
        {access.can('batch') && (
          <button className="primary" onClick={() => show(true)}>
            <Plus size={16} />
            登记回执
          </button>
        )}
      </div>
      {error && (
        <div role="alert" className="bw-error">
          {error}
        </div>
      )}
      {!list ? (
        !error && (
          <div className="ex-empty">
            <Spinner />
            加载回执
          </div>
        )
      ) : !list.length ? (
        <div className="pgr-empty">
          <span>
            <ReceiptText size={29} />
          </span>
          <strong>归档 PostgreSQL 执行结果</strong>
          <p>
            在「全簿检查」选择可联调场景并下载工程。执行完成后，用回执和相应的 CSV
            核对结果、关联问题及发起复测。
          </p>
          {access.can('batch') && (
            <button className="secondary" onClick={() => show(true)}>
              <FolderInput size={16} />
              选择回执与附件
            </button>
          )}
        </div>
      ) : !visible.length ? (
        <div className="ex-empty">未找到匹配的回执</div>
      ) : (
        <div className="pgr-layout">
          <div className="pgr-records">
            <small>执行回执 · {count(visible.length)}</small>
            {visible.map((r) => {
              const blocked = r.state === 'blocked'
              const Icon = blocked ? FileWarning : FileCheck2
              return (
                <button key={r.id} aria-pressed={key === r.id} onClick={() => choose(r.id)}>
                  <div>
                    <Icon size={16} className={blocked ? 'pgr-risk' : 'pgr-pass'} />
                    <b title={r.target}>{r.target}</b>
                    <span>V{r.version}</span>
                  </div>
                  <small>
                    {r.date} · {r.scene} · {outcome(r)}
                    {r.demo ? ' · 演练' : ''}
                  </small>
                  <div>
                    <span
                      className={
                        'pgr-tag ' +
                        (r.status === '同源一致' ? 'pass' : r.status === '同源不符' ? 'risk' : '')
                      }
                    >
                      {r.status}
                    </span>
                    <small>{r.groupCount ? '已关联 ' + r.tickets + ' / ' + r.groupCount : r.actor}</small>
                  </div>
                </button>
              )
            })}
          </div>
          {info?.id === key ? (
            <Evidence key={key} {...props} info={info} reload={reload} />
          ) : !error ? (
            <div className="ex-empty">
              <Spinner />
              加载核验依据
            </div>
          ) : null}
        </div>
      )}
      {open && (
        <PgCheck
          project={project}
          actor={actor}
          close={() => show(false)}
          saved={(r) => {
            show(false)
            search('')
            limit('')
            choose(r.id)
            reload()
            message(r.existing ? '相同回执已登记，已打开原记录' : '已登记工程回执')
          }}
        />
      )}
    </div>
  )
}
