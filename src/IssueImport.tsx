import { useEffect, useState } from 'react'
import { ArrowRight, Check, ChevronRight, Download, FileSpreadsheet, History as Clock } from 'lucide-react'
import { MaterialSide } from './BatchWizard'
import { batchApi, blankSource, type Material, type Sample } from './batch'
import { useAccess } from './Access'
import { Overlay, Spinner } from './common'
import { formatTime } from './domain'
import { IssueReview } from './IssueReview'
import {
  ix,
  issueDownload,
  type History,
  type Match,
  type Counts,
  type Plan,
  type Shared,
  type Code,
  type Columns,
} from './issues'

export default function IssueImport({ project, actor, close, done }: Shared) {
  const access = useAccess()
  const [step, go] = useState(0)
  const [tracker, label] = useState('')
  const [person, name] = useState(actor)
  const [source, pick] = useState(blankSource)
  const [docs, list] = useState<Material[]>([])
  const [sample, preview] = useState<Sample>()
  const [log, index] = useState<History>()
  const [match, fields] = useState<Match>()
  const [bind, map] = useState<Columns>({})
  const [rules, convert] = useState<Code[]>([])
  const [plan, review] = useState<Plan>()
  const [accept, consent] = useState<number[]>([])
  const [confirmed, agree] = useState(false)
  const [retestRound, round] = useState('')
  const [exception, excuse] = useState('')
  const [error, fail] = useState('')
  const [busy, wait] = useState(false)
  const [loading, upload] = useState(false)
  const [dirty, changed] = useState(false)
  const lock = busy || loading
  const count = (plan?.stats['新增'] || 0) + (plan?.stats['更新'] || 0) + accept.length
  const pendingClose = plan?.rows.filter((r) => r.status === '待复核' && r.action !== '错误').length || 0
  const retryOnly = plan?.rows.filter((r) => r.status === '待复核' && r.action === '不变').length || 0
  const closing =
    plan?.rows.filter((r) => r.action !== '错误' && (r.status === '已关闭' || r.status === '待复核')).length || 0
  const retryClose = retryOnly > 0 && !!(retestRound.trim() || exception.trim())
  const writeCount = count + (retryClose ? retryOnly : 0)
  const freshClose =
    plan?.rows.filter(
      (r) =>
        r.status === '已关闭' &&
        r.action !== '错误' &&
        (r.action === '新增' || r.changes.some((c) => c.field === '处理状态' && c.after === '已关闭')),
    ).length || 0
  const previous = log?.imports.find(
    (x) => x.label.normalize('NFKC').toLowerCase() === tracker.trim().normalize('NFKC').toLowerCase(),
  )
  const bound = Object.values(bind).filter(Boolean)
  const duplicate = new Set(bound).size < bound.length
  const canAdvance =
    !lock &&
    !!sample &&
    !!tracker.trim() &&
    !!person.trim() &&
    (step === 0 ||
      (step === 1 && match && !duplicate && match.fields.every((f) => !f.required || bind[f.key])) ||
      (step === 2 && plan && !dirty && !plan.stats['错误'] && (count > 0 || retryClose) && confirmed))
  useEffect(() => {
    let live = true
    Promise.all([ix<History>(project, 'index'), batchApi<{ items: Material[] }>(project, 'materials')])
      .then(([history, result]) => {
        if (!live) return
        index(history)
        list((prev) => [...prev, ...result.items.filter((m) => !prev.some((x) => x.id === m.id))])
      })
      .catch((e) => {
        if (live) fail(e.message)
      })
    return () => {
      live = false
    }
  }, [project])

  async function progress(action: () => Promise<void>) {
    if (lock) return
    wait(true)
    fail('')
    try {
      await action()
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  function reset() {
    agree(false)
    round('')
    excuse('')
    changed(false)
    consent([])
    review(undefined)
    fail('')
  }
  async function check(codes: Code[]) {
    const result = await ix<Plan>(project, 'preview', { tracker, source, bind, rules: codes })
    reset()
    convert(codes)
    review(result)
    go(2)
  }
  function next() {
    if (!canAdvance || !sample) return
    void progress(async () => {
      if (step === 0) {
        const schema = await ix<Match>(project, 'match', { source })
        fields(schema)
        map(Object.fromEntries(schema.fields.map((f) => [f.key, f.header])))
        convert([])
        go(1)
      } else if (step === 1) {
        await check(rules)
      } else if (plan) {
        const r = await ix<Counts>(project, 'submit', {
          tracker,
          source,
          bind,
          actor: person,
          digest: plan.digest,
          accept,
          confirmed,
          retestRound,
          exception,
          rules,
        })
        done(
          '已导入台账 · 新增 ' +
            r.added +
            '，更新 ' +
            r.updated +
            '，跳过 ' +
            r.skipped +
            '，不变 ' +
            r.unchanged,
        )
      }
    })
  }
  return (
    <Overlay
      title={
        <>
          <FileSpreadsheet size={20} />
          导入历史问题
        </>
      }
      size="ix-dialog"
      onClose={() => {
        if (!lock) close()
      }}
      footer={
        <>
          {error && (
            <span role="alert" className="form-error">
              {error}
            </span>
          )}
          <button
            className="secondary"
            disabled={lock}
            onClick={() => {
              reset()
              step ? go(step - 1) : close()
            }}
          >
            {step ? '上一步' : '取消'}
          </button>
          <button className="primary" disabled={!canAdvance} onClick={next}>
            {lock ? <Spinner /> : null}
            {step === 0 ? '确认列对应' : step === 1 ? '预检问题' : '写入 ' + writeCount + ' 条问题'}
            {step < 2 && <ChevronRight size={15} />}
          </button>
        </>
      }
    >
      <div className="ix">
        <div className="ix-steps">
          {['选择文件', '列对应', '变更复核'].map((s, i) => (
            <span key={s} data-active={step >= i}>
              <i>{i < step ? <Check size={13} /> : i + 1}</i>
              {s}
            </span>
          ))}
        </div>
        {step === 0 && (
          <>
            <div className="ix-line">
              <span>使用项目现有 Excel 或 CSV，每次最多 5,000 条。按来源台账和外部编号去重。</span>
              <button
                className="link"
                disabled={lock}
                onClick={() => void progress(() => issueDownload(project, 'template'))}
              >
                <Download size={14} />
                下载 Excel 模板
              </button>
            </div>
            <div className="ix-grid">
              <label>
                来源台账
                <input
                  placeholder="如 SIT 联调缺陷，更新时沿用此名称"
                  maxLength={64}
                  value={tracker}
                  list="ix-sources"
                  onChange={(e) => label(e.target.value)}
                  disabled={lock}
                />
              </label>
              <datalist id="ix-sources">
                {log?.trackers.map((t) => (
                  <option key={t}>{t}</option>
                ))}
              </datalist>
              <label>
                经办人
                <input
                  value={person}
                  maxLength={40}
                  onChange={(e) => name(e.target.value)}
                  disabled={lock || access.team}
                />
              </label>
            </div>
            {previous && (
              <small>
                上次导入于 {formatTime(previous.created)} · {previous.name} · {previous.actor}
                。下一步可沿用上次的列对应。
              </small>
            )}
            <div className="bw">
              <MaterialSide
                side="left"
                caption="问题清单"
                project={project}
                docs={docs}
                selected={source}
                sample={sample}
                pick={(v) => {
                  pick(v)
                  preview(undefined)
                  reset()
                }}
                ready={preview}
                uploaded={(m) => list((prev) => [m, ...prev.filter((x) => x.id !== m.id)])}
                loading={upload}
              />
            </div>
            {!!log?.imports.length && (
              <details className="ix-block">
                <summary>
                  <Clock size={14} /> 最近导入 · {log.imports.length} 次
                </summary>
                {log.imports.map((x) => (
                  <div className="ix-line ix-tick" key={x.id}>
                    <div>
                      <b>
                        {x.label}　{formatTime(x.created)} · {x.actor}
                      </b>
                      <p>
                        {x.name}　新增 {x.stats.added} · 更新 {x.stats.updated} · 跳过 {x.stats.skipped} ·
                        不变 {x.stats.unchanged}
                      </p>
                    </div>
                    <button className="link" onClick={() => label(x.label)}>
                      沿用来源
                    </button>
                  </div>
                ))}
              </details>
            )}
          </>
        )}
        {step === 1 && match && sample && (
          <>
            <div className="ix-line">
              <span>
                <b>{tracker}</b> · 已对应 {bound.length} / {match.fields.length} 列，*
                为必填。示例取自文件第一条记录。
              </span>
              {previous && (
                <button
                  className="link"
                  onClick={() => {
                    map(
                      Object.fromEntries(
                        Object.entries(previous.spec.bind).filter(([, v]) => sample.headers.includes(v)),
                      ),
                    )
                    convert(previous.spec.codes.filter((c) => c.custom))
                  }}
                >
                  沿用上次列对应及转换规则
                </button>
              )}
            </div>
            <div className="ix-bind">
              {match.fields.map((f) => {
                const col = bind[f.key] || ''
                const index = sample.headers.indexOf(col)
                const example = sample.rows[0]?.values[index]
                const bad = !!col && bound.filter((v) => v === col).length > 1
                return (
                  <label key={f.key} data-alert={bad || (f.required && !col)}>
                    <span>
                      {f.label}
                      {f.required && <em>*</em>}
                    </span>
                    <ArrowRight size={13} />
                    <select
                      disabled={busy}
                      aria-label={'对应' + f.label}
                      value={col}
                      onChange={(e) => {
                        map({ ...bind, [f.key]: e.target.value })
                        convert([])
                      }}
                    >
                      <option value="">{f.required ? '请选择' : '不导入此列'}</option>
                      {sample.headers.map((h) => (
                        <option key={h}>{h}</option>
                      ))}
                    </select>
                    <small title={example}>
                      {bad
                        ? '列重复使用'
                        : col
                          ? example || '首行为空'
                          : f.matches.length > 1
                            ? '多个候选列'
                            : '—'}
                    </small>
                  </label>
                )
              })}
            </div>
            <div className="ix-info">
              不导入的列及空单元格不会覆盖现有值。新问题默认中优先级、待处理、待分派。缺少的历史问题保持原状。
              {rules.length ? '已沿用 ' + rules.length + ' 条值转换。' : ''}
            </div>
          </>
        )}
        {step === 2 && plan && match && (
          <>
            <IssueReview
              key={plan.digest}
              plan={plan}
              match={match}
              accept={accept}
              toggle={(line) => {
                consent((prev) => (prev.includes(line) ? prev.filter((n) => n !== line) : [...prev, line]))
                agree(false)
              }}
              recalculate={(codes) => void progress(() => check(codes))}
              busy={busy}
              onDirty={(v) => {
                changed(v)
                agree(false)
              }}
            />
            {!plan.stats['错误'] && (
              <div className="ix-info">
                {!!closing && (
                  <div className="ix-close">
                    <p>
                      {freshClose || pendingClose
                        ? `外部文件含 ${closing} 条关闭记录。须绑定复测轮次或填写例外关闭理由，否则保持待复核，交接清单仍按未闭环统计。`
                        : `外部文件含 ${closing} 条已关闭记录。再次导入只更新其他字段，原关闭依据保持不变。`}
                    </p>
                    <label>
                      复测轮次
                      <input
                        value={retestRound}
                        maxLength={60}
                        onChange={(e) => round(e.target.value)}
                        disabled={lock || dirty}
                        placeholder="如 SIT-2 复测"
                      />
                    </label>
                    <label>
                      例外关闭理由
                      <textarea
                        value={exception}
                        maxLength={1000}
                        onChange={(e) => excuse(e.target.value)}
                        disabled={lock || dirty}
                        placeholder="没有合格复测时，由有复核权限的成员填写"
                      />
                    </label>
                  </div>
                )}
                {count || retryClose ? (
                  <label className="ix-check">
                    <input
                      type="checkbox"
                      checked={confirmed}
                      onChange={(e) => agree(e.target.checked)}
                      disabled={lock || dirty}
                    />
                    确认写入「{tracker}」共 {writeCount} 条，跳过 {(plan.stats['待核对'] || 0) - accept.length}{' '}
                    条待核对记录。仅在本项目保存。
                  </label>
                ) : pendingClose ? (
                  '待复核记录可补交复测轮次或例外关闭理由后再次写入。'
                ) : plan.stats['待核对'] ? (
                  '请展开待核对行并逐条确认需要采纳的变更。'
                ) : (
                  '全部记录均未变化，无需重复导入。'
                )}
              </div>
            )}
          </>
        )}
      </div>
    </Overlay>
  )
}
