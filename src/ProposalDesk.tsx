import { useEffect, useState } from 'react'
import { Database, FolderSearch, ScanSearch, Sparkles } from 'lucide-react'
import { useAccess } from './Access'
import { Spinner } from './common'
import { formatTime } from './domain'
import { askInterview } from './interview'
import { badge, number, type Head, type Proposal, type Scan, type Source } from './proposals'
import ProposalReview from './ProposalReview'
import BlindMapping, { blindInput, type FirstPass } from './BlindMapping'
import PriorRegistry from './PriorRegistry'
import PriorMatch, { type Reference } from './PriorMatch'
import './proposal.css'

type Props = {
  adopted: (id: string) => void
  actor: string
  project: string
  target: string
  version: number
  dirty: boolean
  model: boolean
  archive: () => void
  customer: () => void
  standards: () => void
  tables: string[][]
  change: (id: string) => void
}
function Discovery({ params, scan, open }: { params: Props; scan: Scan; open: (v: Proposal) => void }) {
  const { project, actor, version, target, model } = params
  const { can } = useAccess()
  const [data, show] = useState(scan)
  const [blind, preview] = useState<FirstPass>()
  const [basis, carry] = useState('')
  const [prior, match] = useState<Source>()
  const [refs, pin] = useState<Record<string, Reference>>({})
  const [sources, pick] = useState<Source[]>(() => scan.candidates.filter((v) => scan.choices.includes(v.id)))
  const [purpose, edit] = useState(scan.purpose),
    [query, search] = useState('')
  const [kind, limit] = useState(''),
    [busy, wait] = useState(false),
    [error, fail] = useState('')
  const [useAI, toggle] = useState(false)
  const rows = data.candidates.filter((v) => !kind || v.role === kind)
  const stale = data.purpose !== purpose.trim()
  const count = data.targetCount * sources.length
  function change(v: Source) {
    carry('')
    if (sources.some((t) => t.id === v.id)) {
      pick(sources.filter((t) => t.id !== v.id))
      const copy = { ...refs }
      delete copy[v.id]
      pin(copy)
    } else if (sources.length < 12) pick([...sources, v])
  }
  async function run(draft = false) {
    wait(true)
    fail('')
    try {
      const args = { target, version, actor, purpose }
      if (!draft) {
        const plan = await askInterview<Scan>(project, 'agentScan', { ...args, q: query })
        if (plan.token !== data.token) {
          carry('')
          pin({})
          pick(plan.candidates.filter((v) => plan.choices.includes(v.id)))
          if (query) fail('分析范围已变更，请重新核实所选主表。')
        }
        show(plan)
        limit('')
      } else
        open(
          await askInterview<Proposal>(project, 'agentDraft', {
            ...args,
            token: data.token,
            model: useAI,
            priors: Object.values(refs),
            metadataStamp: basis || undefined,
            sources: sources.map((v) => v.id),
          }),
        )
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  async function first() {
    wait(true)
    fail('')
    try {
      preview(await askInterview<FirstPass>(project, 'agentBlind', blindInput(data)))
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  if (blind)
    return (
      <BlindMapping
        {...{ project, model, actor }}
        scan={data}
        draft={blind}
        close={() => preview(undefined)}
        select={(v) => {
          pin({})
          pick(v)
          carry(blind.stamp)
          show({
            ...data,
            candidates: [...v, ...data.candidates.filter((c) => !v.some((m) => m.id === c.id))],
          })
          preview(undefined)
          limit('')
          edit(data.purpose)
          search('')
        }}
      />
    )
  return (
    <>
      {prior && (
        <PriorMatch
          project={project}
          scan={data}
          main={prior}
          prior={refs[prior.id]}
          close={() => match(undefined)}
          save={(value) => {
            const next = { ...refs }
            if (value) {
              carry('')
              next[prior.id] = value
            } else delete next[prior.id]
            pin(next)
            match(undefined)
          }}
        />
      )}
      <div className="pa-intro">
        <div className="pa-kpis">
          <b>{number(data.targetCount)} 个目标字段</b>
          <span>{data.assets.length} 个系统</span>
          <span>{number(data.tables)} 张表</span>
          <span>{number(data.columns)} 个来源字段</span>
          <span>{number(data.matched)} 张表有命中</span>
          <button
            className="secondary"
            style={{ marginLeft: 'auto' }}
            disabled={busy || stale}
            onClick={first}
          >
            <ScanSearch size={15} />
            元数据盲测
          </button>
        </div>
        <div className="pa-line">
          <input
            disabled={busy}
            aria-label="分析业务说明"
            maxLength={400}
            value={purpose}
            onChange={(e) => edit(e.target.value)}
            placeholder="补充业务主题，例如贷款余额、债券持仓。用于匹配表名，不直接生成过滤条件。"
          />
          <input
            disabled={busy}
            type="search"
            aria-label="查找分析来源"
            placeholder="系统、表名或含义"
            value={query}
            onChange={(e) => search(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') void run()
            }}
          />
          <button className="secondary" disabled={busy} onClick={() => run()}>
            <ScanSearch size={15} />
            重新分析
          </button>
        </div>
        <div className="pa-line">
          <span>目标键　{data.allKeys.join(' + ') || '未明确，请向业务核实'}</span>
          <span className="pa-mute">每张勾选的主表拟一个出数场景，辅助表由系统另行匹配</span>
          <select value={kind} aria-label="筛选来源作用" onChange={(e) => limit(e.target.value)}>
            <option value="">全部角色</option>
            {[...new Set(data.candidates.map((v) => v.role))].map((k) => (
              <option key={k}>{k}</option>
            ))}
          </select>
        </div>
      </div>
      {!!error && (
        <p className="pa-alert" role="alert">
          {error}
        </p>
      )}
      <div className="pa-scroll">
        <table className="pa-found">
          <thead>
            <tr>
              {['主表', '系统与版本', '物理表', '建议用途', '业务键命中', '字段命中', '依据与风险'].map(
                (c) => (
                  <th key={c}>{c}</th>
                ),
              )}
            </tr>
          </thead>
          <tbody>
            {rows.map((t) => {
              const checked = sources.some((v) => v.id === t.id)
              return (
                <tr key={t.id} className={checked ? 'chosen' : ''}>
                  <td>
                    <input
                      type="checkbox"
                      checked={checked}
                      aria-label={'选择主表 ' + badge(t)}
                      disabled={busy || t.columns > 4096 || (!checked && sources.length >= 12)}
                      onChange={() => change(t)}
                    />
                  </td>
                  <td>
                    {t.system}
                    <small>字典 V{t.version}</small>
                    {checked && (
                      <button
                        className="pt-btn"
                        disabled={stale || busy}
                        aria-label={'验收参考 ' + badge(t)}
                        onClick={() => match(t)}
                      >
                        {refs[t.id] ? (
                          <span className="pt-has">{refs[t.id].matched} 项验收参考</span>
                        ) : (
                          '验收参考'
                        )}
                      </button>
                    )}
                  </td>
                  <td>
                    <strong>{t.table}</strong>
                    <small>
                      {t.label} · {t.columns} 列
                    </small>
                  </td>
                  <td>
                    <span
                      className={
                        t.role === '出数候选' ? 'pa-direct' : t.role === '补充属性' ? 'pa-check' : 'pa-follow'
                      }
                    >
                      {t.role}
                    </span>
                  </td>
                  <td>
                    {t.declaredHits} / {data.allKeys.length}
                    <small>{t.declaredConfirmed} 列为来源键</small>
                  </td>
                  <td>
                    {t.hits} / {data.targetCount}
                    <small>
                      含义命中 {t.semantic} · 类型相容 {t.compatible}
                    </small>
                  </td>
                  <td>
                    {!!t.risks.length && <div className="pa-warn">{t.risks.join(' · ')}</div>}
                    <small>
                      {t.keys.length ? '源键 ' + t.keys.join(' + ') : '无主键声明'}
                      {t.topic.length ? ' · 主题 ' + t.topic.join(' / ') : ''}
                    </small>
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
        {!rows.length && <p className="pa-none">此范围无匹配表，可按系统或表名重新分析。</p>}
        {data.count > data.candidates.length && (
          <p className="pa-none">
            显示前 {data.candidates.length} / {data.count} 张候选表。可以按名称缩小范围。
          </p>
        )}
      </div>
      <div className="pa-launch">
        <div className="pa-picks">
          <b>出数主表 {sources.length} / 12</b>
          {basis && (
            <button
              title="变更主表或采用历史参考将移除本轮元数据线索"
              disabled={busy}
              onClick={() => carry('')}
            >
              附盲测候选 · {basis.slice(0, 8)} ×
            </button>
          )}
          {sources.map((t) => (
            <button key={t.id} title={'取消选择 ' + badge(t)} onClick={() => change(t)} disabled={busy}>
              {badge(t)}
              {refs[t.id] ? ' · 参考 ' + refs[t.id].matched : ''} ×
            </button>
          ))}
        </div>
        {stale && <p className="pa-warn">业务说明已改，请重新分析。</p>}
        {count > 3200 && <p className="pa-warn">本次共 {count} 项，请拆至 3,200 项以内。</p>}
        <div className="pa-line">
          {model && (
            <label>
              <input
                type="checkbox"
                checked={useAI}
                disabled={busy}
                onChange={(e) => toggle(e.target.checked)}
              />{' '}
              本机模型复核主表角色
            </label>
          )}
          {busy && (
            <span role="status">
              <Spinner /> 正在核实字典与候选…
            </span>
          )}
          <button
            className="primary"
            disabled={busy || !can('mapping') || !sources.length || stale || count > 3200}
            onClick={() => run(true)}
          >
            <Sparkles size={15} />
            生成初版 Mapping · {count} 项
          </button>
        </div>
      </div>
    </>
  )
}

export default function ProposalDesk(props: Props) {
  const { project, target, actor, version, dirty, archive, standards, customer, tables, change, model } =
    props
  const { can } = useAccess()
  const [draft, set] = useState<Proposal>()
  const [register, manage] = useState(false)
  const [records, list] = useState<Head[]>([])
  const [error, fail] = useState(''),
    [busy, wait] = useState(false)
  const [analysis, load] = useState<Scan>()
  const [attempt, retry] = useState(0)
  const blocked = dirty || !version || !target
  useEffect(() => {
    if (blocked) return
    let current = true
    const init = async () => {
      wait(true)
      fail('')
      try {
        const history = await askInterview<{ items: Head[] }>(project, 'agentList', { target })
        if (!current) return
        list(history.items)
        if (can('analysis')) {
          const scan = await askInterview<Scan>(project, 'agentScan', { target, actor, version })
          if (current) load(scan)
        }
      } catch (e) {
        if (current) fail((e as Error).message)
      } finally {
        if (current) wait(false)
      }
    }
    void init()
    return () => {
      current = false
    }
  }, [blocked, version, target, project, attempt])
  function open(v: Proposal) {
    set(v)
    list([v, ...records.filter((r) => r.id !== v.id)])
  }
  async function choose(id: string) {
    if (!id) {
      set(undefined)
      fail('')
      return
    }
    wait(true)
    fail('')
    try {
      set(await askInterview<Proposal>(project, 'agentDetail', { id }))
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  if (blocked)
    return (
      <div className="pa-none">
        <FolderSearch size={30} />
        <h2>{dirty ? '先保存当前工作稿' : '选择监管集市或报送接口表'}</h2>
        <p>按保存版本与项目最新字典分析，初版和评审意见单独留存。</p>
        <div className="pa-line">
          {can('mapping') && target && (
            <button className="primary" onClick={archive}>
              归档当前工作簿
            </button>
          )}
          {!dirty && (
            <button className="secondary" onClick={standards}>
              选择标准接口
            </button>
          )}
        </div>
      </div>
    )
  return (
    <div className="pa">
      {register && (
        <PriorRegistry
          {...{ project, target, version, actor }}
          close={() => {
            manage(false)
            if (draft) void choose(draft.id)
          }}
        />
      )}
      <div className="pa-toolbar">
        <label>
          <Database size={15} /> 目标表
          <select
            aria-label="业务分析目标表"
            value={target}
            onChange={(e) => change(e.target.value)}
            disabled={busy}
          >
            {tables
              .filter((v) => v[0])
              .map((t) => (
                <option key={t[0]} value={t[0]}>
                  {t[2]} · {t[1]}
                </option>
              ))}
          </select>
        </label>
        <span>V{version}</span>
        <button className="link" onClick={customer}>
          客户元数据
        </button>
        {can('share') && (
          <button className="link" onClick={() => manage(true)}>
            本项目验收参考
          </button>
        )}
        <select
          aria-label="查看初稿版本"
          value={draft?.id || ''}
          disabled={busy}
          onChange={(e) => choose(e.target.value)}
        >
          <option value="">新分析 · 历史 {records.length} 份</option>
          {records.map((r) => (
            <option key={r.id} value={r.id}>
              V{r.base} · {formatTime(r.created)} · {r.actor} · {r.brief.branches} 场
            </option>
          ))}
        </select>
        {draft && (
          <button className="secondary" disabled={busy} onClick={() => choose('')}>
            返回来源分析
          </button>
        )}
      </div>
      {error && (
        <p className="pa-alert" role="alert">
          {error}{' '}
          <button className="link" onClick={() => retry(attempt + 1)}>
            重新读取
          </button>
        </p>
      )}
      {busy ? (
        <p className="pa-none">
          <Spinner /> 正在核对目标版本与项目元数据…
        </p>
      ) : draft ? (
        <ProposalReview
          key={draft.id}
          {...{ draft, project, model }}
          actor={props.actor}
          adopted={props.adopted}
          update={open}
        />
      ) : analysis ? (
        <Discovery key={analysis.token} params={props} scan={analysis} open={open} />
      ) : (
        <div className="pa-none">
          <Database size={28} />
          <h2>{can('analysis') ? '登记项目的客户元数据' : '可从上方查看已有初稿'}</h2>
          <p>按系统分别登记表名、字段、含义、类型、主键及可空性。分析过程读取字典定义，无需上传业务明细。</p>
          <button className="secondary" onClick={customer}>
            打开客户元数据
          </button>
        </div>
      )}
    </div>
  )
}
