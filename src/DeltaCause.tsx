import { trialFinding } from './TrialContributions'
import { fact } from './delta-replay'
import { tasks } from './delta-mapping'
import { describe } from './delta-fields'
import { bound } from './delta-lookup'
import { useState } from 'react'
import { FileText, FileUp, Layers3, Lightbulb, ListChecks, Plus, Sparkles, Trash2 } from 'lucide-react'
import { useAccess } from './Access'
import { uploadFile, type Material } from './batch'
import {
  source,
  type Study,
  type Reference,
  type Advice,
  type Edit,
  type Act,
  type Call,
  type Workspace,
  type Props,
} from './deltas'

type Prepare = { x: Study; db: Workspace; edit: Edit; call: Call; act: Act; props: Props }
function Refs({ x, db, edit, props, act }: Prepare) {
  const [docs, add] = useState<Material[]>([])
  const { can } = useAccess()
  const { form: f, proof: p } = x
  const rows = f.references
  const needs = new Set<string>(db.causes.filter((g) => f.causes.includes(g.name)).flatMap((c) => c.requires))
  if (Object.values(f.answers).some((v) => v.base || v.ledger || v.before || v.scope)) needs.add('独立复算')
  if (Object.values(f.answers).some((v) => v.ledger && v.ledger !== '0')) needs.add('手工台账')
  if (Object.values(f.answers).some((v) => v.scope && v.scope !== '0')) needs.add('制度口径')
  if (f.risk === '审批可核对' || f.route === '核实例外') needs.add('审批凭证')
  if (f.route === '更正基准复测') {
    needs.add('历史报送')
    needs.add('独立复算')
  }
  function insert(kind: string) {
    edit({ references: [...rows, { kind, reference: '', material: '', note: '' }] })
  }
  function patch(i: number, b: Partial<Reference>) {
    edit({ references: rows.map((v, k) => (k === i ? { ...v, ...b } : v)) })
  }
  function upload(input: File, i: number) {
    act(async () => {
      const v = await uploadFile(props.project, input, () => {})
      add([v, ...docs.filter((d) => d.id !== v.id)])
      patch(i, { material: v.id, name: v.name, sha: v.sha })
    })
  }
  const all = [...docs, ...db.materials.filter((m) => !docs.some((d) => d.id === m.id))]
  const remaining = [...needs].filter((k) => !rows.some((v) => v.kind === k))
  return (
    <section className="mt-card">
      <div className="mt-card-head">
        <h2>
          <FileText size={17} />
          核查凭据 <small>{rows.length} / 20</small>
        </h2>
        <button
          className="secondary"
          disabled={rows.length >= 20}
          onClick={() => insert(remaining[0] || '核查材料')}
        >
          <Plus size={14} />
          添加凭据
        </button>
      </div>
      <small>
        登记正式存放位置、单号或页码。可关联项目内的 Excel 或文本材料，保存后保留其文件摘要和引用。
      </small>
      {!!remaining.length && (
        <div className="mt-opts">
          <small>待补充</small>
          {remaining.map((k) => (
            <button key={k} className="link" disabled={rows.length >= 20} onClick={() => insert(k)}>
              ＋ {k}
            </button>
          ))}
        </div>
      )}
      {!rows.length && !remaining.length && (
        <p className="mt-empty">选择归因后，这里会列出需要核实的依据。</p>
      )}
      {rows.map((r, i) =>
        bound(f, r) ? (
          <div key={i} className="dt-reference dl-bound">
            <b>
              {r.kind}　{r.reference}
            </b>
            <p>
              {r.name} · {r.note}
            </p>
            <small>已定位到原始行。需要调整时，在逐笔复算解除引用。</small>
          </div>
        ) : (
          <div key={i} className="rb-form dt-reference">
            <div className="dt-ref-head">
              <label>
                类别
                <select value={r.kind} onChange={(e) => patch(i, { kind: e.target.value })}>
                  {db.types.map((k) => (
                    <option key={k}>{k}</option>
                  ))}
                </select>
              </label>
              <label>
                {r.kind}定位
                <input
                  maxLength={200}
                  value={r.reference}
                  onChange={(e) => patch(i, { reference: e.target.value })}
                  placeholder="凭证号、页码、查询条件或归档位置"
                />
              </label>
              <button
                aria-label={'移除凭据 ' + (i + 1)}
                className="icon-btn"
                onClick={() => edit({ references: rows.filter((_, j) => i !== j) })}
              >
                <Trash2 size={15} />
              </button>
            </div>
            <div className="dt-doc">
              <select
                aria-label={'项目材料 ' + (i + 1)}
                value={r.material}
                onChange={(e) => {
                  const v = all.find((t) => t.id === e.target.value)
                  patch(i, { material: v?.id || '', name: v?.name, sha: v?.sha })
                }}
              >
                <option value="">外部存放 · 仅登记位置</option>
                {all.map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.name} · {t.sha.slice(0, 10)}
                  </option>
                ))}
              </select>
              {can('batch') && (
                <label className="secondary mt-file">
                  <FileUp size={14} />
                  上传表格
                  <input
                    type="file"
                    accept=".csv,.tsv,.txt,.xlsx"
                    aria-label={'上传凭据 ' + (i + 1)}
                    onChange={(e) => {
                      const v = e.target.files?.[0]
                      e.target.value = ''
                      if (v) upload(v, i)
                    }}
                  />
                </label>
              )}
            </div>
            <input
              aria-label={'凭据说明 ' + (i + 1)}
              value={r.note}
              maxLength={480}
              placeholder="说明能够核实的事实、版本与局限"
              onChange={(e) => patch(i, { note: e.target.value })}
            />
          </div>
        ),
      )}
      {p.high && <p className="mt-caution">本次核查涉及敏感线索。使用授权材料位置，避免抄录无关个人信息。</p>}
    </section>
  )
}
export function Causes(p: Prepare) {
  const { x, edit, db, act, call, props } = p
  const { form: f, proof: proof } = x
  const [advice, show] = useState<Advice>()
  function select(k: string) {
    if (!f.causes.includes(k)) {
      edit({ causes: [...f.causes, k] })
      return
    }
    let clear = {}
    if (k === '人工调整') {
      if (
        (f.riskNote || f.approval || f.adjustment || f.risk !== '未涉及') &&
        !window.confirm('取消人工调整会清除当前未保存的调整说明与审批信息。')
      )
        return
      clear = { risk: '未涉及', riskNote: '', approval: '', adjustment: '' }
    }
    edit({ ...clear, causes: f.causes.filter((v) => v !== k) })
  }
  function advise() {
    act(async () => {
      show(await call<Advice>('advise', { ...source(x), form: f, model: props.model }))
    })
  }
  const hints = advice?.tips || proof.suggestions
  const apply = (action: string, retest?: string, control?: string) => {
    const add = (v: string, n: string) => [v, n].filter(Boolean).join('\n')
    const next = {
      action: add(f.action, action),
      retest: retest ? add(f.retest, retest) : f.retest,
      control: control ? add(f.control, control) : f.control,
    }
    if (next.action.length > 1400 || next.retest.length > 800 || next.control.length > 800)
      return props.message('现有内容较长，请精简后再引用。')
    edit(next)
  }
  return (
    <div className="dt-cause">
      <div className="dt-stack">
        <section className="mt-card">
          <div className="mt-card-head">
            <h2>
              <ListChecks size={17} />
              归因与责任
            </h2>
            <small>可多选 · 无法判定时先存草稿</small>
          </div>
          <div className="dt-choices">
            {db.causes.map((k) => (
              <label className={'mt-check ' + (f.causes.includes(k.name) ? 'dt-selected' : '')} key={k.name}>
                <input type="checkbox" checked={f.causes.includes(k.name)} onChange={() => select(k.name)} />
                <span>
                  {k.name}
                  <small>{k.team}</small>
                </span>
              </label>
            ))}
          </div>
          <div className="dt-pair">
            <label>
              责任人或岗位
              <input
                maxLength={40}
                value={f.owner}
                onChange={(e) => edit({ owner: e.target.value })}
                placeholder="明确负责核实与整改的岗位"
              />
            </label>
            <label>
              计划完成日期
              <input type="date" value={f.due} onChange={(e) => edit({ due: e.target.value })} />
            </label>
          </div>
          {proof.trialTrace && f.trialRef && !f.finding && (
            <button className="link" onClick={() => edit({ finding: trialFinding(proof.trialTrace!) })}>
              <FileText size={14} /> 用取数试算生成事实摘要
            </button>
          )}
          {proof.replayTrace && f.replayRef && !f.finding && (
            <button className="link" onClick={() => edit({ finding: fact(proof.replayTrace!) })}>
              <FileText size={14} />
              用回放结果生成事实摘要
            </button>
          )}
          {proof.fieldTrace && f.fieldProof && !f.finding && (
            <button className="link" onClick={() => edit({ finding: describe(proof.fieldTrace!) })}>
              <FileText size={14} />
              用已核字段生成事实摘要
            </button>
          )}
          <label>
            核实结论与影响
            <textarea
              rows={3}
              value={f.finding}
              maxLength={1600}
              onChange={(e) => edit({ finding: e.target.value })}
              placeholder="写明什么证据支持判断、影响哪张报表和哪些数据，列出仍待核实的问题"
            />
          </label>
          {f.causes.includes('人工调整') && (
            <div className="rb-form dt-warning">
              <strong>调整核查</strong>
              <small>
                分别保留原始值、调前底稿、调整事由和审批记录。考核相关情况按线索提交专项核查，不能从数值推断动机。
              </small>
              <label>
                审批与风险状态
                <select value={f.risk} onChange={(e) => edit({ risk: e.target.value })}>
                  {db.risks.map((k) => (
                    <option key={k}>{k}</option>
                  ))}
                </select>
              </label>
              <label>
                调整事实
                <textarea
                  rows={2}
                  maxLength={800}
                  value={f.adjustment}
                  onChange={(e) => edit({ adjustment: e.target.value })}
                  placeholder="岗位、时间、事由和调整前后依据"
                />
              </label>
              <label>
                审批编号或存放位置
                <input
                  value={f.approval}
                  maxLength={240}
                  onChange={(e) => edit({ approval: e.target.value })}
                />
              </label>
              <label>
                待核实事项
                <textarea
                  rows={2}
                  value={f.riskNote}
                  maxLength={600}
                  onChange={(e) => edit({ riskNote: e.target.value })}
                  placeholder="线索来源、缺失资料和专项核查安排"
                />
              </label>
            </div>
          )}
          <label>
            处置措施
            <textarea
              rows={3}
              value={f.action}
              maxLength={1400}
              onChange={(e) => edit({ action: e.target.value })}
              placeholder="修复方案、负责人和验收材料"
            />
          </label>
          {proof.mapTrace && f.mappingRef && !f.action && (
            <button className="link" onClick={() => edit({ action: tasks(proof.mapTrace!).join('\n') })}>
              <ListChecks size={14} />
              带入回访与复验清单
            </button>
          )}
          {(f.causes.includes('手工台账缺口') || f.control) && (
            <label>
              补录与防重
              <textarea
                rows={3}
                value={f.control}
                maxLength={800}
                onChange={(e) => edit({ control: e.target.value })}
                placeholder="业务键、台账维护人、数据截止时间、系统内查重和回灌后的退出条件"
              />
            </label>
          )}
          <label>
            验证方式
            <select value={f.route} onChange={(e) => edit({ route: e.target.value })}>
              {db.routes.map((k) => (
                <option key={k}>{k}</option>
              ))}
            </select>
          </label>
          <small>
            {
              [
                '同一系列最新复测须覆盖所选项、消除异常并符合已填的独立复算。',
                '依据正式更正回执核实历史差错。原核对结果继续保留。',
                '需提交审批凭证和适用依据。不能用于跳过待修复的数据问题。',
                '在交付批次中另建一组相同日期、口径与容差的核对，使用已更正的新基准。保留原始证据。',
              ][db.routes.indexOf(f.route)]
            }
          </small>
          <label>
            复测条件
            <textarea
              rows={2}
              value={f.retest}
              maxLength={800}
              onChange={(e) => edit({ retest: e.target.value })}
              placeholder="列明如何证明问题已解决，哪些指标必须重新核实"
            />
          </label>
        </section>
        <Refs {...p} />
      </div>
      <div className="dt-stack dt-advice">
        <section className="mt-card">
          <div className="mt-card-head">
            <h2>
              <Lightbulb size={17} />
              排查建议
            </h2>
            <button className="secondary" title="模型只接收预置类别与数量" onClick={advise}>
              <Sparkles size={14} />
              研判与找先例
            </button>
          </div>
          <small>{advice?.mode || '基于差异和复算记录'} · 核实后再选择原因</small>
          {advice?.warnings.map((k) => (
            <p key={k} className="mt-caution">
              {k}
            </p>
          ))}
          {hints.map((t) => {
            const k = db.causes.find((c) => c.name === t.name)!
            return (
              <div className="dt-tip" key={k.name}>
                <strong>{t.name}</strong>
                <p>{t.reasons.join('。')}</p>
                <small>{k.guide}</small>
                <button className="link" disabled={f.action.includes(k.guide)} onClick={() => apply(k.guide)}>
                  引用处置建议
                </button>
              </div>
            )
          })}
          {!hints.length && <p className="mt-preview">暂无明确线索，回查业务键和源账，再登记核实结果。</p>}
        </section>
        {advice && (
          <section className="mt-card">
            <h2>
              <Layers3 size={17} />
              本项目已验证先例
            </h2>
            {advice.prior.map((t) => (
              <div className="dt-tip" key={t.id}>
                <strong>
                  {t.title} · R{t.revision}
                </strong>
                <small>
                  {t.reasons.join('、')}
                  {t.definitions > 0 && ' · 相同取数定义 ' + t.definitions + ' 列'}
                  {t.commonFields > 0 && ' · 同名差异字段 ' + t.commonFields + ' 列'}
                  {t.field ? ' · 同一金额字段' : ''}
                  {t.changed > 0 && (
                    <span className="dml-warn">　有 {t.changed} 列取数定义已变化，先复核再引用。</span>
                  )}
                </small>
                <p>{t.action}</p>
                <small>复测　{t.retest}</small>
                <button
                  className="link"
                  disabled={f.action.includes(t.action)}
                  onClick={() => apply(t.action, t.retest, t.control)}
                >
                  引用措施与复测条件
                </button>
              </div>
            ))}
            {!advice.prior.length && <small>本项目未匹配到已验证的相似调查，已排除专项核查记录。</small>}
          </section>
        )}
        <section className="mt-card">
          <h3>已观察到的现象</h3>
          {x.facts.cues.map((v) => (
            <div key={v.reason}>
              <strong>
                {v.reason} · {v.count}
              </strong>
              <small>{v.tip}</small>
            </div>
          ))}
        </section>
      </div>
    </div>
  )
}
