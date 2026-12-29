import { useEffect, useState, useRef } from 'react'
import {
  ArrowLeft,
  Check,
  ClipboardCheck,
  FileSearch,
  History,
  Link2,
  Save,
  Sparkles,
  TriangleAlert,
} from 'lucide-react'
import { useAccess } from './Access'
import { Overlay, Spinner } from './common'
import {
  categories,
  color,
  editable,
  trace,
  type Draft,
  type FieldLink,
  type Full,
  type ProofLink,
  type TraceProps,
} from './trace'
import { CheckOriginal } from './NoticeLink'
import { Links, Picker, Timeline } from './TraceProof'

type Props = TraceProps & { book: number; id: string; close: () => void; done: (text: string) => void }
export function TraceForm(props: Props) {
  const { project, id, actor, book, close, done } = props
  const rights = useAccess()
  const [item, receive] = useState<Full>()
  const [draft, set] = useState<Draft>()
  const [phase, stage] = useState('form')
  const top = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const body = top.current?.closest('.dialog-body')
    if (body) body.scrollTop = 0
  }, [phase, item?.id])
  const [busy, wait] = useState(false)
  const [error, fail] = useState('')
  const [problems, block] = useState<string[]>()
  const [note, edit] = useState('')
  const [person, assign] = useState(actor)
  const [ok, ack] = useState(false)
  const [exempt, waive] = useState(false)
  const [reason, explain] = useState('')
  const [discard, ask] = useState(false)
  const [revision, bump] = useState(0)
  const enabled = !!item && editable(item.state) && rights.can('analysis')
  const review = item?.state === '待验收' && rights.can('accept') && item.canReview
  const reopen =
    item && (item.closed || item.state === '待重验' || item.state === '待验收') && rights.can('analysis')
  const dirty = !!item && JSON.stringify(item.details) !== JSON.stringify(draft)
  const exclude = draft?.category === '不适用'
  const final = ['check', 'review', 'return', 'reopen'].includes(phase)
  useEffect(() => {
    let live = true
    fail('')
    trace<Full>(project, 'detail', { id })
      .then((r) => {
        if (live) {
          receive(r)
          set(r.details)
        }
      })
      .catch((e) => {
        if (live) fail(e.message)
      })
    return () => {
      live = false
    }
  }, [project, id, revision])
  function change(v: Draft) {
    set(v)
    fail('')
    block(undefined)
    ask(false)
    ack(false)
  }
  function update(key: keyof Draft, value: string) {
    if (draft) change({ ...draft, [key]: value })
  }
  function view(k: string) {
    stage(k)
    fail('')
    ask(false)
    ack(false)
    edit('')
  }
  function dismiss() {
    if (busy) return
    if (dirty || note.trim()) {
      ask(true)
      return
    }
    close()
  }
  async function send(op: string) {
    if (!item || !draft) return
    wait(true)
    fail('')
    try {
      const request = {
        id,
        version: item.version,
        actor: person,
        details: draft,
        note,
        confirmed: ok,
        ...(op === 'review' && exempt ? { exempt: true, reason } : {}),
      }
      if (op === 'check') {
        const checked = await trace<{ details: Draft; problems: string[] }>(project, op, request)
        set(checked.details)
        block(checked.problems)
        view('check')
      } else {
        const r = await trace<{ state: string }>(project, op, request)
        done(item.number + ' · ' + (op === 'save' ? '实施方案已保存' : r.state))
      }
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  const submitting = phase === 'check'
  const op = submitting ? 'submit' : phase
  const action = (
    {
      submit: '提交验收',
      review: exclude ? '确认不适用' : '验收通过',
      return: '确认退回',
      reopen: '确认重开',
    } as Record<string, string>
  )[op]
  const waiting = busy || !person.trim()
  const limit =
    waiting ||
    (!submitting && !note.trim()) ||
    (['review', 'submit'].includes(op) && !ok) ||
    (op === 'review' && exempt && reason.trim().length < 4) ||
    (submitting && !!problems?.length)
  const go = (v: FieldLink | ProofLink) => {
    if (dirty) {
      fail('请先保存实施方案再打开关联记录')
      return
    }
    if ('targetId' in v) props.visit(v.version, v.row)
    else props.follow(v.kind, v.id).catch((e) => fail(e.message))
  }
  const remove = (k: 'fields' | 'evidence', i: number) => {
    if (draft) change({ ...draft, [k]: draft[k].filter((_, n) => n !== i) })
  }
  const visible = phase === 'check' ? problems : !enabled ? item?.problems : undefined
  const readonly = !!item && !enabled
  const prev = item?.history.find((h) => h.verb === '退回实施' || h.verb === '重新打开')
  return (
    <Overlay
      title={
        <>
          {item?.number || '监管要求'}　{item?.state || '正在读取'}
        </>
      }
      size="wide tr-dialog"
      onClose={dismiss}
      footer={
        <>
          {error && (
            <span role="alert" className="form-error">
              {error}
            </span>
          )}
          {discard ? (
            <>
              <span className="tr-discard">未保存的编辑会丢失</span>
              <button className="secondary" onClick={() => ask(false)}>
                继续编辑
              </button>
              <button className="primary" onClick={close}>
                放弃并关闭
              </button>
            </>
          ) : !item ? (
            <button className="secondary" onClick={() => bump((n) => n + 1)}>
              重试
            </button>
          ) : final ? (
            <>
              <button className="secondary" disabled={busy} onClick={() => view('form')}>
                <ArrowLeft size={14} />
                返回详情
              </button>
              <button className="primary" disabled={limit} onClick={() => send(op)}>
                {busy ? <Spinner /> : <Check size={15} />}
                {action}
              </button>
            </>
          ) : (
            <>
              <button className="secondary" disabled={busy} onClick={dismiss}>
                返回清单
              </button>
              {enabled && (
                <>
                  <button className="secondary" disabled={waiting} onClick={() => send('save')}>
                    <Save size={15} />
                    保存方案
                  </button>
                  <button className="primary" disabled={waiting} onClick={() => send('check')}>
                    {busy ? <Spinner /> : <ClipboardCheck size={15} />}核对验收条件
                  </button>
                </>
              )}
              {reopen && !review && (
                <button className="secondary" disabled={busy} onClick={() => view('reopen')}>
                  {item.state === '待验收' ? '撤回提交' : '重新打开'}
                </button>
              )}
              {review && (
                <>
                  <button className="secondary" onClick={() => view('return')}>
                    退回实施
                  </button>
                  <button
                    className="primary"
                    disabled={!!item.problems.length}
                    onClick={() => view('review')}
                  >
                    <ClipboardCheck size={15} />
                    复核验收
                  </button>
                </>
              )}
            </>
          )}
        </>
      }
    >
      {!draft || !item ? (
        <div className="tr-loading">{!error && <Spinner />}读取要求详情</div>
      ) : (
        <div ref={top} className="tr tr-form">
          <section className="tr-original">
            <div>
              <FileSearch size={16} />
              <strong>{item.article || '发文原文'}</strong>
              <small>
                第 {item.line} 行　·　记录 V{item.version}
              </small>
              <span className={'tr-state ' + color(item.state)}>{item.state}</span>
            </div>
            <p>{item.text}</p>
            {item.pdf && <CheckOriginal mark={item.pdf} text={item.text} />}
            {!!item.clause.constraints.length && (
              <small>约束线索　{item.clause.constraints.join('　·　')}</small>
            )}
          </section>
          {!final && (
            <div className="tr-tabs">
              <button className={phase === 'form' ? 'on' : ''} onClick={() => view('form')}>
                <ClipboardCheck size={15} />
                实施方案
              </button>
              <button className={phase === 'bindings' ? 'on' : ''} onClick={() => view('bindings')}>
                <Link2 size={15} />
                取数与证据 <small>{draft.fields.length + draft.evidence.length}</small>
              </button>
              <button className={phase === 'history' ? 'on' : ''} onClick={() => view('history')}>
                <History size={15} />
                评审记录 <small>{item.history.length}</small>
              </button>
            </div>
          )}
          {!enabled && item.state === '待验收' && !review && (
            <div className="tr-note">已提交，等待另一位有验收权限的成员独立复核。</div>
          )}
          {!!visible?.length && (
            <div className="tr-error">
              <b>待核对 {visible.length} 项</b>
              {visible.map((s, i) => (
                <span key={i}>{s}</span>
              ))}
            </div>
          )}
          {phase === 'form' && (
            <>
              {enabled && prev && item.state !== '待研判' && (
                <div className="tr-note">
                  <TriangleAlert size={15} />
                  {prev.verb}　{prev.actor}　{prev.note}
                </div>
              )}
              {enabled && (
                <div className="tr-hint">
                  <Sparkles size={15} />
                  <span>
                    解读建议　{item.clause.action}
                    {!!item.clause.targets.length
                      ? '。候选字段　' + item.clause.targets.slice(0, 8).join('、')
                      : ''}
                  </span>
                </div>
              )}
              <fieldset disabled={readonly || busy}>
                <div className="tr-plan">
                  <label className="tr-wide">
                    要求标题
                    <input
                      maxLength={140}
                      value={draft.title}
                      onChange={(e) => update('title', e.target.value)}
                    />
                  </label>
                  <label>
                    要求类型
                    <select
                      aria-label="要求类型"
                      value={draft.category}
                      onChange={(e) => update('category', e.target.value)}
                    >
                      {categories.map((c) => (
                        <option key={c}>{c}</option>
                      ))}
                    </select>
                  </label>
                  <label>
                    责任人
                    <input
                      maxLength={40}
                      placeholder="人员或责任组"
                      value={draft.owner}
                      onChange={(e) => update('owner', e.target.value)}
                    />
                  </label>
                  <label>
                    优先级
                    <select
                      aria-label="优先级"
                      value={draft.priority}
                      onChange={(e) => update('priority', e.target.value)}
                    >
                      {['高', '中', '低'].map((c) => (
                        <option key={c}>{c}</option>
                      ))}
                    </select>
                  </label>
                  <label>
                    计划日期
                    <input type="date" value={draft.due} onChange={(e) => update('due', e.target.value)} />
                  </label>
                </div>
                {enabled && item.clause.dates.some((d) => d.date) && (
                  <div className="tr-suggest">
                    <small>原文日期仅作线索，核实后可选用</small>
                    {item.clause.dates.map(
                      (d, n) =>
                        d.date && (
                          <button key={n} className="link" onClick={() => update('due', d.date!)}>
                            {d.role}　{d.date}
                          </button>
                        ),
                    )}
                  </div>
                )}
                {!exclude && (
                  <div className="tr-pair">
                    <label>
                      实施动作
                      <textarea
                        rows={3}
                        maxLength={1800}
                        value={draft.action}
                        onChange={(e) => update('action', e.target.value)}
                      />
                    </label>
                    <label>
                      验收标准
                      <textarea
                        maxLength={1800}
                        rows={3}
                        placeholder="明确判定口径、覆盖样本与预期结果"
                        value={draft.criteria}
                        onChange={(e) => update('criteria', e.target.value)}
                      />
                    </label>
                  </div>
                )}
                <label>
                  {exclude ? '不适用依据' : '完成说明'}
                  <textarea
                    maxLength={1600}
                    rows={2}
                    placeholder={
                      exclude ? '说明为何不适用本机构和本次实施范围' : '说明实际完成情况、证据范围及例外处理'
                    }
                    value={draft.conclusion}
                    onChange={(e) => update('conclusion', e.target.value)}
                  />
                </label>
                {!exclude && (
                  <label>
                    外部凭证编号或索引
                    <input
                      maxLength={400}
                      placeholder="选填，如会议纪要编号、签署单号和存放位置"
                      value={draft.proof}
                      onChange={(e) => update('proof', e.target.value)}
                    />
                  </label>
                )}
              </fieldset>
              {!exclude && (
                <button className="tr-bind" onClick={() => view('bindings')}>
                  <Link2 size={14} />
                  {enabled ? '关联映射和验证依据' : '查看映射和验证依据'}　{draft.fields.length} 个字段 ·{' '}
                  {draft.evidence.length} 条证据
                </button>
              )}
            </>
          )}
          {phase === 'bindings' && (
            <div className={enabled ? 'tr-split' : ''}>
              {enabled && <Picker id={id} project={project} draft={draft} set={change} />}
              <div>
                {draft.fields.some((f) => book > f.version) && (
                  <p className="tr-note">工作簿已更新至 V{book}，修改时请在左侧重新核实所选字段。</p>
                )}
                <Links draft={draft} visit={go} follow={go} remove={enabled ? remove : undefined} />
              </div>
            </div>
          )}
          {phase === 'history' && <Timeline project={project} id={id} items={item.history} />}
          {final && (
            <>
              <div className="tr-snapshot">
                <b>{draft.title}</b>
                <small>
                  {draft.category}　·　{draft.owner || '待分派'}　·　{draft.due || '无计划日期'}
                </small>
                <dl>
                  {[
                    ['实施动作', exclude ? '' : draft.action],
                    ['验收标准', exclude ? '' : draft.criteria],
                    [exclude ? '不适用依据' : '完成说明', draft.conclusion],
                    ['凭证编号', exclude ? '' : draft.proof],
                  ].map(
                    ([k, v]) =>
                      v && (
                        <div key={k}>
                          <dt>{k}</dt>
                          <dd>{v}</dd>
                        </div>
                      ),
                  )}
                </dl>
                {!exclude && <Links draft={draft} />}
              </div>
              {!submitting && (
                <label>
                  {phase === 'review' ? '复核意见' : phase === 'return' ? '退回原因' : '重开原因'}
                  <textarea rows={3} maxLength={1000} value={note} onChange={(e) => edit(e.target.value)} />
                </label>
              )}
              {['submit', 'review'].includes(op) && !visible?.length && (
                <label className="tr-warn">
                  <input type="checkbox" checked={ok} onChange={(e) => ack(e.target.checked)} />
                  {submitting
                    ? '已确认适用范围、处理结论和验收依据'
                    : '已独立核实原文、适用范围、验证依据和处理结论'}
                </label>
              )}
              {phase === 'review' && !rights.team && (
                <>
                  <label className="tr-warn">
                    <input type="checkbox" checked={exempt} onChange={(e) => waive(e.target.checked)} />
                    单机个人豁免：提交人本人复核，须填写理由并留审计。
                  </label>
                  {exempt && (
                    <label>
                      豁免理由
                      <input
                        value={reason}
                        maxLength={200}
                        onChange={(e) => explain(e.target.value)}
                        placeholder="不少于 4 个字"
                      />
                    </label>
                  )}
                </>
              )}
            </>
          )}
          {(enabled || final) && (
            <label className="tr-person">
              经办人
              <input
                disabled={rights.team || busy}
                value={person}
                maxLength={40}
                onChange={(e) => assign(e.target.value)}
              />
            </label>
          )}
        </div>
      )}
    </Overlay>
  )
}
