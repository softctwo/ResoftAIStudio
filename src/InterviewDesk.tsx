import { useEffect, useState, useRef } from 'react'
import {
  RefreshCw,
  ClipboardList,
  FileDown,
  Upload,
  BookMarked,
  ArrowUpRight,
  History,
  DatabaseZap,
} from 'lucide-react'
import { useAccess } from './Access'
import { formatTime, today } from './domain'
import { Overlay, Spinner } from './common'
import { encodeFile } from './Mapping'
import { FormulaList, InterviewReview, Pages } from './InterviewReview'
import {
  askInterview,
  downloadForm,
  inText,
  resel,
  type Draft,
  type Event,
  type Formula,
  type Index,
  type Preview,
  type Review,
  type Round,
  type Snapshot,
  type SplitPlan,
} from './interview'
import './quality.css'
import './interview.css'

type Props = {
  project: string
  version: number
  dirty: boolean
  actor: string
  message: (v: string) => void
  archive: () => void
  reload: () => void
  locate: (sheet: string, row: number) => void
  link: () => void
  precheck: () => void
  start?: string
  consumed: () => void
}
const tabs = ['取数场景', '访谈批次', '采纳台账']
const hints = ['搜索表名、主题域、场景或负责人', '搜索主题、编号、责任人或场景', '搜索采纳依据、操作人、版本']
export default function InterviewDesk({
  project,
  actor,
  version,
  dirty,
  message,
  archive,
  reload,
  locate,
  link,
  precheck,
  start,
  consumed,
}: Props) {
  const access = useAccess()
  const [tab, setTab] = useState(start ? 1 : 0)
  const [info, set] = useState<Index>()
  const [search, find] = useState(start || '')
  const [page, turn] = useState(0)
  const [only, limit] = useState(false)
  const [chosen, choose] = useState(new Set<string>())
  const [asset, select] = useState('')
  const [busy, wait] = useState(false)
  const [error, fail] = useState('')
  const [review, open] = useState<Review>()
  const [create, plan] = useState(false)
  const [title, subject] = useState('')
  const [owner, assign] = useState('')
  const [due, date] = useState('')
  const [confirmed, agree] = useState(false)
  const [split, showSplit] = useState<SplitPlan>()
  const [history, view] = useState<{ round: Round; events: Event[] }>()
  const [note, why] = useState('')
  const [fileFor, pick] = useState<Round>()
  const [draftMode, setDraftMode] = useState(false)
  const [draft, showDraft] = useState<{ round: Round; encoded: string; view: Draft; solidify?: boolean }>()
  const [formula, hold] = useState<{ round: Round; encoded: string; draft: boolean; error: string }>()
  const [draftNote, setDraftNote] = useState('')
  const [draftOk, setDraftOk] = useState(false)
  const [draftImpact, setDraftImpact] = useState(false)
  const [plain, setPlain] = useState<{ form: Round; followup: boolean }>()
  const [plainScope, setPlainScope] = useState('')
  const [plainOk, setPlainOk] = useState(false)
  const input = useRef<HTMLInputElement>(null)
  const service = <T,>(op: string, data: object = {}) => askInterview<T>(project, op, { actor, ...data })
  const can = access.can('mapping')
  const mismatch = info && info.version !== version
  const disabled = !can || busy || dirty || !!mismatch
  const scope = { version, scenes: [...chosen] }
  function go(v: number) {
    setTab(v)
    turn(0)
    find('')
    limit(false)
    fail('')
  }
  async function run(fn: () => Promise<void>) {
    if (busy) return
    wait(true)
    fail('')
    try {
      await fn()
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  async function load() {
    const data = await service<Index>('index')
    set(data)
    select((v) => (data.assets.some((a) => a.id === v) ? v : data.assets[0]?.id || ''))
    choose(new Set())
    turn(0)
  }
  useEffect(() => {
    if (start === 'adoptions') {
      go(2)
      consumed()
      return
    }
    if (start) {
      go(1)
      find(start)
      consumed()
    }
  }, [start])
  useEffect(() => {
    let current = true
    wait(true)
    fail('')
    service<Index>('index')
      .then((data) => {
        if (current) {
          set(data)
          select(data.assets[0]?.id || '')
          choose(new Set())
          turn(0)
        }
      })
      .catch((e: Error) => {
        if (current) fail(e.message)
      })
      .finally(() => {
        if (current) wait(false)
      })
    return () => {
      current = false
    }
  }, [project, version])
  async function check(params: object) {
    const preview = await service<Preview>('preview', params)
    open({ params, preview })
  }
  function answer(file: File) {
    if (!fileFor) return
    void run(async () => {
      if (!/\.xlsx$/i.test(file.name)) throw Error('请选择该批次的 .xlsx 答复')
      const encoded = (await encodeFile(file)).encoded
      try {
        if (draftMode) {
          const view = await service<Draft>('draftPreview', { id: fileFor.id, encoded })
          setDraftNote('')
          setDraftOk(false)
          setDraftImpact(false)
          showDraft({ round: fileFor, encoded, view })
          return
        }
        await check({ method: 'answer', id: fileFor.id, encoded })
      } catch (e) {
        const text = (e as Error).message
        if (text.includes('公式单元格')) {
          hold({ round: fileFor, encoded, draft: draftMode, error: text })
          return
        }
        throw e
      }
    })
  }
  function solidify() {
    if (!formula) return
    const pending = formula
    hold(undefined)
    void run(async () => {
      if (pending.draft) {
        const view = await service<Draft>('draftPreview', {
          id: pending.round.id,
          encoded: pending.encoded,
          solidify: true,
        })
        setDraftNote('')
        setDraftOk(false)
        setDraftImpact(false)
        showDraft({ round: pending.round, encoded: pending.encoded, view, solidify: true })
        return
      }
      await check({ method: 'answer', id: pending.round.id, encoded: pending.encoded, solidify: true })
    })
  }
  const errorLine = error && (
    <div className="qa-warn" role="alert">
      {error}
    </div>
  )
  const scenes = info?.scenes || [],
    rounds = info?.rounds || [],
    entries = info?.changes || []
  const selected = scenes.filter((s) => chosen.has(s.id))
  const filtered = scenes.filter(
    (s) =>
      (!only || s.gaps || !s.target || !s.links) &&
      inText(search, s.id, s.table, s.target, s.label, s.theme, s.name, s.owner),
  )
  const all = !!filtered.length && filtered.every((s) => chosen.has(s.id))
  const list = rounds.filter(
    (r) => (!only || !r.ended) && inText(search, r.id, r.title, r.owner, r.actor, r.due, ...r.scenes),
  )
  const accepted = entries.filter((r) =>
    inText(search, r.title, r.note, r.actor, 'V' + r.version, r.form || ''),
  )
  const count = [filtered.length, list.length, accepted.length][tab]
  const begin = page * 25,
    end = begin + 25
  const total = scenes.reduce((n, s) => n + s.links, 0)
  const gaps = scenes.reduce((n, s) => n + s.gaps, 0)
  const active = rounds.filter((r) => !r.ended)
  const overdue = active.filter((r) => r.due && r.due < today())
  const planned = selected.reduce((n, s) => n + s.links, 0)
  const waiting = () => (busy ? <Spinner /> : null)
  return (
    <div className="qa qa-panel qa-stack iv-desk">
      <input
        type="file"
        ref={input}
        hidden
        accept=".xlsx"
        aria-label="上传访谈答复"
        onChange={(e) => {
          const f = e.target.files?.[0]
          e.target.value = ''
          if (f) answer(f)
        }}
      />
      <div className="qa-bar">
        <div>
          <h2>访谈协同 {version > 0 && <span className="qa-tag">工作簿 V{version}</span>}</h2>
          <p>按场景收集业务答复，或从已登记的客户字典补录来源。</p>
        </div>
        <div className="qa-line">
          <button className="secondary" onClick={() => void run(load)} disabled={busy}>
            <RefreshCw size={14} />
            刷新
          </button>
          <button className="secondary" onClick={link}>
            源表联调
            <ArrowUpRight size={15} />
          </button>
        </div>
      </div>
      {(dirty || !version) && (
        <div className="qa-bar qa-note">
          请先保存当前工作簿，访谈批次和采纳记录会绑定到归档版本。
          <button className="secondary" disabled={!can} onClick={archive}>
            保存工作簿版本
          </button>
        </div>
      )}
      {!dirty && mismatch && (
        <div className="qa-bar qa-warn">
          项目已有 V{info.version}，请同步后继续。
          <button className="secondary" onClick={reload}>
            同步最新版本
          </button>
        </div>
      )}
      {!create && !history && errorLine}
      {busy && !create && !history && (
        <div className="qa-line">
          <Spinner />
          正在处理访谈资料…
        </div>
      )}
      {info && !!version && (
        <>
          <div className="qa-tabs">
            <div>
              {tabs.map((x, i) => (
                <button key={x} className={tab === i ? 'selected' : ''} onClick={() => go(i)}>
                  {x}
                  <small>{[scenes.length, rounds.length, entries.length][i]}</small>
                </button>
              ))}
            </div>
            <small>
              {gaps} / {total} 行有缺项　{active.length} 批待结　
              {overdue.length > 0 && <span className="qa-tag bad">{overdue.length} 批逾期</span>}
            </small>
          </div>
          {tab === 0 && scenes.length > 0 && (
            <div className="qa-bar iv-action">
              <div>
                <b>
                  已选 {chosen.size} 个场景 · {planned} 条取数
                </b>
                {!!chosen.size && (
                  <button className="link" onClick={() => choose(new Set())}>
                    取消选择
                  </button>
                )}
                <p>
                  {info.assets.length
                    ? '匹配只生成建议，需要逐行审核。'
                    : '如需匹配来源，请先在项目资产中登记客户元数据。'}
                </p>
              </div>
              <div className="qa-line">
                {!!info.assets.length && (
                  <>
                    <select aria-label="匹配客户字典" value={asset} onChange={(e) => select(e.target.value)}>
                      {info.assets.map((a) => (
                        <option key={a.id} value={a.id}>
                          {a.system} · V{a.version}
                        </option>
                      ))}
                    </select>
                    <button
                      className="secondary"
                      disabled={disabled || !asset || !chosen.size}
                      onClick={() => void run(() => check({ ...scope, method: 'match', asset }))}
                    >
                      <DatabaseZap size={16} />
                      字典匹配
                    </button>
                  </>
                )}
                <button
                  className="primary"
                  disabled={disabled || !chosen.size}
                  onClick={() => {
                    fail('')
                    subject(
                      (selected[0]?.label || selected[0]?.name || '') +
                        (chosen.size > 1 ? '等 ' + chosen.size + ' 个场景' : '') +
                        '取数确认',
                    )
                    assign(selected[0]?.owner || '')
                    date('')
                    agree(false)
                    showSplit(undefined)
                    plan(true)
                    void run(async () => {
                      showSplit(await service<SplitPlan>('split', scope))
                    })
                  }}
                >
                  <ClipboardList size={16} />
                  创建访谈
                </button>
              </div>
            </div>
          )}
          <div className="qa-bar">
            <div className="qa-line iv-filters">
              <input
                type="search"
                value={search}
                placeholder={hints[tab]}
                aria-label={hints[tab]}
                onChange={(e) => {
                  find(e.target.value)
                  turn(0)
                }}
              />
              {tab !== 2 && (
                <label className="qa-consent">
                  <input
                    type="checkbox"
                    checked={only}
                    onChange={(e) => {
                      limit(e.target.checked)
                      turn(0)
                    }}
                  />
                  {tab ? '只看未结束' : '只看有缺项'}
                </label>
              )}
              <small>
                共 {count} {tab === 1 ? '批' : '条'}
              </small>
            </div>
            <Pages page={page} count={count} turn={turn} />
          </div>
          {!count ? (
            <div className="qa-blank">
              <BookMarked size={27} />
              {search || only
                ? '暂无符合条件的记录'
                : [
                    '请在工作簿中维护取数场景，保存版本后再创建访谈。',
                    '选择取数场景并创建访谈后，可在这里下载 Excel 并接收答复。',
                    '确认回填或字典匹配后，可在这里复查每个单元格的变更。',
                  ][tab]}
              {tab > 0 && (
                <button className="link" onClick={() => go(0)}>
                  选择取数场景
                </button>
              )}
            </div>
          ) : (
            <div className="qa-scroll iv-list" key={tab + search + page + String(only)}>
              {tab === 0 ? (
                <table>
                  <thead>
                    <tr>
                      <th>
                        <input
                          type="checkbox"
                          aria-label="选择全部筛选场景"
                          checked={all}
                          disabled={!can}
                          onChange={(e) =>
                            choose(
                              resel(
                                chosen,
                                filtered.map((s) => s.id),
                                e.target.checked,
                              ),
                            )
                          }
                        />
                      </th>
                      <th>取数场景</th>
                      <th>目标表</th>
                      <th>取数行</th>
                      <th>待核实项</th>
                      <th>负责人</th>
                      <th>缺项行占比</th>
                    </tr>
                  </thead>
                  <tbody>
                    {filtered.slice(begin, end).map((s) => (
                      <tr key={s.id} className={chosen.has(s.id) ? 'qa-target' : ''}>
                        <td>
                          <input
                            type="checkbox"
                            checked={chosen.has(s.id)}
                            aria-label={'选择场景 ' + s.id}
                            disabled={!can}
                            onChange={(e) => choose(resel(chosen, [s.id], e.target.checked))}
                          />
                        </td>
                        <td>
                          <b>{s.name || s.id}</b>
                          <small>
                            {s.id} · {s.theme || s.table}
                          </small>
                        </td>
                        <td>
                          {s.label || s.table}
                          <small>{s.target || '待确认物理表'}</small>
                        </td>
                        <td>
                          {s.links} 行<small>{s.fields} 个目标字段</small>
                        </td>
                        <td>
                          {s.missing + s.types + s.rules > 0 ? (
                            <div className="iv-tags">
                              {s.missing > 0 && <span className="qa-tag watch">来源 {s.missing}</span>}
                              {s.types > 0 && <span className="qa-tag hold">类型 {s.types}</span>}
                              {s.rules > 0 && <span className="qa-tag">加工 {s.rules}</span>}
                            </div>
                          ) : s.gaps ? (
                            '需核对定义'
                          ) : !s.links ? (
                            '缺取数行'
                          ) : !s.target ? (
                            '缺目标表'
                          ) : (
                            '未发现缺项'
                          )}
                        </td>
                        <td>{s.owner || '未指定'}</td>
                        <td>
                          <div className="iv-meter">
                            <i>
                              <span style={{ width: (s.gaps / Math.max(1, s.links)) * 100 + '%' }} />
                            </i>
                            {s.gaps} / {s.links}
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              ) : tab === 1 ? (
                <table>
                  <thead>
                    <tr>
                      <th>访谈主题</th>
                      <th>范围</th>
                      <th>责任人 · 计划日期</th>
                      <th>进度</th>
                      <th>已采纳</th>
                      <th>操作</th>
                    </tr>
                  </thead>
                  <tbody>
                    {list.slice(begin, end).map((r) => (
                      <tr key={r.id}>
                        <td>
                          <b>{r.title}</b>
                          <small>
                            V{r.base} · {r.id.slice(0, 8)}
                          </small>
                        </td>
                        <td>
                          {r.scenes.length} 个场景<small>{r.amount} 行</small>
                        </td>
                        <td>
                          {r.owner}
                          <small>{r.due || '未设日期'}</small>
                        </td>
                        <td>
                          {r.ended ? (
                            <span className="qa-tag ok">已结束</span>
                          ) : r.due && r.due < today() ? (
                            <span className="qa-tag bad">已逾期</span>
                          ) : (
                            <span className="qa-tag watch">待结</span>
                          )}
                        </td>
                        <td>
                          {r.replies ? (
                            <button
                              className="link"
                              onClick={() => {
                                go(2)
                                find(r.id)
                              }}
                            >
                              {r.replies} 次
                            </button>
                          ) : (
                            '—'
                          )}
                        </td>
                        <td>
                          <div className="qa-line">
                            {!r.ended && (
                              <>
                                <button
                                  className="link"
                                  disabled={!access.can('internal') || busy}
                                  onClick={() => void run(() => downloadForm(project, r, false, true, actor))}
                                >
                                  <FileDown size={14} />
                                  下载表格
                                </button>
                                <button
                                  className="link"
                                  disabled={!access.can('internal') || busy}
                                  onClick={() => {
                                    setPlainScope('')
                                    setPlainOk(false)
                                    setPlain({ form: r, followup: false })
                                  }}
                                >
                                  下载含原文表格
                                </button>
                                {info?.todoForms?.includes(r.id) && (
                                  <>
                                    <button
                                      className="link"
                                      disabled={!access.can('internal') || busy}
                                      onClick={() => void run(() => downloadForm(project, r, true, true, actor))}
                                    >
                                      <FileDown size={14} />
                                      生成追问清单
                                    </button>
                                    <button
                                      className="link"
                                      disabled={!access.can('internal') || busy}
                                      onClick={() => {
                                        setPlainScope('')
                                        setPlainOk(false)
                                        setPlain({ form: r, followup: true })
                                      }}
                                    >
                                      生成含原文追问清单
                                    </button>
                                  </>
                                )}
                                <button
                                  className="link"
                                  disabled={disabled}
                                  onClick={() => {
                                    setDraftMode(false)
                                    pick(r)
                                    input.current?.click()
                                  }}
                                >
                                  <Upload size={14} />
                                  导入答复
                                </button>
                                <button
                                  className="link"
                                  disabled={disabled}
                                  onClick={() => {
                                    setDraftMode(true)
                                    pick(r)
                                    input.current?.click()
                                  }}
                                >
                                  <ClipboardList size={14} />
                                  生成修订草稿
                                </button>
                              </>
                            )}
                            <button
                              className="link"
                              disabled={busy}
                              onClick={() =>
                                void run(async () => {
                                  why('')
                                  view({ round: r, events: await service<Event[]>('history', { id: r.id }) })
                                })
                              }
                            >
                              <History size={14} />
                              进度
                            </button>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              ) : (
                <table>
                  <thead>
                    <tr>
                      <th>采纳来源</th>
                      <th>归档版本</th>
                      <th>改动</th>
                      <th>采纳人 · 时间</th>
                      <th>依据</th>
                      <th>操作</th>
                    </tr>
                  </thead>
                  <tbody>
                    {accepted.slice(begin, end).map((r) => (
                      <tr key={r.id}>
                        <td>
                          <b>{r.title}</b>
                        </td>
                        <td>V{r.version}</td>
                        <td>
                          {r.summary.rows} 行 · {r.summary.cells} 格
                          <small>涉及 {r.summary.scenes} 个场景</small>
                        </td>
                        <td>
                          {r.actor}
                          <small>{formatTime(r.created)}</small>
                        </td>
                        <td>{r.note}</td>
                        <td>
                          <button
                            className="link"
                            disabled={busy}
                            onClick={() =>
                              void run(async () =>
                                open({ entry: r, accepted: await service<Snapshot>('change', { id: r.id }) }),
                              )
                            }
                          >
                            查看变更
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          )}
          <small>
            {tab === 0
              ? '缺项按已登记取数行统计，同一行可能有多种缺项。完整性和可执行性请以源表联调预检为准。'
              : tab === 1
                ? '同一批次可分多次回填。请通过客户批准的渠道传递文件。'
                : '保留已采纳的答复和来源版本。未选中的答复不存入项目。'}
          </small>
        </>
      )}
      {create && (
        <Overlay
          title="创建访谈"
          onClose={() => {
            if (!busy) {
              plan(false)
              showSplit(undefined)
            }
          }}
          footer={
            <>
              <button
                className="secondary"
                disabled={busy}
                onClick={() => {
                  plan(false)
                  showSplit(undefined)
                }}
              >
                取消
              </button>
              <button
                className="primary"
                disabled={
                  disabled || !title.trim() || !owner.trim() || !confirmed || !split || !!split.blocked
                }
                onClick={() =>
                  void run(async () => {
                    const result = await service<{ id: string; ids: string[] }>('create', {
                      ...scope,
                      title,
                      owner,
                      due,
                      confirmed,
                      split: !!split?.over,
                    })
                    plan(false)
                    showSplit(undefined)
                    go(1)
                    await load()
                    message(
                      result.ids.length > 1
                        ? '已按场景拆成 ' + result.ids.length + ' 批，可分别下载回填表。'
                        : '已创建访谈 ' + result.id.slice(0, 8) + '，可下载回填表。',
                    )
                  })
                }
              >
                {waiting()}
                {split?.over && !split.blocked ? '按建议拆成 ' + split.batches.length + ' 批' : '创建批次'}
              </button>
            </>
          }
        >
          <div className="qa qa-stack">
            <div className="qa-note">
              V{version} · {chosen.size} 个场景 · {planned} 条取数
              {split && <>　· {split.rows} 行记录</>}
              <details>
                <summary>核对范围</summary>
                {selected.map((s) => (
                  <div key={s.id}>
                    {s.id}　{s.name} · {s.label}
                  </div>
                ))}
              </details>
              {split?.blocked && <p>{split.blocked}</p>}
              {split?.over && !split.blocked && (
                <div>
                  <p>
                    所选范围超过每批 5,000 条取数映射或 15,000 行。已按场景建议拆成 {split.batches.length}{' '}
                    批，各批行标识保持不变，可分别下载回填。
                  </p>
                  {split.batches.map((batch, i) => (
                    <div key={batch.scenes.join(',')}>
                      第 {i + 1} 批 · {batch.scenes.length} 个场景 · {batch.links} 条取数 · {batch.rows} 行
                      <small>　{batch.scenes.join('、')}</small>
                    </div>
                  ))}
                </div>
              )}
            </div>
            <label>
              访谈主题
              <input maxLength={90} value={title} onChange={(e) => subject(e.target.value)} />
            </label>
            <label>
              访谈责任人
              <input
                placeholder="人员或业务组"
                maxLength={40}
                value={owner}
                onChange={(e) => assign(e.target.value)}
              />
            </label>
            <label>
              计划日期（可选）
              <input type="date" value={due} onChange={(e) => date(e.target.value)} />
            </label>
            <label className="qa-consent">
              <input type="checkbox" checked={confirmed} onChange={(e) => agree(e.target.checked)} />
              已核实授权范围，允许在项目内提供所选场景及其目标表、字段和取数定义。
            </label>
            {errorLine}
          </div>
        </Overlay>
      )}
      {history && (
        <Overlay
          title={history.round.title}
          onClose={() => !busy && view(undefined)}
          footer={
            can ? (
              <button
                className="primary"
                disabled={busy || !note.trim()}
                onClick={() =>
                  void run(async () => {
                    await service('toggle', { id: history.round.id, ended: !history.round.ended, note })
                    view(undefined)
                    await load()
                    message('访谈进度已更新')
                  })
                }
              >
                {waiting()}
                {history.round.ended ? '重新开放' : '结束访谈'}
              </button>
            ) : null
          }
        >
          <div className="qa qa-stack">
            <div className="qa-note">
              V{history.round.base} · {history.round.owner}　{history.round.scenes.join('、')}
            </div>
            {history.events.map((e, n) => (
              <div key={n}>
                <b>
                  {e.actor} · {e.kind === 'export' ? '导出' : e.ended ? '结束' : '开放'}　
                </b>
                <small>{formatTime(e.created)}</small>
                <p>{e.note}</p>
              </div>
            ))}
            {can && (
              <label>
                {history.round.ended ? '重新开放原因' : '访谈结论'}
                <textarea value={note} maxLength={300} onChange={(e) => why(e.target.value)} />
              </label>
            )}
            {errorLine}
          </div>
        </Overlay>
      )}
      {!!info?.todos.length && tab === 1 && (
        <div className="iv-action">
          <b>未确认待办</b>
          <p>保存修订草稿后，空白、待核实和冲突项仍留在这里，确认前不会写入工作簿。可按批次生成追问清单，答复仍导入原批次并走同一预检与审计。</p>
          <ul>
            {info.todos.slice(0, 12).map((item) => (
              <li key={item.form + item.sheet + item.row + item.reason}>
                <button className="link" onClick={() => locate(item.sheet, item.row)}>
                  {item.sheet} 第 {item.row} 行
                </button>
                　{item.subject} · {item.reason}
              </li>
            ))}
          </ul>
        </div>
      )}
      {formula && (
        <Overlay
          title="答复含公式"
          onClose={() => hold(undefined)}
          footer={
            <>
              <button className="secondary" onClick={() => hold(undefined)}>
                取消
              </button>
              <button className="primary" disabled={busy} onClick={solidify}>
                按显示值固化
              </button>
            </>
          }
        >
          <p>{formula.error}</p>
          <p>固化只采用工作簿里已经保存的显示缓存，不重新计算公式。没有缓存的单元格不能固化。原公式会写入采纳审计。</p>
        </Overlay>
      )}
      {draft && (
        <Overlay
          title={'修订草稿 · ' + draft.round.title}
          onClose={() => showDraft(undefined)}
          footer={
            <>
              <button className="secondary" onClick={() => showDraft(undefined)}>
                取消
              </button>
              <button
                disabled={
                  busy ||
                  !draftOk ||
                  !draftNote.trim() ||
                  (!!draft.view.summary?.regressions.length && !draftImpact)
                }
                onClick={() =>
                  void run(async () => {
                    const saved = await service<{ version: number; saved: boolean }>('draftSave', {
                      id: draft.round.id,
                      encoded: draft.encoded,
                      solidify: draft.solidify === true,
                      token: draft.view.token,
                      note: draftNote,
                      confirmed: true,
                      acceptImpact: draftImpact,
                    })
                    showDraft(undefined)
                    message(
                      saved.saved
                        ? '已保存修订草稿 V' + saved.version + '，正在进入源表联调预检'
                        : '没有可写入的已确认行，未确认项已记为待办',
                    )
                    precheck()
                  })
                }
              >
                {draft.view.confirmed.length ? '保存并进入源表联调' : '记下待办'}
              </button>
            </>
          }
        >
          <p>
            已确认 {draft.view.confirmed.length} 行将写入新版本。未确认 {draft.view.todos.length}{' '}
            项保持待办。预检将核对 {draft.view.precheck.scenes} 个场景、{draft.view.precheck.fields} 个字段。
          </p>
          <FormulaList items={draft.view.formulas} />
          {!!draft.view.confirmed.length && (
            <ul>
              {draft.view.confirmed.slice(0, 8).map((item) => (
                <li key={item.id}>
                  {item.subject} ·{' '}
                  {item.changes
                    .filter((c) => !item.held?.includes(c.field) && c.current !== c.after)
                    .map((c) => c.field)
                    .join('、')}
                  {item.reason ? <small>{item.reason}</small> : null}
                </li>
              ))}
            </ul>
          )}
          {!!draft.view.todos.length && (
            <ul>
              {draft.view.todos.slice(0, 8).map((item) => (
                <li key={item.sheet + item.row + item.reason}>
                  {item.subject} · {item.reason}
                </li>
              ))}
            </ul>
          )}
          <label>
            采纳依据
            <textarea value={draftNote} maxLength={500} onChange={(e) => setDraftNote(e.target.value)} />
          </label>
          <label>
            <input type="checkbox" checked={draftOk} onChange={(e) => setDraftOk(e.target.checked)} />
            已核实已确认行和仍待办的未确认项
          </label>
          {!!draft.view.summary?.regressions.length && (
            <label>
              <input type="checkbox" checked={draftImpact} onChange={(e) => setDraftImpact(e.target.checked)} />
              接受回填后需要重新修正的场景
            </label>
          )}
          {errorLine}
        </Overlay>
      )}
      {plain && (
        <Overlay
          title={plain.followup ? '导出含原文追问清单' : '导出含原文访谈表'}
          onClose={() => {
            if (!busy) setPlain(undefined)
          }}
          footer={
            <>
              <button className="secondary" disabled={busy} onClick={() => setPlain(undefined)}>
                取消
              </button>
              <button
                disabled={busy || !plainOk || !plainScope.trim()}
                onClick={() =>
                  void run(async () => {
                    await downloadForm(project, plain.form, plain.followup, false, actor, plainScope.trim())
                    setPlain(undefined)
                  })
                }
              >
                确认导出
              </button>
            </>
          }
        >
          <p>含原文的表格可能带有客户字段、过滤条件和访谈纪要。请只在授权范围内传递，并填写本次导出范围。</p>
          <label>
            导出范围
            <input
              value={plainScope}
              maxLength={200}
              onChange={(e) => setPlainScope(e.target.value)}
              placeholder="例如：发给信贷组核对本批来源"
            />
          </label>
          <label>
            <input type="checkbox" checked={plainOk} onChange={(e) => setPlainOk(e.target.checked)} />
            已确认本次导出的授权范围
          </label>
          {errorLine}
        </Overlay>
      )}
      {review && (
        <InterviewReview
          project={project}
          actor={actor}
          data={review}
          close={() => open(undefined)}
          inspect={locate}
          done={(v) => {
            open(undefined)
            go(2)
            reload()
            message('已归档至 V' + v + '，请重新运行联调验证')
          }}
        />
      )}
    </div>
  )
}
