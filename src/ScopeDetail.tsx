import { useEffect, useState } from 'react'
import { ArrowUpRight, Check, CircleAlert, Link2, Search, History, Unlink } from 'lucide-react'
import { Overlay, Spinner } from './common'
import { useAccess } from './Access'
import { formatTime } from './domain'
import {
  scopeAPI,
  selection,
  tint,
  type Desk,
  type Detail,
  type Row,
  type Option,
  type Ref,
} from './reportScope'

export function SourceLine({ d, r }: { d: Desk; r: Ref }) {
  return (
    <div className="sr-source">
      <span>
        <b>{r.title}</b>
        <small>
          {r.revision}　{r.date}　{r.seal.slice(0, 12)}
        </small>
      </span>
      <button className="link" onClick={() => d.visit(r)}>
        打开来源
        <ArrowUpRight size={13} />
      </button>
    </div>
  )
}

export function ScopeDetail({
  desk: d,
  row,
  first,
  others,
}: {
  desk: Desk
  row: Row
  first: string
  others: Row[]
}) {
  const a = useAccess()
  const labels = d.data.labels
  const [stage, select] = useState(
    first || row.stages.find((k) => !['已关联', '已说明'].includes(row.cells[k].state)) || row.stages[0],
  )
  const [item, set] = useState<Detail>()
  const [list, populate] = useState<Option[]>()
  const [picks, choose] = useState<string[]>([])
  const [error, fail] = useState('')
  const [busy, wait] = useState(false)
  const [q, filter] = useState('')
  const [note, write] = useState('')
  const [batch, many] = useState(false)
  const [confirmed, agree] = useState(false)
  const [history, log] = useState(false)
  const [showAll, reveal] = useState(false)
  const [page, move] = useState(0)
  const [who, name] = useState(d.actor)
  const editable = a.can('analysis') && !['待复核', '已核验'].includes(row.state)
  const canBatch =
    others.length > 1 &&
    others.every((r) => r.stages.includes(stage) && !['待复核', '已核验'].includes(r.state))
  const old = item?.links[stage]
  const cell = row.cells[stage]
  const visible = (list || []).filter(
    (i) =>
      (showAll || !i.sample) &&
      [i.title, i.id, i.summary, i.key].join(' ').toLowerCase().includes(q.trim().toLowerCase()),
  )
  const picked = list?.filter((i) => picks.includes(i.key)) || []
  useEffect(() => {
    let active = true
    fail('')
    populate(undefined)
    choose([])
    write('')
    agree(false)
    many(false)
    filter('')
    reveal(false)
    move(0)
    const args = { id: row.id, stage }
    Promise.all([
      scopeAPI<Detail>(d, 'Row', args),
      scopeAPI<{ options: Option[]; revision: number }>(d, 'Options', args),
    ])
      .then(([r, opts]) => {
        if (!active) return
        if (
          r.row.revision !== row.revision ||
          opts.revision !== row.revision ||
          r.row.seal !== row.seal ||
          r.row.state !== row.state
        )
          throw Error('记录已变化，请返回刷新清单')
        set(r)
        populate(opts.options)
        const stored = r.links[stage]
        choose(opts.options.filter((x) => stored?.refs.some((y) => y.seal === x.seal)).map((x) => x.key))
        write(stored?.note || '')
      })
      .catch((e) => {
        if (active) fail(e.message)
      })
    return () => {
      active = false
    }
  }, [stage, row.id])
  async function commit() {
    wait(true)
    fail('')
    try {
      const resp = await scopeAPI<{ rows: number }>(d, 'Bind', {
        actor: who,
        confirmed,
        selection: selection(batch ? others : [row]),
        stage,
        refs: picked.map((x) => ({ key: x.key, seal: x.seal })),
        note,
      })
      d.refresh('已更新 ' + resp.rows + ' 张报表的' + labels[stage] + '依据')
    } catch (e) {
      fail((e as Error).message)
      wait(false)
    }
  }
  const needNote = picked.some((i) => i.warnings.length) || batch
  const canCommit =
    !!list &&
    !!who.trim() &&
    confirmed &&
    (picked.length ? !needNote || note.trim().length >= 8 : !!old && !!note.trim() && !batch)
  return (
    <Overlay
      title={row.code + ' · ' + row.title}
      size="sr-modal sr-wide"
      onClose={() => {
        if (!busy) d.close()
      }}
      footer={
        <>
          {error && (
            <div role="alert" className="sr-error">
              {error}
            </div>
          )}
          <button className="secondary" disabled={busy} onClick={() => log(!history)}>
            <History size={15} />
            {history ? '返回依据' : '核验记录'}
          </button>
          <button className="secondary" disabled={busy} onClick={d.close}>
            返回清单
          </button>
          {editable && !history && (
            <button className="primary" disabled={!canCommit || busy} onClick={commit}>
              {busy ? <Spinner /> : picked.length ? <Check size={14} /> : <Unlink size={14} />}
              {picked.length ? '保存关联' : '解除关联'}
              {batch ? ' · ' + others.length + ' 张' : ''}
            </button>
          )}
        </>
      }
    >
      <div className="bw sr-editor">
        <div className="sr-line">
          <span className={'sr-tag ' + tint(row.state)}>{row.state}</span>
          <b>
            {row.regime} · {row.unit}
          </b>
          <span>
            {row.owner}　计划 {row.due}
          </span>
          <small>
            报告日 {d.data.date} · 自 V{row.since} 起
          </small>
        </div>
        {row.note && <p>不适用说明　{row.note}</p>}
        {history ? (
          <div className="sr-events">
            {!item?.history.length && <p>尚无事件记录</p>}
            {item?.history.map((h) => (
              <details key={h.digest} className="sr-history">
                <summary>
                  {h.actor} · {h.action}　V{h.version} / R{h.revision}　{formatTime(h.created)}　
                  {h.current ? h.state : '历史口径'}
                </summary>
                <p>{h.note || '未附说明'}</p>
                {Object.entries(h.links).map(([k, l]) => (
                  <div key={k}>
                    <b>
                      {labels[k]} · {l.actor}
                    </b>{' '}
                    {l.note}
                    {l.refs.map((r) => (
                      <div className="sr-history-ref" key={r.seal}>
                        {r.title} · {r.revision}　{r.seal.slice(0, 16)}
                      </div>
                    ))}
                  </div>
                ))}
                <small className="sr-hash">{h.digest}</small>
              </details>
            ))}
          </div>
        ) : (
          <div className="sr-split">
            <nav className="sr-rail">
              {row.stages.map((k) => (
                <button key={k} disabled={busy} aria-pressed={stage === k} onClick={() => select(k)}>
                  {labels[k]}
                  <span className={'sr-tag ' + tint(row.cells[k].state)}>{row.cells[k].state}</span>
                </button>
              ))}
            </nav>
            <div className="sr-config">
              <div className="sr-line">
                <Link2 size={16} />
                <b>
                  {labels[stage]} · 已关联 {cell.amount} 份
                </b>
                {old && <small>经办 {old.actor}</small>}
              </div>
              {cell.problem && (
                <div className="sr-warning">
                  <CircleAlert size={14} />
                  {cell.problem}
                </div>
              )}
              {old && (
                <div className="sr-links">
                  {old.refs.map((x) => (
                    <SourceLine key={x.key} r={x} d={d} />
                  ))}
                  {old.note && <p>{old.note}</p>}
                </div>
              )}
              {!list && !error && <Spinner />}
              {list && editable && (
                <>
                  <div className="sr-line">
                    <Search size={14} />
                    <input
                      aria-label="筛选本期成果"
                      placeholder="按标题、编号或摘要筛选"
                      value={q}
                      onChange={(e) => {
                        filter(e.target.value)
                        move(0)
                      }}
                    />
                    <small>
                      {visible.length} 份候选 · 选中 {picks.length}
                    </small>
                    {list.some((i) => i.sample) && (
                      <label className="bw-check">
                        <input
                          type="checkbox"
                          checked={showAll}
                          onChange={(e) => {
                            reveal(e.target.checked)
                            move(0)
                          }}
                        />
                        显示演练
                      </label>
                    )}
                    {visible.length > 40 && (
                      <>
                        <button className="link" disabled={page <= 0} onClick={() => move((n) => n - 1)}>
                          上一页
                        </button>
                        <button
                          className="link"
                          disabled={(page + 1) * 40 >= visible.length}
                          onClick={() => move((n) => n + 1)}
                        >
                          下一页
                        </button>
                      </>
                    )}
                  </div>
                  {!visible.length && (
                    <p className="sr-notice">
                      没有匹配的本期成果。仅列出本项目、报告日相符的最新版本，演练材料不能作为依据。
                    </p>
                  )}
                  <div className="sr-choices">
                    {visible.slice(page * 40, page * 40 + 40).map((r) => (
                      <article key={r.key} className={picks.includes(r.key) ? 'chosen' : ''}>
                        <input
                          type="checkbox"
                          aria-label={'选择依据 ' + r.title}
                          disabled={r.sample}
                          checked={picks.includes(r.key)}
                          onChange={(e) => {
                            choose(e.target.checked ? [...picks, r.key] : picks.filter((x) => x !== r.key))
                            agree(false)
                          }}
                        />
                        <div>
                          <SourceLine r={r} d={d} />
                          <small>{r.summary}</small>
                          {r.reasons.length > 0 && <p className="sr-positive">{r.reasons.join(' · ')}</p>}
                          {r.blocks.length > 0 && <p className="sr-alert">{r.blocks.join(' · ')}</p>}
                          {r.warnings.length > 0 && <p className="sr-hint">{r.warnings.join(' · ')}</p>}
                        </div>
                      </article>
                    ))}
                  </div>
                  <div className="sr-publish">
                    <label>
                      经办人
                      <input
                        maxLength={40}
                        value={who}
                        disabled={a.team}
                        onChange={(e) => name(e.target.value)}
                      />
                    </label>
                    <label>
                      关联说明{needNote ? ' · 至少 8 字' : ''}
                      <input
                        maxLength={600}
                        value={note}
                        placeholder="适用依据、报告期凭证或解除原因"
                        onChange={(e) => {
                          write(e.target.value)
                          agree(false)
                        }}
                      />
                    </label>
                  </div>
                  {canBatch && (
                    <label className="bw-check">
                      <input
                        type="checkbox"
                        checked={batch}
                        onChange={(e) => {
                          many(e.target.checked)
                          agree(false)
                        }}
                      />
                      同一批依据替换已选 {others.length} 张报表在此环节的关联
                    </label>
                  )}
                  {(!!picks.length || !!old) && (
                    <label className="bw-check">
                      <input type="checkbox" checked={confirmed} onChange={(e) => agree(e.target.checked)} />
                      {picks.length
                        ? '已核实选中依据的适用范围。若有阻断项，处理后需重新关联。'
                        : '确认解除该环节全部关联，原记录保留。'}
                    </label>
                  )}
                </>
              )}
            </div>
          </div>
        )}
      </div>
    </Overlay>
  )
}
