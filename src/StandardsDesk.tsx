import { useEffect, useState } from 'react'
import {
  ArrowRight,
  CheckCircle2,
  ChevronRight,
  Download,
  FileSpreadsheet,
  Files,
  History,
  LibraryBig,
  ListChecks,
  LockKeyhole,
  Plus,
  RefreshCw,
  ShieldCheck,
  UsersRound,
} from 'lucide-react'
import { Overlay, Spinner } from './common'
import { useAccess } from './Access'
import { formatTime } from './domain'
import { count } from './batch'
import { Alignment, Find, Tabular } from './StandardGrid'
import { AdoptStandard, CreateStandard } from './StandardForms'
import {
  contains,
  exportStandard,
  scopeLabel,
  standard,
  type Detail,
  type Index,
  type Item,
  type Outcome,
  type Usage,
} from './standard'
import './standard.css'

type Page = '标准目录' | '共享复核' | '采纳记录'
const tabs: Page[] = ['标准目录', '共享复核', '采纳记录']
type Props = {
  entry?: { id: string; review: boolean }
  project: string
  actor: string
  dirty: boolean
  openBook: () => void
  close: (changed: boolean) => void
}

function Decision({
  item,
  busy,
  submit,
}: {
  item: Item
  busy: boolean
  submit: (decision: string, comment: string) => void
}) {
  const access = useAccess()
  const [choice, set] = useState('')
  const [note, edit] = useState('')
  const [checked, accept] = useState(false)
  const can = access.can('publish') && !item.mine
  if (!can && (!item.mine || !access.can('share')))
    return <div className="std-quiet">等待有共享复核权限的其他成员处理。</div>
  if (!choice)
    return (
      <div className="std-row">
        <small>{item.mine ? '提交人可在复核完成前撤回申请。' : '请核对所有目标字段及其共享授权。'}</small>
        {item.mine ? (
          <button className="secondary" onClick={() => set('已撤回')}>
            撤回申请
          </button>
        ) : (
          <>
            <button className="secondary" onClick={() => set('已退回')}>
              退回修改
            </button>
            <button className="primary" onClick={() => set('已发布')}>
              <ShieldCheck size={15} />
              复核通过
            </button>
          </>
        )}
      </div>
    )
  const action = choice === '已发布' ? '发布' : choice === '已退回' ? '退回' : '撤回'
  return (
    <div className="std-sign">
      <input
        value={note}
        maxLength={300}
        onChange={(e) => edit(e.target.value)}
        aria-label="处理意见"
        placeholder={'填写' + action + '理由或核查依据'}
      />
      <div className="std-row">
        {can && choice === '已发布' && (
          <label>
            <input type="checkbox" checked={checked} onChange={(e) => accept(e.target.checked)} />
            已核实授权与脱敏，可供公司其他项目使用。
          </label>
        )}
        <button disabled={busy} className="secondary" onClick={() => set('')}>
          取消
        </button>
        <button
          disabled={busy || !note.trim() || (choice === '已发布' && !checked)}
          className="primary"
          onClick={() => submit(choice, note)}
        >
          确认{action}
        </button>
      </div>
    </div>
  )
}

export default function StandardsDesk({ entry, project, actor, dirty, close, openBook }: Props) {
  const access = useAccess()
  const [index, setIndex] = useState<Index>()
  const [page, setPage] = useState<Page>(entry?.review ? '共享复核' : '标准目录')
  const [q, search] = useState('')
  const [focus, select] = useState(entry?.id || '')
  const [revision, showRevision] = useState('')
  const [detail, setDetail] = useState<Detail>()
  const [usage, setUsage] = useState<Usage>()
  const [step, setStep] = useState<'view' | 'create' | 'revise' | 'apply'>('view')
  const [busy, wait] = useState(false)
  const [refresh, update] = useState(0)
  const [error, fail] = useState('')
  const [message, say] = useState('')
  const [saved, remember] = useState(0)
  const [scope, restrict] = useState('')
  const published = page === '标准目录'
  const logged = page === '采纳记录'
  const inbox = page === '共享复核'
  const available = published ? index?.items : inbox ? index?.requests : undefined
  const pending = index?.requests.filter((i) => i.state === '待复核').length || 0
  const history = index?.uses.filter((x) => contains(q, x.code, x.title, x.actor)) || []
  const records =
    available?.filter(
      (x) =>
        (!scope || x.scope === scope) && contains(q, x.code, x.title, scopeLabel(x), x.state, x.author || ''),
    ) || []
  const rows = logged ? history : records
  const active = rows.find((x) => x.id === focus)?.id || rows[0]?.id
  const id = published && active === focus && revision ? revision : active
  const loaded = logged ? usage?.id === id : detail?.item.id === id
  const current = detail && detail.item.id === detail.versions[0]?.id
  const back = () => {
    setStep('view')
    fail('')
    say('')
  }
  function navigate(tab: Page, key = '') {
    setPage(tab)
    select(key)
    search('')
    showRevision('')
    restrict('')
    back()
  }
  function reload() {
    fail('')
    update((v) => v + 1)
  }
  useEffect(() => {
    let live = true
    standard<Index>(project, 'index')
      .then((v) => {
        if (live) setIndex(v)
      })
      .catch((e) => {
        if (live) fail(e.message)
      })
    return () => {
      live = false
    }
  }, [project, refresh])
  useEffect(() => {
    if (!id) return
    let live = true
    if (logged)
      standard<Usage>(project, 'usage', { id })
        .then((v) => {
          if (live) setUsage(v)
        })
        .catch((e) => {
          if (live) fail(e.message)
        })
    else
      standard<Detail>(project, 'detail', { id })
        .then((v) => {
          if (live) setDetail(v)
        })
        .catch((e) => {
          if (live) fail(e.message)
        })
    return () => {
      live = false
    }
  }, [id, logged, refresh, project])

  async function perform(fn: () => Promise<void>) {
    if (busy) return
    wait(true)
    fail('')
    say('')
    try {
      await fn()
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  function finish(v: Outcome) {
    const adopted = step === 'apply'
    navigate(adopted ? '采纳记录' : v.state === '已发布' ? '标准目录' : '共享复核', v.id)
    if (adopted && v.modified) remember(v.version)
    say(
      adopted
        ? v.existing
          ? '已有相同版本的核对记录'
          : v.modified
            ? '已生成工作簿 V' + v.version + '，请结合客户字典完善取数。'
            : '已登记当前版本的核对依据'
        : v.state === '待复核'
          ? '已提交另一位成员复核'
          : v.state === '已发布'
            ? '标准版本已生效'
            : v.state,
    )
    setIndex(undefined)
    setDetail(undefined)
    setUsage(undefined)
    reload()
  }
  const common = { project, actor, busy, perform, complete: finish, back }
  function stage(s: typeof step) {
    setStep(s)
    say('')
    fail('')
  }
  function choose(key: string) {
    select(key)
    showRevision('')
    fail('')
    say('')
  }
  function quit() {
    if (busy) return
    close(!!saved && !dirty)
  }

  return (
    <Overlay
      onClose={quit}
      title={
        <>
          <LibraryBig size={19} />
          标准接口库
        </>
      }
      size="results std-window"
    >
      <div className="std-root">
        {error && (
          <div className="std-banner error" role="alert">
            <span>{error}</span>
            <button className="link" onClick={() => fail('')}>
              收起
            </button>
          </div>
        )}
        {message && (
          <div className="std-banner">
            <CheckCircle2 size={16} />
            <span>{message}</span>
            <button className="link" onClick={() => say('')}>
              收起
            </button>
          </div>
        )}
        {busy && (
          <div className="std-busy" role="status">
            <Spinner />
            正在核对接口
          </div>
        )}
        {!index ? (
          <div className="std-empty">
            {error ? (
              <button className="secondary" onClick={reload}>
                重新加载
              </button>
            ) : (
              <Spinner />
            )}
          </div>
        ) : step === 'create' || step === 'revise' ? (
          <CreateStandard {...common} book={index.book} base={step === 'revise' ? detail?.item : undefined} />
        ) : step === 'apply' && detail ? (
          <AdoptStandard {...common} data={detail} />
        ) : (
          <>
            <div className="std-top">
              <div className="std-tabs" role="navigation">
                {tabs.map((tab, i) => {
                  const I = [Files, ListChecks, History][i]
                  if (tab === '共享复核' && !access.team && !index.requests.length) return null
                  return (
                    <button key={tab} onClick={() => navigate(tab)} aria-pressed={tab === page}>
                      <I size={15} />
                      {tab}
                      {tab === '共享复核' && pending > 0 && <em>{pending}</em>}
                    </button>
                  )
                })}
              </div>
              <div className="std-row">
                <button className="icon-btn" aria-label="刷新接口库" onClick={reload}>
                  <RefreshCw size={15} />
                </button>
                <button
                  className="secondary"
                  disabled={busy}
                  onClick={() => perform(() => exportStandard(project, 'example'))}
                >
                  <Download size={14} />
                  示例模板
                </button>
                {access.can('share') && (
                  <button className="primary" onClick={() => stage('create')}>
                    <Plus size={15} />
                    新建标准
                  </button>
                )}
              </div>
            </div>
            <div className="std-layout">
              <div className="std-directory">
                <Find label={logged ? '查找标准或采纳人' : '查找接口编号或名称'} q={q} set={search} />
                {published && (
                  <div className="std-filters">
                    {[
                      ['', '全部'],
                      ['project', '仅本项目'],
                      ['shared', '公司共享'],
                    ].map(([k, v]) => (
                      <button aria-pressed={scope === k} key={k} onClick={() => restrict(k)}>
                        {v}
                      </button>
                    ))}
                  </div>
                )}
                <div className="std-list">
                  {records.map((r) => (
                    <button key={r.id} aria-pressed={active === r.id} onClick={() => choose(r.id)}>
                      <span>
                        {r.scope === 'shared' ? <UsersRound size={15} /> : <LockKeyhole size={15} />}
                        <b>{r.title}</b>
                        <small>V{r.version}</small>
                      </span>
                      <small>
                        {r.code} · {r.tables} 表 / {count(r.fields)} 字段
                      </small>
                      {published ? (
                        <span>
                          <i className="std-tag">{scopeLabel(r)}</i>
                          {r.sample && <i className="std-tag risk">样例 · 只读</i>}
                          {r.pending && <i className="std-tag risk">物理名待定</i>}
                          <small>
                            {r.adopted
                              ? r.adopted === r.version
                                ? '已采纳 V' + r.version
                                : '可更新 · 已采纳 V' + r.adopted
                              : r.uses
                                ? r.uses + ' 项目引用'
                                : '尚未引用'}
                          </small>
                        </span>
                      ) : (
                        <span>
                          <i className={'std-tag ' + (r.state === '待复核' ? 'risk' : '')}>{r.state}</i>
                          <small>{r.author}</small>
                        </span>
                      )}
                    </button>
                  ))}
                  {logged &&
                    history.map((r) => (
                      <button key={r.id} aria-pressed={active === r.id} onClick={() => choose(r.id)}>
                        <span>
                          <FileSpreadsheet size={15} />
                          <b>{r.title}</b>
                          <small>V{r.revision}</small>
                        </span>
                        <small>
                          {r.amount} 张表 · 工作簿 V{r.version} · {r.actor}
                          {r.reviewNote ? ' · ' + r.reviewNote : ''}
                        </small>
                        <small>{formatTime(r.created)}</small>
                      </button>
                    ))}
                  {!rows.length && <p>暂无匹配的{logged ? '采纳记录' : inbox ? '复核申请' : '标准'}</p>}
                </div>
                <div className="std-status">
                  当前项目 · {index.book.version ? '工作簿 V' + index.book.version : '尚未建表'}
                  {dirty ? ' · 有未保存修改' : ''}
                </div>
              </div>
              {!id ? (
                <div className="std-empty">
                  <div className="std-art">
                    <LibraryBig size={30} />
                  </div>
                  <strong>
                    {logged
                      ? '没有匹配的采纳记录'
                      : inbox
                        ? '没有匹配的共享申请'
                        : q || scope
                          ? '没有匹配的接口'
                          : '从已有产品启动报送项目'}
                  </strong>
                  <p>
                    {logged
                      ? '预检标准与现有工作簿的变化，确认后可在这里追溯范围、版本和采纳依据。'
                      : inbox
                        ? '公司范围的接口定义在来源项目复核。仅本项目使用的版本不进入共享流程。'
                        : '使用产品接口 Excel 或项目已归档的目标表建立标准，再选择需要的表生成工作簿和待补映射。'}
                  </p>
                  {published && access.can('share') && (
                    <button className="primary" onClick={() => stage('create')}>
                      建立第一份标准
                      <ArrowRight size={15} />
                    </button>
                  )}
                </div>
              ) : !loaded ? (
                <div className="std-empty">{!error && <Spinner />}</div>
              ) : logged && usage ? (
                <div className="std-content">
                  <div className="std-heading">
                    <div>
                      <strong>
                        {usage.item.title} · V{usage.item.version}
                      </strong>
                      <small>
                        {usage.item.code} · {formatTime(usage.created)} · {usage.actor} · 工作簿 V
                        {usage.version}
                      </small>
                    </div>
                    {access.can('internal') && (
                      <button
                        className="secondary"
                        onClick={() => perform(() => exportStandard(project, 'report', usage.id))}
                      >
                        <Download size={15} />
                        采纳底稿
                      </button>
                    )}
                  </div>
                  <div className="std-quiet">采纳依据　{usage.note}</div>
                  {usage.reviewNote && <div className="std-quiet">复核状态　{usage.reviewNote}</div>}
                  <Alignment plan={usage.plan} />
                  <div className="std-row">
                    <small>当前工作簿 V{index.book.version}。历史采纳依据保留当时版本。</small>
                    <button className="primary" disabled={dirty} onClick={openBook}>
                      打开工作簿
                      <ChevronRight size={15} />
                    </button>
                  </div>
                </div>
              ) : detail ? (
                <div className="std-content">
                  <div className="std-heading">
                    <div>
                      <strong>{detail.item.title}</strong>
                      <small>
                        {detail.item.code}　{scopeLabel(detail.item)}　{detail.item.tables} 表 ·{' '}
                        {count(detail.item.fields)} 字段
                      </small>
                    </div>
                    <div className="std-row">
                      {published ? (
                        <select
                          aria-label="标准版本"
                          value={detail.item.id}
                          onChange={(e) => {
                            select(active!)
                            showRevision(e.target.value)
                          }}
                        >
                          {detail.versions.map((r, i) => (
                            <option key={r.id} value={r.id}>
                              V{r.version}
                              {i === 0 ? ' · 最新' : ''}
                            </option>
                          ))}
                        </select>
                      ) : (
                        <span className="std-tag">
                          V{detail.item.version} · {detail.item.state}
                        </span>
                      )}
                      {access.can('internal') && detail.item.state === '已发布' && (
                        <button
                          className="secondary"
                          onClick={() => perform(() => exportStandard(project, 'download', detail.item.id))}
                        >
                          <Download size={15} />
                          导出 Excel
                        </button>
                      )}
                    </div>
                  </div>
                  {inbox && (
                    <div className="std-quiet">
                      {detail.item.author} · {detail.item.origin} · {formatTime(detail.item.created!)}
                      {detail.item.comment && '　' + detail.item.reviewer + ' · ' + detail.item.comment}
                    </div>
                  )}
                  {detail.item.sample && (
                    <div className="std-quiet">
                      <b>样例标准只读</b>
                      　内置样例表不能直接当作报送接口，采纳到项目前须改成项目接口编号。
                    </div>
                  )}
                  {detail.item.pending && (
                    <div className="std-quiet">
                      <b>物理名待定</b>
                      　当前仅保留中文名。可修订并补齐英文物理标识，补齐前不能采纳到项目。
                    </div>
                  )}
                  <Tabular
                    key={detail.item.id}
                    definitions={detail.definitions}
                    difference={detail.difference}
                    version={detail.item.version}
                  />
                  {inbox && detail.item.state === '待复核' ? (
                    <Decision
                      key={id}
                      item={detail.item}
                      busy={busy}
                      submit={(decision, comment) =>
                        perform(async () => {
                          const res = await standard<Outcome>(
                            project,
                            decision === '已撤回' ? 'withdraw' : 'resolve',
                            {
                              id,
                              decision,
                              comment,
                              token: detail.item.digest,
                              authorized: decision === '已发布',
                              confirmed: true,
                              actor,
                            },
                          )
                          finish(res)
                        })
                      }
                    />
                  ) : published ? (
                    <div className="std-row std-controls">
                      <small>
                        {dirty
                          ? '请先保存项目工作簿中的编辑，再执行采纳。'
                          : detail.warning ||
                            (!current
                              ? '历史版可导出，请使用最新版本采纳。'
                              : detail.item.sample
                                ? '样例标准只读。请新建标准并把样例表编号改成项目接口编号后再采纳。'
                                : detail.item.pending
                                  ? '物理名待定。请修订并补齐英文物理标识后再采纳。'
                                  : '仅含目标定义。来源、加工逻辑和客户证据留在原项目。')}
                      </small>
                      {access.can('share') && current && detail.item.own && !detail.item.readonly && (
                        <button className="secondary" onClick={() => stage('revise')}>
                          修订标准
                        </button>
                      )}
                      {access.can('mapping') && (
                        <button
                          className="primary"
                          disabled={
                            busy ||
                            dirty ||
                            !current ||
                            !detail.advice ||
                            !!detail.item.sample ||
                            !!detail.item.pending
                          }
                          onClick={() => stage('apply')}
                        >
                          采纳到项目
                          <ArrowRight size={15} />
                        </button>
                      )}
                    </div>
                  ) : null}
                </div>
              ) : null}
            </div>
          </>
        )}
      </div>
    </Overlay>
  )
}
