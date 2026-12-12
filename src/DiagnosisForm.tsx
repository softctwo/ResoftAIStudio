import { useState, useEffect } from 'react'
import { Archive, ArrowLeft, ClipboardCheck, AlertCircle, FileSearch, Plus, Sparkles } from 'lucide-react'
import { recordCode } from './domain'
import { useAccess } from './Access'
import { DiagnosisPicker } from './DiagnosisPicker'
import { Spinner } from './common'
import {
  dx,
  reference,
  shortId,
  contentNames,
  contentKeys,
  type Board,
  type Draft,
  type Observation,
  type Guide,
  type Proposed,
  type RecordDetail,
} from './diagnosis'

export function Observations({ items, record }: { items: Observation[]; record?: RecordDetail }) {
  return (
    <section className="dx-evidence">
      <h3>
        <FileSearch size={16} /> 来源问题 · {items.length}
      </h3>
      {items.map((r) => {
        const previous = record?.history[0].facts.find((x) => x.id === r.id)
        return (
          <details key={r.id}>
            <summary>
              {r.external || recordCode(r.id)}　{r.title}
              <p>
                {r.status} · {r.owner} · V{r.version}
                {r.reopenCount > 0 ? ' · 已重开 ' + r.reopenCount + ' 次' : ''}
              </p>
            </summary>
            {previous && previous.version !== r.version && (
              <p className="dx-warn">
                原锁定 V{previous.version} · {previous.status} · {previous.owner}
              </p>
            )}
            <b>信号与依据</b>
            <p>
              {r.theme} · {r.hints.join('、') || '人工判断'}
            </p>
            <b>原始证据</b>
            <p>{r.evidence || '未附证据'}</p>
            {r.reportedCause && (
              <>
                <b>外部根因说明</b>
                <p>{r.reportedCause}</p>
              </>
            )}
            <b>当前处置</b>
            <p>{r.note || '无说明'}</p>
            {r.task && <small>关联任务 {r.task}</small>}
            {r.retest && <small>复测任务 {r.retest}</small>}
          </details>
        )
      })}
    </section>
  )
}

const placeholders = {
  impact: '涉及哪些报表、报告期和记录，影响的方向与数量',
  reason: '差异在哪一步首次产生，依据哪些源行、规则或映射确认',
  solution: '明确修复位置、调整步骤与回退办法',
  proof: '记录版本、批次或任务编号、复现方式及实测结果',
  prevention: '下次交付前应补充的检查、例外样本与通过标准',
}
const limits = { impact: 1000, reason: 2000, solution: 2000, proof: 1200, prevention: 1200 }
export function DiagnosisForm({
  project,
  actor,
  board,
  plan: start,
  model,
  item,
  close,
  saved,
}: {
  project: string
  actor: string
  board: Board
  model: boolean
  plan: Proposed
  item?: RecordDetail
  close: () => void
  saved: (id: string, msg: string) => Promise<void>
}) {
  const access = useAccess()
  const [plan, replace] = useState(start)
  const [picking, pick] = useState(false)
  const [operator, name] = useState(actor)
  const [draft, set] = useState<Draft>(
    () =>
      item?.data || {
        title: plan.options[0].theme + ' · 问题复盘',
        theme: plan.options[0].theme,
        layer: '',
        owner: actor,
        due: '',
        reason: '',
        impact: '',
        solution: '',
        prevention: '',
        proof: '',
      },
  )
  const [comment, change] = useState('')
  const [ok, confirm] = useState(false)
  const [guide, tips] = useState<Guide>()
  const [error, fail] = useState('')
  const [busy, wait] = useState(false)
  const [kept, include] = useState(plan.items.map((r) => r.id))
  const picked = plan.items.filter((x) => kept.includes(x.id))
  const ready =
    !!picked.length &&
    draft.title.trim() &&
    draft.layer &&
    draft.owner.trim() &&
    operator.trim() &&
    (!item || item.stage !== '已复核' || comment.trim())
  const complete = contentKeys.every((k) => draft[k].trim()) && draft.theme !== '待研判'
  function update(p: Partial<Draft>) {
    set((d) => ({ ...d, ...p }))
    confirm(false)
    fail('')
  }
  useEffect(() => {
    let live = true
    tips(undefined)
    dx<Guide>(project, 'guide', { theme: draft.theme, id: item?.id })
      .then((r) => {
        if (live) tips(r)
      })
      .catch((e) => {
        if (live) fail(e.message)
      })
    return () => {
      live = false
    }
  }, [project, draft.theme, item?.id])
  function add(action: string, test: string, source: string) {
    const solution = [draft.solution, source, action].filter(Boolean).join('\n')
    const prevention = [draft.prevention, test].filter(Boolean).join('\n')
    if (solution.length > limits.solution || prevention.length > limits.prevention) {
      fail('当前内容较长，请精简后再引用')
      return
    }
    update({ solution, prevention })
  }
  async function save(op: 'save' | 'submit') {
    if (!ready || busy) return
    fail('')
    wait(true)
    try {
      const r = await dx<{ id: string }>(project, op, {
        ...(item ? reference(item) : {}),
        actor: operator,
        data: draft,
        comment,
        items: picked.map(reference),
        confirmed: ok,
      })
      await saved(r.id, op === 'save' ? '草稿已保存在本项目' : '已提交归因复核')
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
          <button className="icon-btn" aria-label="取消填写" disabled={busy} onClick={close}>
            <ArrowLeft size={19} />
          </button>
          <h2>{item ? '修订归因' : '新建归因复盘'}</h2>
        </div>
        <div className="dx-line">
          <small>仅项目内可见</small>
          <button className="secondary" disabled={busy || !ready} onClick={() => void save('save')}>
            <Archive size={15} />
            保存归因草稿
          </button>
        </div>
      </div>
      {item?.stale && (
        <div className="dx-warn">
          来源问题有变化，以下证据已更新至当前版本。请对照原锁定版本，修订结论后重新提交复核。
        </div>
      )}
      <div className="dx-columns">
        <section className="card dx-pad dx-stack">
          <label>
            复盘标题
            <input value={draft.title} maxLength={120} onChange={(e) => update({ title: e.target.value })} />
          </label>
          <div className="dx-two">
            <label>
              排查信号
              <select value={draft.theme} onChange={(e) => update({ theme: e.target.value })}>
                {board.themes.map((s) => (
                  <option key={s}>{s}</option>
                ))}
              </select>
            </label>
            <label>
              根因所在环节
              <select value={draft.layer} onChange={(e) => update({ layer: e.target.value })}>
                <option value="">根据实际定位选择</option>
                {board.layers.map((s) => (
                  <option key={s}>{s}</option>
                ))}
              </select>
            </label>
            <label>
              整改责任人
              <input value={draft.owner} maxLength={40} onChange={(e) => update({ owner: e.target.value })} />
            </label>
            <label>
              计划整改日
              <input type="date" value={draft.due} onChange={(e) => update({ due: e.target.value })} />
            </label>
          </div>
          {contentKeys.map((k) => (
            <label key={k}>
              {contentNames[k]}
              <textarea
                rows={k === 'reason' ? 3 : 2}
                value={draft[k]}
                maxLength={limits[k]}
                placeholder={placeholders[k]}
                onChange={(e) => update({ [k]: e.target.value })}
              />
            </label>
          ))}
          {picked.length !== plan.items.length && (
            <p className="dx-warn">
              已排除 {plan.items.length - picked.length} 条。研判排序仍基于最初所选的问题，请核对最终范围。
            </p>
          )}
          {item && (
            <label>
              修订原因
              <textarea
                rows={2}
                maxLength={1000}
                value={comment}
                onChange={(e) => {
                  change(e.target.value)
                  confirm(false)
                }}
              />
            </label>
          )}
          <label>
            提报人
            <input
              value={operator}
              maxLength={40}
              disabled={access.team}
              onChange={(e) => {
                name(e.target.value)
                confirm(false)
              }}
            />
          </label>
          <label className="dx-check">
            <input type="checkbox" checked={ok} onChange={(e) => confirm(e.target.checked)} />
            已逐条核实 {picked.length} 条问题及根因依据，确认提交复核。
          </label>
          {(!complete || !ready) && (
            <p>
              <AlertCircle size={13} />{' '}
              请填写环节、影响、根因、处置、实测与预防措施。未能核实的内容可先保存草稿。
            </p>
          )}
          {error && (
            <div role="alert" className="form-error">
              {error}
            </div>
          )}
          <div className="dx-between">
            <button className="secondary" onClick={close} disabled={busy}>
              取消
            </button>
            <button
              className="primary"
              onClick={() => void save('submit')}
              disabled={busy || !ready || !complete || !ok}
            >
              {busy ? <Spinner /> : <ClipboardCheck size={15} />}提交归因复核
            </button>
          </div>
        </section>
        <div className="dx-stack">
          <section className="card dx-pad dx-guide">
            <h3>
              <Sparkles size={16} /> 排查建议 <small>{plan.mode}</small>
            </h3>
            <p>{plan.notice || '依据证据信号生成核查步骤。需人工确认根因。'}</p>
            <div className="dx-line">
              {plan.options.map((r) => (
                <button
                  aria-pressed={draft.theme === r.theme}
                  key={r.theme}
                  onClick={() => update({ theme: r.theme })}
                >
                  {r.theme} · {r.count}
                </button>
              ))}
            </div>
            {guide && (
              <>
                <p>{guide.check}</p>
                <b>纠正建议</b>
                <p>{guide.action}</p>
                <b>防复发样本</b>
                <p>{guide.test}</p>
                <button
                  className="link"
                  disabled={draft.solution.includes(guide.action)}
                  onClick={() => add(guide.action, guide.test, '')}
                >
                  <Plus size={14} />
                  引用措施和防复发建议
                </button>
                {guide.private.map((r) => (
                  <details key={r.id}>
                    <summary>
                      项目复盘 · {r.title} · V{r.version}
                    </summary>
                    <p>{r.solution}</p>
                    <p>{r.prevention}</p>
                    <button
                      className="link"
                      disabled={draft.solution.includes(shortId(r))}
                      onClick={() => add(r.solution, r.prevention, '参考项目复盘 ' + shortId(r))}
                    >
                      引用项目措施
                    </button>
                  </details>
                ))}
                {guide.library.map((r) => (
                  <details key={r.id}>
                    <summary>
                      公司知识 · {r.title} · V{r.version}
                    </summary>
                    <p>{r.solution}</p>
                    <p>{r.acceptance}</p>
                    <button
                      className="link"
                      disabled={draft.solution.includes(shortId(r))}
                      onClick={() => add(r.solution, r.acceptance, '参考公司知识 ' + shortId(r))}
                    >
                      引用共享方案
                    </button>
                  </details>
                ))}
              </>
            )}
          </section>
          <section className="card dx-pad">
            <button className="link" disabled={busy || picked.length >= 50} onClick={() => pick(true)}>
              <Plus size={14} />
              追加关联问题
            </button>
            {picking && (
              <DiagnosisPicker
                project={project}
                picked={picked}
                model={model}
                close={() => pick(false)}
                done={(updated) => {
                  replace(updated)
                  include(updated.items.map(reference).map((r) => r.id))
                  confirm(false)
                  pick(false)
                }}
              />
            )}
            {plan.items.length > 1 && (
              <details className="dx-choose">
                <summary>
                  调整范围 · 已选 {picked.length} / {plan.items.length}
                </summary>
                {plan.items.map((r) => (
                  <label key={r.id} className="dx-check">
                    <input
                      type="checkbox"
                      checked={kept.includes(r.id)}
                      onChange={(e) => {
                        include(e.target.checked ? [...kept, r.id] : kept.filter((k) => k !== r.id))
                        confirm(false)
                      }}
                    />
                    {r.title}
                  </label>
                ))}
              </details>
            )}
            <Observations items={picked} record={item} />
          </section>
        </div>
      </div>
    </>
  )
}
