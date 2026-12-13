import { useState } from 'react'
import { ArrowRight, ListChecks, MessageSquarePlus } from 'lucide-react'
import { Overlay, Spinner } from './common'
import type { Call } from './meeting'
import type { Topic } from './BriefReplies'
import { dueDay, type Plan, type Recorded } from './brief-dispatch'
import './brief-targeted.css'

function promptFor(topic: Topic) {
  if (topic.flags.includes('提到调整'))
    return '请核实原始取数、调整前后结果、适用条件和审批依据。未发生调整时也请说明核实范围。'
  if (topic.flags.includes('提到台账'))
    return '请确认系统记录是否完整。若使用台账，请注明业务键、补录范围、复核人与重复计算的防范方式。'
  if (topic.actions.some((v) => /分转元|元转分|万元/.test(v)) || /金额|余额|本金/.test(topic.name))
    return '请说明源端与报送单位、换算顺序、舍入和空值处理，并给出一组合成输入和独立应报值。'
  if (/日期|时间/.test(topic.name))
    return '请说明取数时点、起止日期边界和空值处理，并给出一个跨期样例及独立应报值。'
  if (/码|代码|类型|标志|分类/.test(topic.name))
    return '请说明源值、目标值、代码表版次、未知代码和空值处理，并给出一组正反例。'
  return '请按本场景独立说明数据来源、记录粒度、加工与例外的生效范围，并给出合成输入和应报结果。'
}

type Props = {
  call: Call
  day: string
  topic: Topic
  ids: string[]
  stamp: string
  token: string
  close: () => void
  issued: (batch: Recorded) => void
}
export default function BriefTargeted({ call, day, topic, ids, stamp, token, close, issued }: Props) {
  const [prompt, ask] = useState(() => promptFor(topic))
  const [title, name] = useState(() => ('单项补访 · ' + topic.name).slice(0, 78))
  const [due, date] = useState(() => dueDay(day))
  const [owner, assign] = useState('')
  const [plan, preview] = useState<Plan>()
  const [ack, confirm] = useState(false)
  const [busy, lock] = useState(false)
  const [error, warn] = useState('')
  const leave = () => {
    if (!busy) close()
  }
  const request = async () => {
    if (busy) return
    const data = { title, owner, due, mode: 'topic', ids, review: { stamp, token, topic: topic.id, prompt } }
    lock(true)
    warn('')
    try {
      if (!plan) preview(await call<Plan>('briefDispatchPlan', data))
      else if (ack)
        issued(await call<Recorded>('briefDispatchSave', { ...data, token: plan.token, confirmed: true }))
    } catch (e) {
      warn((e as Error).message)
    } finally {
      lock(false)
    }
  }
  return (
    <Overlay
      size="bt-dialog"
      onClose={leave}
      title={
        <>
          <MessageSquarePlus size={19} />
          单项补访{busy && <Spinner />}
        </>
      }
      footer={
        <>
          {error && (
            <div className="bq-error" role="alert">
              {error}
            </div>
          )}
          {plan && (
            <label className="mt-check">
              <input type="checkbox" checked={ack} onChange={(e) => confirm(e.target.checked)} />
              已核对本批问题、岗位和范围
            </label>
          )}
          <span className="bs-spacer" />
          <button
            className="secondary"
            disabled={busy}
            onClick={() => {
              if (!plan) close()
              else {
                confirm(false)
                preview(undefined)
                warn('')
              }
            }}
          >
            {plan ? '修改追问' : '返回核查'}
          </button>
          <button
            className="primary"
            disabled={
              busy ||
              (plan ? !ack : !owner.trim() || !title.trim() || !due || due < day || prompt.trim().length < 6)
            }
            onClick={request}
          >
            {plan ? '冻结补访批次' : '预检补访范围'}
            <ArrowRight size={15} />
          </button>
        </>
      }
    >
      <header className="bt-topic">
        <div>
          <strong>{topic.name}</strong> <code>{topic.field}</code>
        </div>
        <b>
          {ids.length} 份提纲 · {ids.length} 题
        </b>
      </header>
      {plan ? (
        <div className="bt-review">
          <b>{plan.title}</b>
          <small>
            {plan.owner} 负责 · {plan.due} 截止 · {plan.demo ? '演练' : '项目'} · 工作簿 V
            {plan.review?.version}
          </small>
          <p>{plan.review?.prompt}</p>
          <div className="bt-roster">
            {plan.members.map((m) => (
              <div key={m.id}>
                <code>
                  {m.code}-{Object.values(m.entries)[0][0]}
                </code>
                <div>
                  <b>{m.title}</b>
                  <small>
                    {m.table} · 提纲 R{m.revision}
                  </small>
                </div>
                <span>{Object.keys(m.entries)[0]}</span>
              </div>
            ))}
          </div>
          <small>
            其中 {plan.review?.prior}{' '}
            题已有记录。旧答复保留在项目内，本批进度从零开始。更正需在答复回收时填写依据。
          </small>
        </div>
      ) : (
        <div className="bt-form">
          <label>
            补访批次名称
            <input maxLength={80} value={title} onChange={(e) => name(e.target.value)} />
          </label>
          <div>
            <label>
              回收负责人
              <input
                maxLength={40}
                value={owner}
                onChange={(e) => assign(e.target.value)}
                placeholder="姓名或岗位"
              />
            </label>
            <label>
              回收截止日
              <input type="date" min={day} value={due} onChange={(e) => date(e.target.value)} />
            </label>
          </div>
          <label>
            追加在每道原题后的追问
            <textarea
              rows={3}
              maxLength={320}
              value={prompt}
              onChange={(e) => ask(e.target.value.replace(/[\r\n]+/g, ' '))}
            />
          </label>
          <small>
            已按议题生成提问建议，可直接修改。所有选中岗位都会读到这段文字，请勿引用其他场次的答复、客户明细或凭据。
          </small>
        </div>
      )}
      <div className="bt-note">
        <ListChecks size={17} />
        <span>按原题所属岗位生成独立 Excel。冻结后可下载分发，系统不会向任何人发送文件。</span>
      </div>
    </Overlay>
  )
}
