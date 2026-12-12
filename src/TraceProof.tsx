import { useState, useEffect } from 'react'
import {
  ArrowUpRight,
  CalendarClock,
  Check,
  ChevronDown,
  GitBranch,
  ListChecks,
  Plus,
  Search,
  X,
} from 'lucide-react'
import { Spinner } from './common'
import { formatTime } from './domain'
import {
  identify,
  trace,
  type Draft,
  type FieldLink,
  type ProofLink,
  type Revision,
  type Event,
} from './trace'

type PickResult = { items: FieldLink[]; total: number; version: number; incompatible: boolean }
type EvidenceResult = { items: ProofLink[]; more: boolean }

type LinkProps = {
  draft: Draft
  visit?: (field: FieldLink) => void
  follow?: (proof: ProofLink) => void
  remove?: (type: 'fields' | 'evidence', i: number) => void
}
export function Links({ draft, visit, follow, remove }: LinkProps) {
  return (
    <div className="tr-links">
      <h4>
        <GitBranch size={15} />
        映射字段　{draft.fields.length}
      </h4>
      {!draft.fields.length && <small>未关联取数行</small>}
      {draft.fields.map((v, i) => (
        <div key={identify(v)} className="tr-ref">
          <div>
            <b>
              {v.label || v.target}　{v.target}
            </b>
            <small>
              工作簿 V{v.version} / {v.scene} / 字段映射第 {v.row} 行　·　{v.source || '无源字段'}　
              {v.rule || '无规则'}
            </small>
            {v.stale && <p>映射或来源已变化，请移除后重新核实。</p>}
          </div>
          {visit && (
            <button className="link" onClick={() => visit(v)} aria-label={'定位 ' + v.target}>
              <ArrowUpRight size={16} />
            </button>
          )}
          {remove && (
            <button onClick={() => remove('fields', i)} aria-label={'移除 ' + v.target}>
              <X size={15} />
            </button>
          )}
        </div>
      ))}
      <h4>
        <ListChecks size={15} />
        验证依据及问题　{draft.evidence.length}
      </h4>
      {!draft.evidence.length && <small>未关联测试、批次或问题</small>}
      {draft.evidence.map((v, i) => (
        <div className="tr-ref" key={v.kind + v.id}>
          <div>
            <b>{v.title}</b>
            <small>
              {v.detail}　·　{formatTime(v.time)}
              {v.sample ? '　·　合成或造数' : ''}
            </small>
            {!!v.issues.length && <p>{v.issues.join('，')}</p>}
          </div>
          {follow && (
            <button className="link" onClick={() => follow(v)} aria-label={'打开 ' + v.title}>
              <ArrowUpRight size={16} />
            </button>
          )}
          {remove && (
            <button onClick={() => remove('evidence', i)} aria-label={'移除 ' + v.title}>
              <X size={15} />
            </button>
          )}
        </div>
      ))}
    </div>
  )
}

export function Picker({
  project,
  id,
  draft,
  set,
}: {
  project: string
  id: string
  draft: Draft
  set: (d: Draft) => void
}) {
  const [kind, tab] = useState(draft.category === '字段与取数' && !draft.fields.length ? 'mapping' : 'task')
  const [q, search] = useState('')
  const [state, show] = useState<{ key: string; results: PickResult | EvidenceResult }>()
  const [error, fail] = useState('')
  const mapping = kind === 'mapping'
  const key = JSON.stringify([project, id, kind, q])
  const result = state?.key === key ? state.results : undefined
  const data = mapping ? (result as PickResult) : undefined
  const items = !mapping ? (result as EvidenceResult) : undefined
  useEffect(() => {
    let live = true
    fail('')
    const timer = window.setTimeout(
      () => {
        trace<PickResult | EvidenceResult>(project, mapping ? 'mappings' : 'options', { id, kind, q })
          .then((results) => {
            if (live) show({ key, results })
          })
          .catch((e) => {
            if (live) fail(e.message)
          })
      },
      q ? 205 : 0,
    )
    return () => {
      live = false
      window.clearTimeout(timer)
    }
  }, [key])
  return (
    <div className="tr-picker">
      <div className="tr-pick-tabs">
        {[
          ['mapping', '映射字段'],
          ['task', '任务成果'],
          ['batch', '交付批次'],
          ['case', '关联问题'],
        ].map(([k, l]) => (
          <button
            className={kind === k ? 'on' : ''}
            key={k}
            onClick={() => {
              tab(k)
              search('')
            }}
          >
            {l}
          </button>
        ))}
      </div>
      <label className="tr-search">
        <Search size={15} />
        <input
          value={q}
          maxLength={120}
          placeholder={mapping ? '按目标、来源、中文名或场景查找' : '按标题或编号查找本项目记录'}
          aria-label="检索可用依据"
          onChange={(e) => search(e.target.value)}
        />
      </label>
      {error ? (
        <div className="tr-error">{error}</div>
      ) : !result ? (
        <Spinner />
      ) : (
        <>
          <small>
            {data
              ? data.version
                ? '工作簿 V' + data.version + ' · ' + data.total + ' 个字段。仅对原文线索排序，请核实后选择。'
                : '请先保存标准工作簿。'
              : '仅限本项目。关联成果后仍需人工核实批次、日期和覆盖范围。'}
          </small>
          {data?.incompatible && <p>当前归档不是标准工作簿，请先整理目标、场景和字段映射。</p>}
          <div className="tr-choices">
            {data?.items.map((v) => {
              const exists = draft.fields.some(
                (r) => !r.stale && r.version === v.version && identify(r) === identify(v),
              )
              return (
                <button
                  key={identify(v)}
                  className={exists ? 'on' : ''}
                  aria-pressed={exists}
                  disabled={!exists && draft.fields.length >= 64}
                  onClick={() => {
                    const fields = draft.fields.filter((r) => identify(r) !== identify(v))
                    set({ ...draft, fields: exists ? fields : [...fields, v] })
                  }}
                >
                  <div>
                    <b>
                      {v.label || v.target}　{v.target}
                    </b>
                    <small>
                      {v.scene} · {v.name}　{v.system} {v.source || '—'}　{v.rule || '未定'}
                    </small>
                    {v.why && <em>{v.why}</em>}
                  </div>
                  {exists ? <Check size={16} /> : <Plus size={16} />}
                </button>
              )
            })}
            {items?.items.map((v) => {
              const exists = draft.evidence.some((r) => r.kind === v.kind && r.id === v.id)
              return (
                <button
                  key={v.id}
                  aria-pressed={exists}
                  className={exists ? 'on' : ''}
                  disabled={!exists && draft.evidence.length >= 24}
                  onClick={() =>
                    set({
                      ...draft,
                      evidence: exists
                        ? draft.evidence.filter((r) => r.kind !== v.kind || r.id !== v.id)
                        : [...draft.evidence, v],
                    })
                  }
                >
                  <div>
                    <b>{v.title}</b>
                    <small>
                      {v.detail}　·　{formatTime(v.time)}
                      {v.sample ? '　·　合成或造数' : ''}
                    </small>
                    {!!v.issues.length && <em className="tr-red">{v.issues.join('，')}</em>}
                  </div>
                  {exists ? <Check size={16} /> : <Plus size={16} />}
                </button>
              )
            })}
            {!result.items.length && <small>未找到可用记录</small>}
            {(items?.more || (data && data.items.length < data.total)) && (
              <small>仅显示前 {result.items.length} 项，请缩小搜索范围。</small>
            )}
          </div>
        </>
      )}
    </div>
  )
}

export function Timeline({ project, id, items }: { project: string; id: string; items: Event[] }) {
  const [version, select] = useState(0)
  const [record, set] = useState<Revision>()
  const [error, fail] = useState('')
  useEffect(() => {
    if (!version) return
    let live = true
    fail('')
    trace<Revision>(project, 'snapshot', { id, version })
      .then((r) => {
        if (live) set(r)
      })
      .catch((e) => {
        if (live) fail(e.message)
      })
    return () => {
      live = false
    }
  }, [project, id, version])
  const d = record?.version === version ? record.details : undefined
  return (
    <div className="tr-timeline">
      {items.map((t) => (
        <section key={t.version}>
          <button onClick={() => select(version === t.version ? 0 : t.version)}>
            <CalendarClock size={16} />
            <b>
              V{t.version}　{t.verb}
            </b>
            <span>{t.actor}</span>
            <small>{formatTime(t.created)}</small>
            <ChevronDown size={15} />
          </button>
          {t.note && <p>{t.note}</p>}
          {t.version === version &&
            (error ? (
              <p className="tr-error">{error}</p>
            ) : !d ? (
              <Spinner />
            ) : (
              <div className="tr-snapshot">
                <b>{d.title}</b>
                <small>
                  {d.category}　·　{t.state}　·　{d.owner || '待分派'}　{d.due}
                </small>
                <dl>
                  {[
                    ['实施动作', d.action],
                    ['验收标准', d.criteria],
                    ['完成说明', d.conclusion],
                    ['查验凭证', d.proof],
                  ].map(([k, v]) => (
                    <div key={k}>
                      <dt>{k}</dt>
                      <dd>{v || '—'}</dd>
                    </div>
                  ))}
                </dl>
                <Links draft={d} />
              </div>
            ))}
        </section>
      ))}
    </div>
  )
}
