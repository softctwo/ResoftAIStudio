import { useMemo, useState } from 'react'
import { ArrowLeft, CheckCheck, ChevronRight, KeyRound, Search } from 'lucide-react'
import { inText } from './interview'
import { category, groupNames, recommended, type Match, type Pick, type Target } from './sourceDesign'

type Props = {
  match: Match
  picks: Record<string, Pick>
  set: (p: Record<string, Pick>) => void
  edit: (r: Target) => void
  enabled: boolean
}
export function SourceGrid({ match, picks, set, edit, enabled }: Props) {
  const [q, search] = useState('')
  const [filter, focus] = useState('全部')
  const [page, turn] = useState(0)
  const src = useMemo(() => new Map(match.columns.map((c) => [c.field, c])), [match])
  const list = match.rows.filter((r) =>
    inText(
      q,
      r.field,
      r.name,
      r.type,
      r.rule,
      r.origin,
      r.recommended,
      picks[r.id]?.field || '',
      ...r.ranked.map((e) => e.field + ' ' + src.get(e.field)?.name),
    ),
  )
  const tabs = groupNames.map((name) => ({
    name,
    items:
      name === '全部' ? list : list.filter((r) => (name === '已勾选' ? !!picks[r.id] : name === category(r))),
  }))
  const rows = tabs.find((t) => t.name === filter)!.items
  const n = 64
  const count = Math.max(1, Math.ceil(rows.length / n)),
    pos = Math.min(count - 1, page)
  const shown = rows.slice(pos * n, (pos + 1) * n)
  const safe = rows.filter((r) => r.safe && !picks[r.id])
  const selected = Object.keys(picks).length
  function toggle(r: Target) {
    if (picks[r.id]) {
      const copy = { ...picks }
      delete copy[r.id]
      set(copy)
    } else if (r.safe) bulk([r])
    else edit(r)
  }
  function bulk(rows: Target[]) {
    const copy = { ...picks }
    for (const r of rows) {
      const opt = recommended(r)
      if (r.safe && opt && !copy[r.id])
        copy[r.id] = { id: r.id, field: opt.field, direct: opt.direct, review: opt }
    }
    set(copy)
  }
  return (
    <>
      <div className="sd-bar">
        <div className="sd-heading">
          <strong>
            {match.source.system} · {match.table}
          </strong>
          <small>
            字典 V{match.source.version} · {match.columns.length} 列
          </small>
        </div>
        <label className="sd-search">
          <Search size={15} />
          <input
            placeholder="筛选字段名或类型"
            value={q}
            onChange={(e) => {
              search(e.target.value)
              turn(0)
            }}
          />
        </label>
        {enabled && (
          <button
            className="secondary"
            title="当前筛选结果中名称一致、类型兼容且无歧义的映射"
            disabled={!safe.length}
            onClick={() => bulk(safe)}
          >
            <CheckCheck size={16} />
            勾选低风险 {safe.length}
          </button>
        )}
      </div>
      <div className="sd-cats">
        {tabs.map((t) => (
          <button
            key={t.name}
            className={t.name === filter ? 'on' : ''}
            onClick={() => {
              focus(t.name)
              turn(0)
            }}
          >
            {t.name} <b>{t.items.length}</b>
          </button>
        ))}
      </div>
      {!match.primary && <div className="sd-warning">已配置其他取数表，需核对主源与关联关系，不能批选。</div>}
      <div className="sd-table" key={filter + ' ' + pos + ' ' + q}>
        <table>
          <thead>
            <tr>
              <th>选</th>
              <th>目标字段</th>
              <th></th>
              <th>物理来源</th>
              <th>匹配依据 / 风险</th>
              <th>加工</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            {shown.map((r) => {
              const p = picks[r.id],
                option = p?.review || recommended(r)
              const c = option && src.get(option.field)
              const label = p ? '已选' : category(r)
              const alert = option?.block || option?.alerts[0] || (!r.recommended && r.ranked[0]?.block)
              const note =
                alert ||
                r.locked ||
                (!p && r.total > 1 ? r.total + ' 个候选' : option?.reason || '待人工选择')
              const style = r.locked ? 'locked' : p ? 'selected' : r.safe ? 'safe' : 'review'
              return (
                <tr className={style} key={r.id}>
                  <td>
                    {!r.locked && enabled ? (
                      <input
                        type="checkbox"
                        checked={!!p}
                        aria-label={'选择 ' + r.field}
                        onChange={() => toggle(r)}
                      />
                    ) : (
                      <small>{r.line}</small>
                    )}
                  </td>
                  <td>
                    <button
                      title={r.field + ' · ' + r.name}
                      disabled={!!r.locked || !enabled}
                      onClick={() => edit(r)}
                    >
                      <strong>
                        {r.key === 'Y' && <KeyRound size={12} aria-label="主键" />}
                        {r.field || '未命名字段'}
                      </strong>
                      <small>
                        {r.name || '—'} · {r.type || '类型待核'}
                      </small>
                    </button>
                  </td>
                  <td>
                    <ArrowLeft size={14} />
                  </td>
                  <td>
                    <button
                      disabled={!!r.locked || !enabled}
                      onClick={() => edit(r)}
                      aria-label={'核对 ' + r.field}
                      title={c?.name || r.origin}
                    >
                      <strong>
                        {c?.field || r.origin || (r.locked ? '—' : r.total ? '选择候选' : '手工查找')}
                      </strong>
                      <small>
                        {c
                          ? [c.name || '—', c.type].join(' · ')
                          : [r.system, r.table, r.originType].filter(Boolean).join(' · ') || '—'}
                      </small>
                    </button>
                  </td>
                  <td>
                    <span className={'sd-state ' + (alert ? 'warn' : style)}>{label}</span>
                    <small title={note || ''}>{note}</small>
                  </td>
                  <td>
                    {r.rule || p?.direct ? (
                      <span title={r.rule}>{r.rule || '直取'}</span>
                    ) : (
                      <span className="sd-muted">{p ? '待补' : r.safe ? '拟直取' : '—'}</span>
                    )}
                  </td>
                  <td>
                    {!r.locked && enabled && (
                      <button aria-label={'查看候选 ' + r.field} onClick={() => edit(r)}>
                        <ChevronRight size={16} />
                      </button>
                    )}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
        {!shown.length && <div className="sd-none">当前筛选没有匹配字段</div>}
      </div>
      <div className="sd-foot">
        <b>
          已选 {selected} / {match.rows.length} 行
        </b>
        <span>补直取 {Object.values(picks).filter((p) => p.direct).length} 行</span>
        {selected > 0 && (
          <button className="link" onClick={() => set({})}>
            清空选择
          </button>
        )}
        <span className="mp-right" />
        {count > 1 ? (
          <>
            <button disabled={pos === 0} onClick={() => turn(pos - 1)}>
              上页
            </button>
            <span>
              {pos + 1} / {count}
            </span>
            <button disabled={pos === count - 1} onClick={() => turn(pos + 1)}>
              下页
            </button>
          </>
        ) : (
          <span className="sd-foot-hint">仅填空白 · 需预检后归档</span>
        )}
      </div>
    </>
  )
}
