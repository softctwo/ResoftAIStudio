import { useState, useEffect } from 'react'
import {
  ArrowUpRight,
  RefreshCw,
  ArrowRight,
  FileStack,
  Sparkles,
  ClipboardCheck,
  BookOpen,
  Clock3,
  LockKeyhole,
} from 'lucide-react'
import { useAccess } from './Access'
import { formatTime } from './domain'
import { Overlay, Spinner } from './common'
import { FolioEditor } from './FolioEditor'
import { keepVolumes, resetShares } from './folio'
import { DossierReview, IssueRows } from './DossierReview'
import {
  badge,
  blank,
  label,
  request,
  readiness,
  includesSample,
  clientSelection,
  type DeskProps,
  type Item,
  type Suggestion,
  type Form,
  type Checked,
  type Detail,
  type Listing,
} from './dossier'
import './quality.css'
import './dossier.css'

const groupNames = ['候选成果', '遗留问题', '交接记录']
function contains(search: string, ...s: string[]) {
  return s.join(' ').toLowerCase().includes(search.trim().toLowerCase())
}
function shift(keys: string[], selected: string[], yes: boolean) {
  const set = new Set(keys)
  for (const k of selected)
    if (yes) set.add(k)
    else set.delete(k)
  return [...set]
}

type GridProps = {
  data: Listing
  form: Form
  change: (f: Form) => void
  visit: DeskProps['visit']
  can: boolean
}
function Picking({ data, form, change, visit, can }: GridProps) {
  const [search, find] = useState('')
  const [kind, group] = useState('')
  const [filter, ready] = useState('')
  const [page, turn] = useState(0)
  const all = data.items
  const labels = data.labels
  const matched = all.filter(
    (i) =>
      (!kind || i.kind === kind) &&
      (!filter || (filter === '已选成果' && form.selected.includes(i.key)) || readiness(i) === filter) &&
      contains(search, i.title, i.summary, i.revision, labels[i.kind], i.id, ...i.blocks, ...i.warnings),
  )
  const showing = matched.slice(page * 40, page * 40 + 40)
  function mark(items: Item[], on: boolean) {
    change({
      ...form,
      selected: shift(
        form.selected,
        items.map((i) => i.key),
        on,
      ),
    })
    if (filter === '已选成果') turn(0)
  }
  return (
    <>
      <div className="qa-bar">
        <div className="qa-line ds-filters">
          <input
            type="search"
            aria-label="搜索成果"
            placeholder="搜索成果、摘要或工作项"
            value={search}
            onChange={(e) => {
              find(e.target.value)
              turn(0)
            }}
          />
          <select
            aria-label="工作项"
            value={kind}
            onChange={(e) => {
              group(e.target.value)
              turn(0)
            }}
          >
            <option value="">全部工作项</option>
            {Object.entries(labels)
              .filter(([k]) => all.some((x) => x.kind === k))
              .map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
          </select>
          <select
            aria-label="核对结果"
            value={filter}
            onChange={(e) => {
              ready(e.target.value)
              turn(0)
            }}
          >
            <option value="">全部结果</option>
            {['可归档', '需说明', '需处理', '已选成果'].map((k) => (
              <option key={k}>{k}</option>
            ))}
          </select>
        </div>
        <div className="qa-line">
          <small>共 {matched.length} 份</small>
          {matched.length > 40 && (
            <>
              <button className="link" disabled={!page} onClick={() => turn(page - 1)}>
                上一页
              </button>
              {page + 1} / {Math.ceil(matched.length / 40)}
              <button
                className="link"
                disabled={(page + 1) * 40 >= matched.length}
                onClick={() => turn(page + 1)}
              >
                下一页
              </button>
            </>
          )}
        </div>
      </div>
      {matched.length ? (
        <div className="qa-scroll ds-table" key={search + kind + filter + page}>
          <table>
            <thead>
              <tr>
                <th>
                  <input
                    aria-label="选择本页"
                    type="checkbox"
                    disabled={!can}
                    checked={!!showing.length && showing.every((i) => form.selected.includes(i.key))}
                    onChange={(e) => mark(showing, e.target.checked)}
                  />
                </th>
                <th>工作项</th>
                <th>成果 · 版本</th>
                <th>核对摘要</th>
                <th>结果</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              {showing.map((x) => (
                <tr key={x.key} className={form.selected.includes(x.key) ? 'qa-target' : ''}>
                  <td>
                    <input
                      type="checkbox"
                      aria-label={'选择 ' + x.title}
                      disabled={!can}
                      checked={form.selected.includes(x.key)}
                      onChange={(e) => mark([x], e.target.checked)}
                    />
                  </td>
                  <td>
                    {labels[x.kind]}
                    {x.sample && (
                      <div>
                        <span className="qa-tag watch">演练</span>
                      </div>
                    )}
                  </td>
                  <td>
                    <b>{x.title}</b>
                    <small>
                      {x.revision}　·　{formatTime(x.updated)}
                    </small>
                  </td>
                  <td>
                    {x.summary}
                    {(x.blocks.length > 0 || x.warnings.length > 0) && (
                      <small className="ds-why">{[...x.blocks, ...x.warnings].join(' · ')}</small>
                    )}
                  </td>
                  <td>
                    <span className={badge(readiness(x))}>{readiness(x)}</span>
                  </td>
                  <td>
                    <button className="link" onClick={() => visit(x)}>
                      查看来源
                      <ArrowUpRight size={13} />
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="qa-nothing">未找到符合筛选的成果</div>
      )}
      <small>
        每个联调、测试和核对系列只列出最新有效轮次。提交前将重新校验文件指纹，原始明细不随清单交付。
      </small>
    </>
  )
}

type Layer = { detail: Detail } | { checked: Checked; form: Form }
export default function DossierDesk({
  project,
  projectName,
  actor,
  model,
  focus,
  message,
  visit,
  goto,
}: DeskProps) {
  const access = useAccess()
  const [data, set] = useState<Listing>()
  const [tab, show] = useState(0)
  const [form, edit] = useState<Form>(blank)
  const [busy, wait] = useState(false)
  const [error, fail] = useState('')
  const [layer, open] = useState<Layer>()
  const [settings, configure] = useState(false)
  const [books, compose] = useState(false)
  const [suggestion, suggest] = useState<Suggestion>()
  const [search, find] = useState('')
  const [pending, only] = useState(false)
  const [records, more] = useState(40)
  const can = access.can('analysis')
  const ask = <T,>(op: string, params: object = {}) => request<T>(project, op, { actor, ...params })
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
  function refresh(id?: string) {
    void run(async () => {
      const data = await ask<Listing>('index')
      set(data)
      if (id) {
        show(2)
        find('')
        only(false)
        open({ detail: await ask<Detail>('detail', { id }) })
      }
    })
  }
  useEffect(() => refresh(focus), [project, focus])
  function reset() {
    edit(blank())
    suggest(undefined)
    configure(false)
    fail('')
  }
  function change(v: Form) {
    const delivered =
      v.scope === 'client' ? clientSelection(project, data?.items || [], v.selected) : v.selected
    const folio = data ? keepVolumes(data, delivered, v.folio) : v.folio
    edit({ ...v, folio })
    suggest(undefined)
    fail('')
  }
  function details(id: string) {
    void run(async () => open({ detail: await ask<Detail>('detail', { id }) }))
  }
  if (!data)
    return (
      <div className="qa qa-panel qa-stack">
        <div className="qa-line">
          {busy ? (
            <Spinner />
          ) : (
            <button className="secondary" onClick={() => refresh()}>
              重试
            </button>
          )}
          {error || '正在检查可交付成果…'}
        </div>
      </div>
    )
  const selected = data.items.filter((i) => form.selected.includes(i.key))
  const delivered =
    form.scope === 'client'
      ? selected.filter((i) => clientSelection(project, data.items, [i.key]).length)
      : selected
  const blocked = selected.filter((x) => x.blocks.length)
  const missed = form.selected.length - selected.length
  const outstanding = data.records.filter((r) => r.state === '待复核')
  const history = data.records.filter(
    (r) =>
      (!pending || r.state === '待复核') &&
      contains(search, r.title, r.stage, r.actor, r.state, r.receipt, '#' + r.number),
  )
  const missing = data.profiles[form.stage]
    .filter((group) => !selected.some((x) => group.includes(x.kind)))
    .map((group) => group.map((k) => data.labels[k]).join('或'))
  function advise() {
    void run(async () => {
      const r = await ask<Suggestion>('advise', { stage: form.stage, model })
      suggest(r)
    })
  }
  function check() {
    void run(async () => {
      const checked = await ask<Checked>('prepare', form)
      configure(false)
      open({ checked, form })
    })
  }
  function copy(d: Detail) {
    const keys = new Set(d.info.items.map((x) => x.key))
    const selected = data!.items.filter((i) => keys.has(i.key)).map((x) => x.key)
    edit({
      scope: d.info.scope,
      stage: d.info.stage,
      parent: d.id,
      folio: resetShares(d.info.folio?.config),
      title: d.info.title,
      selected,
      projectConfirmed: false,
      note: d.info.note,
      outward: d.info.outward,
    })
    open(undefined)
    suggest(undefined)
    show(0)
    message('已按最新成果重编，沿用 ' + selected.length + ' 项。请重新核对版本和手写说明。')
  }
  const errorLine = error && (
    <div role="alert" className="qa-warn">
      {error}
    </div>
  )
  return (
    <div className="qa qa-panel qa-stack ds">
      <div className="ds-top">
        <div>
          <span className="ds-icon">
            <FileStack size={20} />
          </span>
          <div>
            <small>可选成果</small>
            <div>
              <strong>{data.items.length}</strong> 份　
              <small>{data.items.filter((x) => x.blocks.length).length} 份需处理</small>
            </div>
          </div>
        </div>
        <button onClick={() => show(1)}>
          <span className="ds-icon warm">
            <Clock3 size={20} />
          </span>
          <div>
            <small>未关闭问题</small>
            <div>
              <strong>{data.counts.open}</strong> 项　<small>{data.counts.high} 项高优先级</small>
            </div>
          </div>
        </button>
        <button
          onClick={() => {
            show(2)
            only(true)
            find('')
          }}
        >
          <span className="ds-icon green">
            <ClipboardCheck size={20} />
          </span>
          <div>
            <small>待复核交接单</small>
            <div>
              <strong>{outstanding.length}</strong> 份　<small>累计 {data.records.length} 份</small>
            </div>
          </div>
        </button>
      </div>
      {data.g01 && (
        <p className="qa-note" role="status">
          <b>{data.g01.label}</b>
          　{data.g01.message}
        </p>
      )}
      <div className="qa-tabs">
        <div>
          {groupNames.map((s, n) => (
            <button
              key={s}
              className={tab === n ? 'selected' : ''}
              onClick={() => {
                show(n)
                only(false)
                find('')
              }}
            >
              {s}
            </button>
          ))}
        </div>
        <div>
          {busy && <Spinner />}
          <button className="link" onClick={() => refresh()} disabled={busy}>
            <RefreshCw size={14} />
            刷新
          </button>
        </div>
      </div>
      {!settings && errorLine}
      {tab === 0 ? (
        <>
          <div className="qa-bar ds-stage">
            <div className="qa-line">
              <select
                aria-label="交接阶段"
                value={form.stage}
                onChange={(e) => change({ ...form, stage: e.target.value })}
              >
                {Object.keys(data.profiles).map((k) => (
                  <option key={k}>{k}</option>
                ))}
              </select>
              <button className="secondary" disabled={!can || busy} onClick={advise}>
                <Sparkles size={15} />
                智能整理
              </button>
              <button className="secondary" disabled={!can || busy} onClick={() => compose(true)}>
                <FileStack size={15} />
                {form.folio ? '成套文档 · ' + form.folio.volumes.length : '成套文档'}
              </button>
            </div>
            <div className="qa-line">
              <b>已选 {selected.length} 份</b>
              {blocked.length > 0 && <span className="qa-tag bad">{blocked.length} 份需处理</span>}
              {!!form.selected.length && (
                <button className="link" onClick={reset}>
                  清空
                </button>
              )}
              <button
                className="primary"
                disabled={!can || busy || !selected.length || selected.length > 200 || !!missed}
                onClick={() => {
                  fail('')
                  configure(true)
                }}
              >
                编制交接单
                <ArrowRight size={15} />
              </button>
            </div>
          </div>
          {missed > 0 ? (
            <div className="qa-warn">原选范围中有 {missed} 份成果失效。请清空后重新选择。</div>
          ) : selected.length > 200 ? (
            <div className="qa-warn">一份交接单最多选择 200 份成果。</div>
          ) : (
            <div className="ds-needs">
              {form.parent && <span className="qa-tag">重编</span>}
              <small>
                {missing.length
                  ? '本阶段客户交付尚缺　' + missing.join('、')
                  : selected.length
                    ? '已选范围覆盖当前阶段类别，请继续核对每份成果的状态。'
                    : '可选择任意业务成果。'}
              </small>
            </div>
          )}
          {suggestion && (
            <div className="qa-stack ds-advice">
              <div className="qa-bar">
                <div>
                  <h3>
                    <Sparkles size={16} />
                    交接助手 · 建议纳入 {suggestion.selected.length} 份
                  </h3>
                  <small>
                    {suggestion.mode}　·　跳过 {suggestion.skipped} 份标记为演练的成果
                    {suggestion.total > 200 ? '，只取最近 200 份' : ''}
                  </small>
                </div>
                <div className="qa-line">
                  <button className="link" onClick={() => suggest(undefined)}>
                    收起
                  </button>
                  {suggestion.selected.length > 0 && (
                    <button
                      className="secondary"
                      onClick={() =>
                        change({ ...form, selected: suggestion.selected, note: form.note || suggestion.note })
                      }
                    >
                      使用建议范围
                    </button>
                  )}
                </div>
              </div>
              {suggestion.actions.length ? (
                <ol>
                  {suggestion.actions.map((x, i) => (
                    <li key={i}>
                      <b>{x.label}</b> · {x.amount}　{x.action}
                    </li>
                  ))}
                </ol>
              ) : (
                <p>请按当前交付目标核实范围和必要的材料授权。</p>
              )}
            </div>
          )}
          {data.items.length ? (
            <Picking {...{ data, form, change, visit, can }} />
          ) : (
            <div className="qa-blank">
              <BookOpen size={27} />
              <h2>还没有可移交的成果</h2>
              <p>从项目要求、工作簿或数据测试开始。归档的工作结果将出现在这里。</p>
              <div className="qa-line">
                <button className="secondary" onClick={() => goto('法规与需求')}>
                  要求追踪
                </button>
                <button className="secondary" onClick={() => goto('ETL 开发')}>
                  取数设计
                </button>
                <button className="secondary" onClick={() => goto('数据测试')}>
                  启动测试
                </button>
              </div>
            </div>
          )}
        </>
      ) : tab === 1 ? (
        <>
          <div className="qa-bar">
            <p>台账状态随交接单一并锁定。问题变更后需要重编，客户摘要只带出分类统计和经复核的说明。</p>
            <button className="secondary" onClick={() => goto('问题台账')}>
              完整台账
            </button>
          </div>
          <IssueRows items={data.open} total={data.counts.open} visit={visit} />
        </>
      ) : (
        <>
          <div className="qa-line ds-filters">
            <input
              type="search"
              placeholder="搜索编号、主题、阶段或人员"
              value={search}
              onChange={(e) => find(e.target.value)}
            />
            <label className="qa-consent">
              <input type="checkbox" checked={pending} onChange={(e) => only(e.target.checked)} />
              只看待复核
            </label>
          </div>
          {history.length ? (
            <div className="qa-scroll ds-history">
              <table>
                <thead>
                  <tr>
                    <th>编号</th>
                    <th>交接主题</th>
                    <th>用途</th>
                    <th>提交人</th>
                    <th>状态</th>
                    <th>操作</th>
                  </tr>
                </thead>
                <tbody>
                  {history.slice(0, records).map((r) => (
                    <tr key={r.id}>
                      <td>#{r.number}</td>
                      <td>
                        <b>{r.title}</b>
                        <small>
                          {r.stage} · {r.amount} 份成果
                        </small>
                      </td>
                      <td>
                        {label(r.scope)}
                        {r.sample ? ' · 演练' : ''}
                      </td>
                      <td>
                        {r.actor}
                        <small>{formatTime(r.created)}</small>
                      </td>
                      <td>
                        <span className={badge(r.state)}>{r.state}</span>
                        {r.receipt && <small>{r.receipt}</small>}
                      </td>
                      <td>
                        <button className="link" disabled={busy} onClick={() => details(r.id)}>
                          查看交接单
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <div className="qa-nothing">
              {search || pending ? '没有符合条件的交接单' : '从候选成果中选择本次范围，再编制交接单。'}
            </div>
          )}
          {history.length > records && (
            <button className="secondary" onClick={() => more(records + 40)}>
              显示更多
            </button>
          )}
        </>
      )}
      {books && (
        <FolioEditor
          project={project}
          projectName={projectName}
          actor={actor}
          model={model}
          data={data}
          initial={form}
          finish={(next, checked) => {
            if (next) change(next)
            compose(false)
            if (next && checked) open({ checked, form: next })
          }}
        />
      )}
      {settings && (
        <Overlay
          title="编制交接单"
          size="qa-suggest"
          onClose={() => !busy && configure(false)}
          footer={
            <>
              <button className="secondary" disabled={busy} onClick={() => configure(false)}>
                返回选取
              </button>
              <button
                className="primary"
                disabled={
                  busy ||
                  !form.title.trim() ||
                  !delivered.length ||
                  (form.scope === 'client' && !form.projectConfirmed)
                }
                onClick={check}
              >
                {busy ? <Spinner /> : <ClipboardCheck size={15} />}预检交接
              </button>
            </>
          }
        >
          <div className="qa qa-stack">
            <div className="qa-info">
              <b>
                {form.stage} · {delivered.length} 份成果
              </b>
              <span>
                当前项目　{projectName}　·　
                {includesSample(
                  project,
                  data.items,
                  delivered.map((i) => i.key),
                )
                  ? '含合成演练样例'
                  : '未含合成演练样例'}
              </span>
              <span>
                {delivered.filter((x) => x.blocks.length).length} 份需处理　{data.counts.open} 项未关闭
              </span>
            </div>
            <label>
              交接主题（内部）
              <input
                maxLength={100}
                value={form.title}
                placeholder="例如　一期信贷报送回归成果"
                onChange={(e) => edit({ ...form, title: e.target.value })}
              />
            </label>
            <label>
              用途
              <select
                value={form.scope}
                onChange={(e) =>
                  change({ ...form, scope: e.target.value === 'internal' ? 'internal' : 'client' })
                }
              >
                <option value="internal">内部移交 · 允许携带未完成项</option>
                <option value="client">客户摘要 · 须通过阶段检查</option>
              </select>
            </label>
            <label>
              <span>
                <LockKeyhole size={13} /> 内部交接说明
              </span>
              <textarea
                rows={4}
                maxLength={1200}
                placeholder="有遗留项时填写负责人、处置动作和计划完成日"
                value={form.note}
                onChange={(e) => edit({ ...form, note: e.target.value })}
              />
            </label>
            {form.scope === 'client' && project !== 'huadong' && (
              <p className="qa-note">客户交付范围默认排除演练记录。交接清单仍把演练标为非正式回执，客户范围分册省略演练章节。</p>
            )}
            {form.scope === 'client' && (
              <label className="qa-consent">
                <input
                  aria-label="确认客户分册所属项目"
                  type="checkbox"
                  checked={!!form.projectConfirmed}
                  onChange={(e) => edit({ ...form, projectConfirmed: e.target.checked })}
                />
                已确认本次客户分册所属项目为「{projectName}」
              </label>
            )}
            {form.scope === 'client' && (
              <label>
                客户可见说明
                <textarea
                  rows={3}
                  maxLength={500}
                  placeholder="风险、处置安排及客户需要配合的事项，避免录入敏感内容"
                  value={form.outward}
                  onChange={(e) => edit({ ...form, outward: e.target.value })}
                />
              </label>
            )}
            {form.folio && (
              <div className="qa-note">
                已附 {form.folio.volumes.length} 份内部文档 ·{' '}
                {form.folio.volumes.filter((v) => v.share).length} 份客户分册　
                <button
                  className="link"
                  onClick={() => {
                    configure(false)
                    compose(true)
                  }}
                >
                  调整编排
                </button>
                　
                <button className="link" onClick={() => change({ ...form, folio: undefined })}>
                  移除全部分册
                </button>
              </div>
            )}
            <small>提交后锁定成果、问题版本和意见。确认前仍可返回调整，系统不会自动外发。</small>
            {errorLine}
          </div>
        </Overlay>
      )}
      {layer && (
        <DossierReview
          key={'detail' in layer ? layer.detail.count + '-' + layer.detail.id : 'preview'}
          project={project}
          actor={actor}
          visit={visit}
          labels={data.labels}
          current={layer}
          close={() => {
            if ('checked' in layer) {
              if (layer.form.folio) compose(true)
              else configure(true)
            }
            open(undefined)
          }}
          reload={(id) => {
            open(undefined)
            reset()
            refresh(id)
          }}
          copy={copy}
        />
      )}
    </div>
  )
}
