import { SingleBasis, SingleSource, type SinglePreview } from './QualitySingle'
import { QualityWire, WireBasis, SourceSample, type WirePreview } from './QualityWire'
import ScopeFile from './ScopeFile'
import type { ScopeInfo } from './ScopeRecord'
import { PopulationRead, PopulationScope, PopulationReview } from './PopulationScope'
import { useEffect, useState } from 'react'
import { Check, ChevronRight, FlaskConical, LockKeyhole, Play, ShieldCheck } from 'lucide-react'
import { MaterialSide } from './BatchWizard'
import { RuleList, RulesEditor } from './QualityRules'
import { Overlay, Spinner } from './common'
import { useAccess } from './Access'
import { batchApi, blankSource, sourceFor, type Sample, type Material } from './batch'
import {
  qa,
  type Plan,
  type Checked,
  type Detail,
  type QualityKind,
  type Example,
  downloadQa,
  type RuleLaunch,
} from './quality'

export type Start = {
  twin?: import('./quality').TwinDraft
  wire?: import('./quality').WirePick
  retry?: ScopeInfo
  parent?: Detail
  copy?: Detail
  example?: boolean
  source?: Material
  published?: RuleLaunch
}

export function QualityWizard({
  project,
  actor,
  kind,
  start,
  close,
  done,
  registered,
}: {
  project: string
  actor: string
  kind: QualityKind
  start: Start
  close: () => void
  done: (id: string) => void
  registered?: (id: string) => void
}) {
  const access = useAccess()
  const { parent, copy, published, retry, twin } = start
  const seeded = twin?.preview
  const original = retry?.selected
  const locked = parent || published || original || twin
  const mirror = twin?.mirror || original?.config.mirror
  const previous = original?.config || parent?.config
  type InputMode = 'table' | 'wire' | 'single'
  const [mode, from] = useState<InputMode>(
    seeded || start.wire || previous?.wire
      ? 'wire'
      : previous?.single || copy?.config.single
        ? 'single'
        : 'table',
  )
  const [single, pin] = useState<SinglePreview>()
  const fromBatch = mode === 'wire'
  const [pickedWire, wire] = useState<WirePreview | undefined>(seeded)
  const reference = twin?.book || parent?.config.book || published?.book || original?.config.book
  const [docs, list] = useState<Material[]>(start.source ? [start.source] : [])
  const [selection, pick] = useState(
    () => seeded?.sample.source ?? (start.source ? sourceFor(start.source) : blankSource()),
  )
  const [sample, preview] = useState<Sample | undefined>(seeded?.sample)
  const [plan, setPlan] = useState<Plan>(
    () =>
      twin?.plan ||
      original?.config.plan ||
      published?.plan ||
      parent?.config.plan ||
      (copy
        ? { ...copy.config.plan, name: copy.name.slice(0, 83) + ' · 副本' }
        : { name: '', kind, scope: '', rules: [], keys: [] }),
  )
  const [person, name] = useState(actor)
  const [step, goto] = useState(0)
  const [busy, wait] = useState(false)
  const [uploading, transfer] = useState(false)
  const [error, fail] = useState('')
  const [checked, review] = useState<Checked>()
  const [consent, agree] = useState(false)
  const [exclude, accept] = useState(false)
  const excluded = !!checked?.population?.outside
  const denied = !!checked?.population?.blocks.length
  const lock = busy || uploading
  const stages = ['待测材料', locked ? '锁定口径' : '检查规则', '执行确认']
  const scope = kind === 'compliance' ? '合规校验' : '单表测试'
  const update = (d: Partial<Plan>) => {
    setPlan((p) => ({ ...p, ...d }))
    review(undefined)
    fail('')
  }
  const add = (m: Material) => list((v) => [m, ...v.filter((x) => x.id !== m.id)])
  useEffect(() => {
    let alive = true
    if (seeded) return
    batchApi<{ items: Material[] }>(project, 'materials')
      .then((r) => {
        if (alive) list((prev) => [...prev, ...r.items.filter((m) => !prev.some((x) => x.id === m.id))])
      })
      .catch((e) => {
        if (alive) fail(e.message)
      })
    return () => {
      alive = false
    }
  }, [project])
  const clearInput = () => {
    wire(undefined)
    pin(undefined)
    pick(blankSource())
    preview(undefined)
    review(undefined)
    fail('')
    if (!locked && !copy && !plan.rules.length) update({ keys: [] })
  }
  const setMethod = (next: InputMode) => {
    if (next === mode) return
    clearInput()
    from(next)
  }
  const loadWire = (v: WirePreview) => {
    add(v.doc)
    wire(v)
    pick(v.sample.source)
    preview(v.sample)
    if (!locked && !copy && !plan.keys.length && !plan.rules.length && v.wire.keys.length <= 8)
      update({ keys: v.wire.keys })
  }
  const exercise = published?.book.example || parent?.config.book?.example
  async function demo(stage: number) {
    wait(true)
    fail('')
    try {
      const r = await qa<Example>(project, 'demo', { stage, example: exercise })
      add(r.doc)
      pick(r.preview.source)
      preview(r.preview)
      if (!locked && !copy) update({ ...r.plan, kind })
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  useEffect(() => {
    if (start.example || published?.book.demo) void demo(1)
  }, [])
  const sourcePlan = () => {
    const parentId = original?.parent || parent?.id
    return {
      source: sample?.source,
      plan,
      parent: parentId,
      mirror: !parentId && mirror ? { id: mirror.id, token: mirror.token } : undefined,
      book:
        !parentId && !mirror && reference
          ? { id: reference.id, day: reference.day, digest: reference.digest }
          : undefined,
      scopeRetry: retry ? { ticket: retry.ticket.id, token: retry.token } : undefined,
    }
  }
  async function advance() {
    if (lock || !sample) return
    fail('')
    if (step === 0) {
      if (!plan.name.trim()) {
        const title = docs.find((m) => m.id === selection.id)?.name.replace(/\.[^.]+$/, '') || ''
        update({ name: (title + ' · ' + scope).slice(0, 90) })
      }
      goto(1)
      return
    }
    wait(true)
    try {
      const args = sourcePlan()
      if (step === 1) {
        const d = await qa<Checked>(project, 'check', args)
        review(d)
        agree(false)
        accept(false)
        goto(2)
      } else if (checked && !denied && (!excluded || exclude)) {
        const r = await qa<{ id: string }>(project, 'submit', {
          ...args,
          actor: person,
          confirmed: consent,
          digest: checked.digest,
          populationProof: checked.populationProof,
        })
        done(r.id)
      }
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  const back = () => {
    if (step > 0) {
      goto(step - 1)
      fail('')
      agree(false)
    } else close()
  }
  return (
    <Overlay
      title={
        <>
          <FlaskConical size={19} />
          {twin
            ? '按同一口径送测对侧报文'
            : retry
              ? '按原范围重送'
              : parent
                ? '发起复测'
                : copy
                  ? '复用测试计划'
                  : '新建' + scope}
        </>
      }
      onClose={() => {
        if (!lock) close()
      }}
      size="qa-wizard"
      footer={
        <>
          <button className="secondary" disabled={lock} onClick={back}>
            {step ? '上一步' : '取消'}
          </button>
          <button
            className="primary"
            disabled={
              lock ||
              !sample ||
              (step === 1 && !plan.rules.length) ||
              (step === 2 && (denied || (excluded && !exclude) || !consent || !person.trim()))
            }
            onClick={advance}
          >
            {lock ? <Spinner /> : step === 2 ? <Play size={15} /> : null}
            {step === 0
              ? stages[1]
              : step === 1
                ? '预检计划'
                : retry
                  ? '确认重送并测试'
                  : parent
                    ? '开始复测'
                    : '开始测试'}
            {step !== 2 && <ChevronRight size={15} />}
          </button>
        </>
      }
    >
      <div className="qa qa-stack">
        <div className="qa-steps">
          {stages.map((v, n) => (
            <div key={v} className={step >= n ? 'qa-on' : ''}>
              <i>{n < step ? <Check size={14} /> : n + 1}</i>
              {v}
            </div>
          ))}
        </div>
        {error && (
          <div role="alert" className="form-error">
            {error}
          </div>
        )}
        {mirror && (
          <div className="qa-note">
            <b>
              计划来源　{mirror.side === 'left' ? '本次' : '基准'} · {mirror.file} · R{mirror.revision}
            </b>
            <p>
              按报文列对应转换全部 {plan.rules.length}{' '}
              条规则，业务键、送测范围和条件同步核实。两侧测试各自建档。
            </p>
            <details className="qt-rules" open={step === 0}>
              <summary>核实字段对应 · {mirror.fields.length} 列</summary>
              <div className="qa-scroll">
                <table>
                  <thead>
                    <tr>
                      <th>来源列</th>
                      <th>送测列</th>
                      <th>使用位置或规则</th>
                    </tr>
                  </thead>
                  <tbody>
                    {mirror.fields.map((f) => (
                      <tr key={f.source}>
                        <td>{f.source}</td>
                        <td>{f.target}</td>
                        <td>{f.roles.join('、')}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <small title={mirror.sha}>
                来源底稿 {mirror.sha.slice(0, 16)} · 计划摘要 {mirror.token.slice(0, 16)}
              </small>
            </details>
          </div>
        )}
        {reference && (
          <div className="qa-note">
            <LockKeyhole size={14} /> {reference.reference}　·　规则 R{reference.revision}　·　报告日{' '}
            {reference.day}
            {reference.manual.length ? '　·　另需人工核验 ' + reference.manual.join('、') : ''}
            {parent ? '　·　沿用初测时的发文和规则' : ''}
          </div>
        )}
        {step === 0 && (
          <>
            <div className="qa-fields">
              <label>
                计划名称
                <input
                  value={plan.name}
                  placeholder="默认使用文件名，可按报送日或业务主题命名"
                  maxLength={90}
                  disabled={!!locked}
                  onChange={(e) => update({ name: e.target.value })}
                />
              </label>
              <label>
                经办人
                <input
                  value={person}
                  maxLength={40}
                  disabled={access.team}
                  onChange={(e) => name(e.target.value)}
                />
              </label>
            </div>
            {original && (
              <div className="qa-note">
                <LockKeyhole size={14} />
                退回材料　{original.config.name}
                {original.config.source.sheet && ' / ' + original.config.source.sheet} ·
                {previous?.wire
                  ? '请重新选择已核对的更正报文。'
                  : '请提交修正后的新文件或另一工作表，保留原列定义。'}
              </div>
            )}
            {parent && (
              <div className="qa-note">
                上轮材料　{parent.file}
                {parent.config.source.sheet && ' / ' + parent.config.source.sheet}　·　{parent.rules}{' '}
                条规则　·　{parent.issues} 项异常。
                {previous?.single
                  ? '本轮锁定单份报文解析约定。'
                  : previous?.wire
                    ? '本轮锁定报文结构与单位。'
                    : '仅允许调整列顺序，请保留完整业务范围。'}
              </div>
            )}
            {!previous && !seeded && (
              <div className="mt-tabs qw-mode">
                <button
                  disabled={lock}
                  className={mode === 'table' ? 'on' : ''}
                  onClick={() => setMethod('table')}
                >
                  表格材料
                </button>
                <button
                  disabled={lock}
                  className={mode === 'single' ? 'on' : ''}
                  onClick={() => setMethod('single')}
                >
                  单份报文
                </button>
                <button disabled={lock} className={fromBatch ? 'on' : ''} onClick={() => setMethod('wire')}>
                  已核对报文
                </button>
              </div>
            )}
            {seeded ? (
              <>
                <WireBasis wire={seeded.wire} />
                <SourceSample
                  sample={seeded.sample}
                  name={seeded.doc.name}
                  xml={seeded.wire.method === 'xml'}
                />
              </>
            ) : mode === 'single' ? (
              <SingleSource
                project={project}
                previous={previous}
                copy={copy?.config}
                day={reference?.day}
                docs={docs}
                value={single}
                reset={clearInput}
                loading={transfer}
                remember={add}
                receive={(v) => {
                  pin(v)
                  add(v.doc)
                  pick(v.sample.source)
                  preview(v.sample)
                }}
              />
            ) : fromBatch ? (
              <QualityWire
                project={project}
                previous={previous?.wire}
                priorSha={previous?.sha}
                initial={start.wire}
                value={pickedWire}
                reset={clearInput}
                receive={loadWire}
              />
            ) : (
              <div className="qa-input">
                <MaterialSide
                  caption="待测明细"
                  project={project}
                  side="left"
                  docs={docs.filter((d) => d.format !== 'xml')}
                  selected={selection}
                  pick={(v) => {
                    pick(v)
                    preview(undefined)
                    review(undefined)
                  }}
                  sample={sample}
                  ready={preview}
                  uploaded={add}
                  loading={transfer}
                />
              </div>
            )}
            {exercise === 'blank' && mode === 'table' && (
              <p className="qa-note">
                <FlaskConical size={15} />
                {parent
                  ? '第 2 轮只改变 0001 的状态和 0002 的授权标志。核实历史异常能否销项，再用第 3 轮恢复原条件复测。'
                  : '检查机构识别码在不同客户类别下的必填和禁填要求。留意空格、0、NULL 字样与授权标志前的空格。'}
              </p>
            )}
            <div className="qa-bar">
              <small>
                {mode === 'single'
                  ? '单份报文检查不产生历史比对或历史差异结论。'
                  : fromBatch
                    ? '重新读取原件并全量执行。请先确认当前用户有权限处理该侧数据。'
                    : '可从项目材料中选择联调输出。检查在项目沙箱内运行。'}
              </small>
              {!locked && !copy && (
                <button
                  className="link"
                  disabled={lock}
                  onClick={() => downloadQa(project, 'rosterSample').catch((e) => fail(e.message))}
                >
                  下载应报组合演练表
                </button>
              )}
              {mode !== 'table' ? null : parent?.demo && !parent.config.source.sheet ? (
                <div className="qa-line">
                  {[1, 2, 3].map((stage, i) => (
                    <button key={stage} className="link" disabled={lock} onClick={() => demo(stage)}>
                      {
                        (exercise === 'blank'
                          ? ['最初样本', '改变触发条件', '原条件下修复']
                          : ['最初样本', '部分修复样本', '完整修复样本'])[i]
                      }
                    </button>
                  ))}
                </div>
              ) : (
                !parent &&
                !retry &&
                !published &&
                !copy &&
                !selection.id && (
                  <button className="link" disabled={lock} onClick={() => demo(1)}>
                    <FlaskConical size={15} />
                    装入合成贷款明细与规则
                  </button>
                )
              )}
            </div>
          </>
        )}
        {step === 1 &&
          sample &&
          (locked ? (
            <>
              <div className="qa-note">
                <LockKeyhole size={15} />{' '}
                {retry
                  ? '按本单原计划重送，只能替换材料。本次范围满足后仍须核对数据质量。'
                  : twin
                    ? '对侧送测锁定原计划全部规则和条件。调整口径请单独新建测试。'
                    : published
                      ? '从已发布的质量规则运行，不能调整条件、业务键或级别。'
                      : '本次沿用初测计划。变更口径需另建独立计划。'}
              </div>
              <strong>
                {plan.name}　·　{plan.keys.join(' + ') || '无业务键'}
              </strong>
              <PopulationRead value={plan.population} day={reference?.day} />
              <RuleList rules={plan.rules} />
            </>
          ) : (
            <>
              <PopulationScope
                project={project}
                value={plan.population}
                fields={sample.headers.map((field) => ({ field }))}
                update={(population) => update({ population })}
              />
              <p className="qa-note">
                尚未绑定制度规则包。当前计划使用通用字段规则。演练通过不能写入正式验收结论。
              </p>
              <RulesEditor project={project} sample={sample} plan={plan} update={update} />
            </>
          ))}
        {step === 2 && checked && (
          <>
            <div className={denied ? 'qa-verify qp-stop' : 'qa-verify'}>
              <ShieldCheck size={25} />
              <div>
                <b>
                  {denied
                    ? '预检暂停 · 请核实材料范围'
                    : '表头和 ' + checked.config.plan.rules.length + ' 条规则预检通过'}
                </b>
                <p>
                  {checked.config.name}
                  {checked.config.source.sheet && ' / ' + checked.config.source.sheet}　·　
                  {checked.config.headers.length} 列　·　
                  {checked.config.demo ? '合成演练' : '项目材料'}
                </p>
              </div>
            </div>
            <SingleBasis cfg={checked.config} report={checked.singleReport} />
            {checked.config.sweep && (
              <p className="qa-note">
                {checked.config.sweep.reason
                  ? '本次不做组成核对。' + checked.config.sweep.reason
                  : '本次复测将按两轮测试键核对组合字段的底层明细，包含两轮均无规则异常的记录。只有联调主键与测试键的列集相同，且检查直接引用该组合字段时才会逐笔对照。'}
              </p>
            )}
            {checked.config.wire && <WireBasis wire={checked.config.wire} />}
            <PopulationReview report={checked.population} value={checked.config.plan.population} />
            {denied && checked.returnToken && registered && access.can('issue') && (
              <ScopeFile
                key={checked.returnToken}
                project={project}
                actor={person}
                payload={sourcePlan()}
                token={checked.returnToken}
                again={!!retry}
                busy={busy}
                wait={wait}
                registered={registered}
              />
            )}
            <div className="qa-info">
              <div>
                测试计划 <b>{checked.config.plan.name}</b>
              </div>
              <div>
                业务键 <b>{plan.keys.join(' + ') || '无，复测需人工核对'}</b>
              </div>
              <div>
                经办人 <b>{person}</b>
              </div>
              <div>
                材料摘要 <code title={checked.config.sha}>{checked.config.sha.slice(0, 20)}</code>
              </div>
            </div>
            <RuleList rules={checked.config.plan.rules} />
            {!denied && excluded && (
              <label className="qa-consent qp-confirm">
                <input type="checkbox" checked={exclude} onChange={(e) => accept(e.target.checked)} />
                已核实范围外的 {checked.population?.outside.toLocaleString('zh-CN')}{' '}
                行，只对范围内记录运行规则。
              </label>
            )}
            {!denied && (
              <label className="qa-consent">
                <input type="checkbox" checked={consent} onChange={(e) => agree(e.target.checked)} />
                已核对{mirror ? '对侧列对应、' : ''}
                材料授权、业务范围与规则口径，同意将检出项归入本项目问题台账。
              </label>
            )}
          </>
        )}
      </div>
    </Overlay>
  )
}
