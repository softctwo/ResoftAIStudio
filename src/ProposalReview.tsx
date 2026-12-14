import CandidateSample, { type Quoted } from './CandidateSample'
import BlendReview from './BlendReview'
import ExpertDecision, { Log, keySet, remaining, type Mode, type ExpertProps } from './ExpertDecision'
import { RecipeView } from './RecipeView'
import { useState } from 'react'
import {
  ChevronRight,
  Database,
  FileSpreadsheet,
  FlaskConical,
  GitMerge,
  Search,
  ShieldCheck,
  Sparkles,
  X,
} from 'lucide-react'
import { useAccess } from './Access'
import { Spinner } from './common'
import { askInterview } from './interview'
import {
  badge,
  exportProposal,
  hypothesis,
  label,
  number,
  proof,
  routes,
  type Branch,
  type Opinion,
  type Proposal,
  type ProposalRow,
  type Target,
} from './proposals'

type Props = ExpertProps & { model: boolean }
function Evidence({
  project,
  draft,
  model,
  branch,
  row,
  t,
  close,
  decide,
}: Props & { decide: (mode: Mode) => void; branch: Branch; row: ProposalRow; t: Target; close: () => void }) {
  const [answer, save] = useState<Opinion>()
  const [error, fail] = useState(''),
    [busy, wait] = useState(false)
  const { can } = useAccess()
  async function ask() {
    wait(true)
    fail('')
    try {
      save(
        await askInterview<Opinion>(project, 'agentOpinion', {
          ...proof(draft),
          scene: branch.id,
          field: t.id,
        }),
      )
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  return (
    <div className="pa-evidence">
      <div className="pa-line">
        <strong>{label(t)}</strong>
        <button className="icon-btn" aria-label="收起候选依据" onClick={close}>
          <X size={16} />
        </button>
      </div>
      {draft.review.scopes[branch.id]?.fields[row.id] && (
        <Log v={draft.review.scopes[branch.id].fields[row.id]} />
      )}
      {draft.current && can('accept') && (
        <button
          className="primary ed-entry"
          onClick={() =>
            decide(draft.review.scopes[branch.id]?.decision === '纳入' ? '字段评审' : '本场评审')
          }
        >
          {draft.review.scopes[branch.id]?.decision === '纳入' ? '评审该字段' : '先审场景范围'}
        </button>
      )}
      <small>
        {t.field} · {t.type || '类型待补'} · 目标字段第 {t.line} 行
      </small>
      {row.hypotheses?.length ? (
        <div className="pa-hints">
          <strong>元数据初判 · 仅供核实</strong>
          {row.hypotheses.map((h) => (
            <div key={h.branch}>
              <b>
                分支 {h.branch} · {h.kind || '取法待定'}
              </b>
              {h.ref?.join(' / ') || '批次参数'}
              <small>
                {h.side.length ? '分支线索 ' + h.side.join(' / ') + ' · ' : ''}
                {h.why}
              </small>
              <small className="pa-warn">{h.risks.join(' · ')}</small>
              {h.checks?.map((c) => (
                <small key={c.tag} className="pa-warn">
                  优先复核 · {c.tag}。{c.ask}
                </small>
              ))}
              {h.ambiguous ? (
                <small>已取消预选。先核实系统覆盖范围和去重条件。</small>
              ) : h.checks?.length ? (
                <small>已取消预选。请核实后独立选择取法。</small>
              ) : !h.compatible ? (
                <small>尚无相同取法的可用选项，需补访。</small>
              ) : null}
            </div>
          ))}
        </div>
      ) : null}
      <p className="pa-question">{row.originalAsk || row.ask}</p>
      {!!row.blend && (
        <button className="secondary" onClick={() => decide('组合评审')}>
          核对 {row.blend} 路明细
        </button>
      )}
      {model && can('analysis') && !!row.options.length && (
        <button className="secondary" onClick={ask} disabled={busy}>
          {busy ? <Spinner /> : <Sparkles size={15} />}本机模型比选
        </button>
      )}
      {error && (
        <p role="alert" className="pa-warn">
          {error}
        </p>
      )}
      {answer && (
        <div className="pa-opinion">
          <b>
            {answer.model || answer.mode} ·{' '}
            {answer.option
              ? '建议核对候选 ' + (row.options.findIndex((v) => v.id === answer.option) + 1)
              : '暂不选列'}
          </b>
          {answer.hold && <p>{answer.hold}</p>}
          <p>{answer.question}</p>
        </div>
      )}
      {row.total > row.options.length && (
        <small>
          共 {row.total} 处候选，保留 {row.options.length} 处。需在完整字典核实。
        </small>
      )}
      {row.options.map((v, i) => (
        <section key={v.id}>
          <div className="pa-line">
            <b>
              候选 {i + 1} · {v.route}
            </b>
            <span>{v.id === row.proposed ? '初稿选用' : v.why}</span>
          </div>
          <strong>
            {v.system} / {v.table}.{v.column.field}
          </strong>
          <small>
            {v.tableLabel || '表说明待补'} · 字典 V{v.version} 第 {v.column.line} 行
          </small>
          <p>
            {v.column.name || '含义待补'} · {v.column.type || '类型待补'}　
            {v.column.key === 'Y' ? '主键' : ''}{' '}
            {v.column.nullable === 'N' ? '非空' : v.column.nullable === 'Y' ? '可空' : '可空性待核'}
          </p>
          {v.column.note && <p>{v.column.note}</p>}
          {v.column.domain && <small>来源值域　{v.column.domain}</small>}
          <small className={v.support ? 'pt-tag' : ''}>
            {draft.withdrawn && v.support ? '已停用 · ' : ''}
            {v.why} · {v.rule || '规则待确认'}
          </small>
          {v.route !== '主表' && (
            <p className="pa-condition">
              {v.route === '关联' ? '关联键' : '先按键汇总'}　{routes(v.join) || '缺少完整依据'}
            </p>
          )}
          {!!v.risks.length && <p className="pa-warn">{v.risks.join(' · ')}</p>}
        </section>
      ))}
      <small>候选与比选建议仅供专家复核。未修改已归档的 Mapping。</small>
    </div>
  )
}

function Scope({ draft, branch: b }: { draft: Proposal; branch: Branch }) {
  const role = draft.opinion?.roles.find((v) => v.id === b.main.id)
  return (
    <div className="pa-scope">
      <div className="pa-line">
        <strong>主表 · {badge(b.main)}</strong>
        <small>
          字典 V{b.main.version} · {b.main.label} · {b.main.columns} 列
        </small>
      </div>
      {b.prior && (
        <p className="pt-tag">
          验收参考　{b.prior.product} / {b.prior.edition} / {b.prior.topic}　命中 {b.prior.matched} 项，
          {b.prior.conflicts} 项有分歧。请另核本项目范围与二次开发。
        </p>
      )}
      {b.prior?.recipe && (
        <details className="prv-note">
          <summary>本项目还原的验收组合 · {b.prior.recipe.count} 个项目</summary>
          <RecipeView value={b.prior.recipe} disputed={b.prior.disputed} />
        </details>
      )}
      <p>主键声明　{b.main.keys.join(' + ') || '未登记'}</p>
      <p>目标主键　{draft.report.allKeys.join(' + ') || '未登记'}</p>
      {b.risks.length > 0 && <p className="pa-warn">{b.risks.join(' · ')}</p>}
      {draft.opinion && (
        <div className="pa-opinion">
          <b>
            {draft.opinion.model || draft.opinion.mode}
            {role && ' · ' + role.role}
            {draft.opinion.first === b.main.id && ' · 优先核实'}
          </b>
          <p>{draft.opinion.question}</p>
        </div>
      )}
      <div className="pa-scroll">
        <table>
          <thead>
            <tr>
              {['建议关系', '系统 / 表', '键对应', '候选列数', '核实重点'].map((v) => (
                <th key={v}>{v}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {b.related.map((v) => (
              <tr key={v.id}>
                <td>
                  {v.role === '关联' ? '多对一关联' : '先汇总再关联'}
                  {draft.opinion?.roles
                    .filter((r) => r.id === v.id)
                    .map((r) => (
                      <small key={r.id} className={r.role !== v.role ? 'pa-warn' : ''}>
                        模型意见 · {r.role}
                      </small>
                    ))}
                </td>
                <td>
                  {v.system} / {v.table}
                  <small>字典 V{v.version}</small>
                </td>
                <td>{routes(v.join) || '关联依据不完整'}</td>
                <td>{v.count}</td>
                <td>{v.role === '关联' ? '同键唯一、生效期、未命中' : '流水唯一、币种、共同汇总范围'}</td>
              </tr>
            ))}
            {!b.related.length && (
              <tr>
                <td colSpan={5}>未找到可解释的补充表或明细表，请核实是否存在独立台账。</td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
      <p>
        现存 {draft.existing.length}{' '}
        个场景。此次分析保留原版规则和证据，分支的业务范围、过滤条件及去重键待评审。
      </p>
      <p>
        分析了 {draft.usedHelpers} / {draft.helpers}{' '}
        张候选辅助表。识别到的完整主键只说明可以尝试关联，仍须实际数据验证。
      </p>
      <details>
        <summary>原件与版本 · {draft.pins.assets.length} 个系统</summary>
        {draft.pins.assets.map((v) => (
          <small key={v.id}>
            {v.system} · V{v.version} · {v.digest}
          </small>
        ))}
        <small>
          工作簿 V{draft.base} · {draft.pins.digest}
        </small>
      </details>
    </div>
  )
}

export default function ProposalReview(props: Props) {
  const { draft, project } = props
  const { can } = useAccess()
  const [selected, select] = useState(0),
    [row, inspect] = useState(-1)
  const [query, find] = useState(''),
    [filter, set] = useState(''),
    [scope, switchTo] = useState(false)
  const [busy, wait] = useState(false),
    [error, fail] = useState('')
  const branch = draft.branches[selected]
  const [mode, decide] = useState<Mode>(),
    [expert, identify] = useState('')
  const state = draft.review,
    scene = state.scopes[branch.id],
    admitted = scene?.decision === '纳入'
  const edit = can('accept') && draft.current
  const keys = keySet(draft, branch)
  const direct = remaining(draft, branch, true),
    left = remaining(draft, branch)
  const [samples, showSamples] = useState(false)
  const [quote, cite] = useState<Quoted>()
  const close = () => {
    decide(undefined)
    cite(undefined)
  }
  function after() {
    if (mode === '字段评审' || mode === '组合评审') inspect(-1)
    close()
  }
  const items = branch.rows
    .map((r, i) => ({ r, t: draft.targets[i], i }))
    .filter(
      ({ r, t }) =>
        (!filter || filter === r.status) &&
        [
          t.field,
          t.name,
          ...r.options.map((v) => v.system + ' ' + v.table + ' ' + v.column.field + ' ' + v.column.name),
        ]
          .join(' ')
          .toLowerCase()
          .includes(query.trim().toLowerCase()),
    )
  function reset() {
    inspect(-1)
    find('')
    set('')
  }
  async function download() {
    wait(true)
    fail('')
    try {
      await exportProposal(project, draft)
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  return (
    <>
      <div className="pa-review-top">
        <div>
          <strong>Mapping 初稿</strong>
          <span>
            {draft.brief.branches} 个场景 · {number(draft.brief.items)} 项取法 · 分析人 {draft.actor}
          </span>
          <small>
            {draft.pins.purpose || '按接口定义分析'}　{draft.pins.assets.length} 个系统 ·{' '}
            {number(draft.report.tables)} 张源表 · {number(draft.report.columns)} 列
          </small>
        </div>
        <div className="pa-line">
          <span className="pa-warn">
            {draft.withdrawn
              ? '验收参考已停用 · 仅回看'
              : draft.current || state.applied
                ? state.phase
                : '依据已换版 · 仅回看'}
          </span>
          <button className="secondary" onClick={() => showSamples(true)}>
            <FlaskConical size={15} />
            样本核验
          </button>
          <button className="secondary" onClick={() => decide('评审记录')}>
            评审记录 {state.revision}
          </button>
          {can('mapping') && draft.current && state.ready && (
            <button className="primary" onClick={() => decide('转入新版')}>
              预览转版
            </button>
          )}
          {can('internal') && (
            <button className="secondary" disabled={busy} onClick={download}>
              {busy ? <Spinner /> : <FileSpreadsheet size={15} />}导出评审稿
            </button>
          )}
        </div>
      </div>
      {error && (
        <p role="alert" className="pa-alert">
          {error}
        </p>
      )}
      <div className="pa-work">
        <nav className="pa-branches" aria-label="分析场景">
          {draft.branches.map((b, i) => (
            <button
              className={selected === i ? 'chosen' : ''}
              key={b.id}
              onClick={() => {
                select(i)
                reset()
              }}
            >
              <div>
                <Database size={14} />
                <b>{b.main.system}</b>
              </div>
              {b.prior && (
                <small className="pt-tag">
                  {b.prior.product}　{b.prior.matched} 项参考
                </small>
              )}
              <small>
                {b.main.table} · {b.main.label || '表名待补'}
              </small>
              <span>
                {state.scopes[b.id]
                  ? state.scopes[b.id].decision +
                    ' · 已审 ' +
                    Object.keys(state.scopes[b.id].fields).length +
                    '/' +
                    b.rows.length
                  : (b.stats['直接候选'] || 0) +
                    ' 直接 · ' +
                    (b.rows.length - (b.stats['直接候选'] || 0)) +
                    ' 需核实'}
              </span>
            </button>
          ))}
        </nav>
        <div className="pa-review-body">
          <div className="pa-controls">
            <button className={!scope ? 'active' : ''} onClick={() => switchTo(false)}>
              字段建议
            </button>
            <button
              className={scope ? 'active' : ''}
              onClick={() => {
                switchTo(true)
                inspect(-1)
              }}
            >
              <GitMerge size={14} />
              场景依据
            </button>
            {!scope && (
              <>
                <label className="pa-search">
                  <Search size={14} />
                  <input
                    type="search"
                    aria-label="检索建议"
                    value={query}
                    placeholder="目标字段或来源"
                    onChange={(e) => {
                      find(e.target.value)
                      inspect(-1)
                    }}
                  />
                </label>
                <select
                  aria-label="按核实类型筛选"
                  value={filter}
                  onChange={(e) => {
                    set(e.target.value)
                    inspect(-1)
                  }}
                >
                  <option value="">全部 {branch.rows.length} 项</option>
                  {Object.entries(branch.stats).map(([k, v]) => (
                    <option key={k} value={k}>
                      {k} {v}
                    </option>
                  ))}
                </select>
              </>
            )}
          </div>
          <div className="ed-rail">
            <span title={scene?.note}>
              {scene
                ? (admitted ? '纳入 · ' + (scene.where || '整份输入') : scene.decision) + ' / ' + scene.actor
                : '本场边界待核实'}
            </span>
            {edit && (
              <button className="link" onClick={() => decide('本场评审')}>
                {scene ? '重审范围' : '评审范围'}
              </button>
            )}
            {edit && admitted && !!keys.length && (
              <button className="link" onClick={() => decide('核对主键')}>
                核对主键 {keys.length}
              </button>
            )}
            {edit && admitted && !!direct.length && (
              <button className="link" onClick={() => decide('直取清单')}>
                核对直取 {direct.length}
              </button>
            )}
            {!!branch.blend && (
              <button className="link" onClick={() => decide('组合评审')}>
                <GitMerge size={14} />
                组合评审 {branch.blend.topics.length}
              </button>
            )}
            {edit && admitted && !!left.length && (
              <button className="link" onClick={() => decide('补访清单')}>
                余项转补访 {left.length}
              </button>
            )}
            <small>
              全稿采纳 {state.accepted}　补访 {state.follow}　退回 {state.blocked}
            </small>
          </div>
          {scope ? (
            <Scope draft={draft} branch={branch} />
          ) : (
            <div className="pa-scroll">
              <table className="pa-fields">
                <thead>
                  <tr>
                    {['目标字段', '候选取数', '建议加工', '核实类型', ''].map((k) => (
                      <th key={k}>{k}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {items.map(({ r, t, i }) => {
                    const action = scene?.fields[r.id]
                    const v = action ? r.options.find((o) => o.id === action.option) : hypothesis(r)
                    return (
                      <tr key={t.id} className={row === i ? 'chosen' : ''} onClick={() => inspect(i)}>
                        <td>
                          <button onClick={() => inspect(i)}>
                            {label(t)} {t.key === 'Y' && <ShieldCheck size={13} />}
                          </button>
                          <small>
                            {t.field} · {t.type}
                          </small>
                        </td>
                        <td>
                          {action?.assembly ? (
                            <>
                              {action.assembly.terms.length} 路{action.assembly.terms[0].op}
                              <small>{action.assembly.terms.map((x) => x.alias).join(' · ')}</small>
                            </>
                          ) : v ? (
                            <>
                              {v.table}.{v.column.field}
                              <small>
                                {v.system} · V{v.version} 第 {v.column.line} 行
                              </small>
                            </>
                          ) : r.status === '汇总待核' ? (
                            <>
                              {r.blend || r.options.filter((o) => o.route === '汇总').length} 路汇总线索
                              <small>需核实参与范围</small>
                            </>
                          ) : r.total ? (
                            <>
                              {r.total} 个来源候选<small>待专家选择</small>
                            </>
                          ) : (
                            '无可靠来源'
                          )}
                        </td>
                        <td>
                          {action?.assembly ? '组合取值' : v?.rule || '—'}
                          {v?.route === '关联' && <small>关联取值</small>}
                        </td>
                        <td>
                          <span
                            className={
                              r.status === '直接候选'
                                ? 'pa-direct'
                                : r.status === '口径待核'
                                  ? 'pa-check'
                                  : 'pa-follow'
                            }
                          >
                            {r.status}
                          </span>
                          {r.options.some((o) => o.support) && (
                            <small className="pt-tag">
                              {draft.withdrawn
                                ? '参考已停用'
                                : branch.prior?.product + ' / ' + branch.prior?.edition}
                            </small>
                          )}
                          {action && (
                            <small>
                              {action.decision} · {action.actor}
                            </small>
                          )}
                        </td>
                        <td>
                          <ChevronRight size={15} />
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
              {!items.length && <p className="pa-none">未找到匹配字段</p>}
            </div>
          )}
        </div>
        {row >= 0 && (
          <Evidence
            {...props}
            decide={decide}
            key={selected + '-' + row}
            branch={branch}
            row={branch.rows[row]}
            t={draft.targets[row]}
            close={() => inspect(-1)}
          />
        )}
      </div>
      {samples && (
        <CandidateSample
          {...props}
          close={() => showSamples(false)}
          cite={(q) => {
            const index = draft.branches.findIndex((b) => b.id === q.scene)
            const pos = draft.targets.findIndex((t) => t.id === q.probe.field)
            if (index < 0 || pos < 0) return
            reset()
            switchTo(false)
            select(index)
            inspect(pos)
            showSamples(false)
            if (state.scopes[q.scene]?.decision === '纳入') {
              cite(q)
              decide('字段评审')
            } else decide('本场评审')
          }}
        />
      )}
      {mode === '组合评审' ? (
        <BlendReview
          {...props}
          {...{ expert, identify, branch, after, close }}
          initial={branch.rows[row]?.id}
        />
      ) : (
        mode && (
          <ExpertDecision
            quote={quote}
            {...props}
            {...{ mode, expert, identify, branch, after, close }}
            index={row}
          />
        )
      )}
    </>
  )
}
