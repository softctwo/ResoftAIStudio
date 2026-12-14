import { useState, useEffect } from 'react'
import { Check, ArrowLeft, ArrowRight, GitBranch, Search } from 'lucide-react'
import { Overlay, Spinner } from './common'
import { source, type Study, type Proof, type Call } from './deltas'
import { Records } from './MappingEvidence'
import { suggest, type Options, type Trace } from './delta-mapping'

type Props = { x: Study; call: Call; updateProof: (data: Proof) => void }

export default function DeltaMapping(props: Props) {
  const [opened, toggle] = useState(false)
  return (
    <>
      <button
        className="secondary"
        disabled={!!props.x.form.replayRef}
        title={props.x.form.replayRef ? '请先解除回放引用' : undefined}
        onClick={() => toggle(true)}
      >
        <GitBranch size={15} />
        {props.x.form.mappingRef ? '重新反查取数' : '反查 Mapping'}
      </button>
      {opened && <Dialog {...props} close={() => toggle(false)} />}
    </>
  )
}
function Dialog({ x, call, updateProof, close }: Props & { close: () => void }) {
  const existing = x.form.mappingRef
  const [against, compare] = useState(existing?.against || 0)
  const [m, menu] = useState<Options>()
  const [busy, lock] = useState(false)
  const [q, search] = useState('')
  const [error, fail] = useState('')
  const [links, match] = useState<Record<string, string>>({})
  const [preview, show] = useState<Trace>()
  const [basis, write] = useState(existing?.basis || '')
  const [ack, agree] = useState(false)
  const [only, marked] = useState(false)
  const [offset, page] = useState(0)
  const [word, find] = useState('')
  const [sceneQuery, findScene] = useState('')
  const visibleScenes = new Set(
    m?.scenes
      .filter((s) =>
        [s.name, s.table, s.label, s.id].join(' ').toLowerCase().includes(sceneQuery.trim().toLowerCase()),
      )
      .map((s) => s.id),
  )
  const args = { ...source(x), form: x.form }
  const count = Object.keys(links).length
  const fields =
    m?.topics.filter(
      (t) =>
        (!only || links[t.id]) &&
        [t.left, t.right, t.kind].join(' ').toLowerCase().includes(q.trim().toLowerCase()),
    ) || []
  const total = Math.max(1, Math.ceil(fields.length / 8))
  const begin = Math.min(total - 1, offset)
  const selected = m?.scenes.find((s) => s.id === m.scene)
  async function run(fn: () => Promise<void>) {
    if (busy) return
    lock(true)
    fail('')
    try {
      await fn()
    } catch (e) {
      fail((e as Error).message)
    } finally {
      lock(false)
    }
  }
  async function load(version?: number, scene?: string, start = false) {
    const result = await call<Options>('mapIndex', { ...args, version, scene })
    menu(result)
    if (!start && m?.version !== result.version) compare(0)
    page(0)
    search('')
    marked(false)
    find('')
    findScene('')
    match(
      start && existing
        ? Object.fromEntries(existing.links.map((a) => [a.topic, a.target]))
        : suggest(result),
    )
    if (!start) write('')
  }
  useEffect(() => {
    void run(() => load(existing?.version, existing?.scene, true))
  }, [x.facts.stamp])
  const config = {
    version: m?.version,
    ...(against ? { against } : {}),
    scene: m?.scene,
    links: m?.topics.filter((c) => links[c.id]).map((c) => ({ topic: c.id, target: links[c.id] })),
  }
  async function inspect() {
    show(await call<Trace>('mapCheck', { ...args, config }))
    agree(false)
  }
  async function save() {
    const next = await call<Proof>('mapApply', {
      ...args,
      config,
      basis,
      token: preview?.token,
      confirmed: ack,
    })
    updateProof(next)
    close()
  }
  function change(id: string, target: string) {
    const next = { ...links }
    if (target) next[id] = target
    else delete next[id]
    match(next)
    fail('')
  }
  return (
    <Overlay
      size="dl-pop dml-pop"
      title={
        <>
          <GitBranch size={17} />
          {x.facts.run.quality ? '从质量命中反查 Mapping' : '从差异反查 Mapping'}
        </>
      }
      onClose={() => {
        if (!busy) close()
      }}
      footer={
        <>
          {error && (
            <div role="alert" className="dl-risk">
              {error}
            </div>
          )}
          {busy && <Spinner />}
          <small>
            {preview
              ? '仅将依据带入当前调查稿。工作簿和程序保持原样。'
              : m?.scenes.length
                ? '已关联 ' + count + ' / ' + m.limit + ' 列'
                : '查看本项目工作簿'}
          </small>
          <span className="dl-gap" />
          {preview ? (
            <>
              <button
                className="secondary"
                disabled={busy}
                onClick={() => {
                  show(undefined)
                  fail('')
                }}
              >
                <ArrowLeft size={15} />
                上一步
              </button>
              <button
                className="primary"
                disabled={busy || !ack || basis.trim().length < 5}
                onClick={() => void run(save)}
              >
                <Check size={15} />
                带入取数依据
              </button>
            </>
          ) : m?.scenes.length ? (
            <button
              className="primary"
              disabled={!count || busy || count > m.limit}
              onClick={() => void run(inspect)}
            >
              核对取数与访谈
              <ArrowRight size={15} />
            </button>
          ) : (
            <button className="secondary" disabled={busy} onClick={close}>
              返回调查
            </button>
          )}
        </>
      }
    >
      {preview ? (
        <div className="dml-options" key="peek">
          <Records t={preview} />
          <label className="dml-text">
            核对版本与字段对应关系的依据
            <input
              aria-label="取数版本依据"
              placeholder="填写作业批次、发布记录、字段别名或列序依据"
              value={basis}
              onChange={(e) => write(e.target.value)}
              maxLength={300}
            />
          </label>
          <label className="mt-check dml-agree">
            <input type="checkbox" checked={ack} onChange={(e) => agree(e.target.checked)} />
            已逐列核对场景、版本和字段对应。关联仅说明取数约定，实际执行结果需另查日志与凭证。
          </label>
        </div>
      ) : (
        m && (
          <div className="dml-options" key="choose">
            {!m.versions.length ? (
              <div className="dml-empty">
                <b>本项目尚未保存 Mapping</b>
                <p>先在「需求访谈」确认取数并入版，或在「IT-Mapping」保存标准工作簿。现有调查可继续编制。</p>
              </div>
            ) : (
              <>
                {m.scenes.length > 6 && (
                  <div className="dml-title dml-filter">
                    <label className="dl-search">
                      <Search size={14} />
                      <input
                        value={sceneQuery}
                        onChange={(e) => findScene(e.target.value)}
                        placeholder="场景名、表名或编码"
                      />
                    </label>
                    <small>
                      匹配 {visibleScenes.size} / {m.scenes.length} 个场景。下拉框保留当前选择。
                    </small>
                  </div>
                )}
                <div className={'dml-select' + (m.version && m.version < m.latest ? ' dml-pair' : '')}>
                  <label>
                    关联工作簿
                    <select
                      aria-label="关联工作簿"
                      value={m.version}
                      disabled={busy}
                      onChange={(e) => void run(() => load(+e.target.value))}
                    >
                      {m.versions.map((v) => (
                        <option key={v.version} value={v.version}>
                          V{v.version} · {v.name}　{v.note}
                        </option>
                      ))}
                    </select>
                  </label>
                  {m.version && m.version < m.latest ? (
                    <label>
                      对照工作簿
                      <select
                        aria-label="对照工作簿"
                        disabled={busy}
                        value={against}
                        onChange={(e) => {
                          compare(Number(e.target.value))
                          write('')
                        }}
                      >
                        <option value="0">与最新版 V{m.latest} 核对</option>
                        {m.versions
                          .filter((v) => v.version >= m.version!)
                          .map((v) => (
                            <option key={v.version} value={v.version}>
                              {v.version === m.version
                                ? '仅核实关联版 V' + m.version
                                : '指定 V' + v.version + ' · ' + v.name + '　' + v.note}
                            </option>
                          ))}
                      </select>
                    </label>
                  ) : null}
                  {!!m.scenes.length && (
                    <label>
                      取数场景
                      <select
                        aria-label="关联取数场景"
                        value={m.scene}
                        disabled={busy}
                        onChange={(e) => void run(() => load(m.version, e.target.value))}
                      >
                        {m.scenes
                          .filter((s) => s.id === m.scene || visibleScenes.has(s.id))
                          .map((s) => (
                            <option key={s.id} value={s.id}>
                              {s.name} · {s.table} · {x.facts.run.quality ? '命中待核' : '命中差异'} {s.hits}{' '}
                              列
                            </option>
                          ))}
                      </select>
                    </label>
                  )}
                </div>
                {m.incompatible && <div className="dml-alert">{m.incompatible}</div>}
                {selected && (
                  <>
                    <div className="dml-title dml-info">
                      <b>
                        {selected.table} · {selected.label}
                      </b>
                      <span>{selected.size} 个目标字段</span>
                      {selected.omitted > 0 && (
                        <span className="dml-warn">排除 {selected.omitted} 列物理名缺失或标识冲突</span>
                      )}
                      {selected.duplicate > 0 && (
                        <span className="dml-warn">同名 {selected.duplicate} 列，请按行核实</span>
                      )}
                      <span className="dl-gap" />
                      <span>{m.scenes.length} 个场景 · 按本次列与目标物理名匹配度排序</span>
                    </div>
                    <small>
                      仅预选唯一场景内同物理名的待核列。请根据实际作业选择，核实异名、跨场景同名和前后版本。
                      {existing ? '带入后会替换本稿的原关联。' : ''}
                    </small>

                    <div className="dml-title dml-filter">
                      <label className="dl-search">
                        <Search size={14} />
                        <input
                          placeholder="查找报文列"
                          value={q}
                          onChange={(e) => {
                            search(e.target.value)
                            page(0)
                          }}
                        />
                      </label>
                      <label className="dl-search">
                        <Search size={14} />
                        <input
                          placeholder="筛选候选目标"
                          value={word}
                          onChange={(e) => find(e.target.value)}
                        />
                      </label>
                      <label className="mt-check">
                        <input
                          type="checkbox"
                          checked={only}
                          onChange={(e) => {
                            marked(e.target.checked)
                            page(0)
                          }}
                        />
                        只看已关联
                      </label>
                      <span className="dl-gap" />
                      <button
                        className="link"
                        onClick={() => {
                          match({})
                          marked(false)
                          page(0)
                        }}
                        disabled={!count || busy}
                      >
                        清空选择
                      </button>
                      <button className="link" onClick={() => match(suggest(m))} disabled={busy}>
                        恢复推荐
                      </button>
                    </div>
                    <div className="dml-rows">
                      <div className="dml-row dml-head">
                        <span>本次列 / 基准列</span>
                        <span>{x.facts.run.quality ? '待核记录' : '差异记录'}</span>
                        <span>对应目标字段</span>
                        <span>匹配提示</span>
                      </div>
                      {fields.slice(begin * 8, begin * 8 + 8).map((t) => {
                        const hit = m.fit[t.id]
                        const id = links[t.id] || ''
                        const chosen = !!id
                        const options = m.targets.filter(
                          (a) =>
                            a.id === id ||
                            [a.field, a.label].join(' ').toLowerCase().includes(word.trim().toLowerCase()),
                        )
                        const manual = chosen && hit?.target !== id
                        return (
                          <div className={'dml-row' + (chosen ? ' linked' : '')} key={t.id}>
                            <div>
                              <b>{t.left}</b>
                              <small>
                                {t.right} · {t.kind}
                              </small>
                            </div>
                            <span>{t.count ? t.count + ' 笔' : '用于定位'}</span>
                            <select
                              aria-label={'对应目标 ' + t.left}
                              disabled={busy || (!chosen && count >= m.limit)}
                              value={id}
                              onChange={(e) => change(t.id, e.target.value)}
                            >
                              <option value="">{!options.length ? '当前筛选无候选' : '不关联'}</option>
                              {options.map((a) => (
                                <option
                                  key={a.id}
                                  value={a.id}
                                  disabled={id !== a.id && Object.values(links).includes(a.id)}
                                >
                                  {a.field} · {a.label} · 行 {a.line}
                                </option>
                              ))}
                            </select>
                            <span className={manual || hit?.manual || hit?.scenes > 1 ? 'dml-warn' : ''}>
                              {manual
                                ? '人工指定对应关系'
                                : hit?.scenes > 1
                                  ? hit.scenes + ' 个场景同名，请确认'
                                  : hit?.reason || '没有唯一同名字段'}
                            </span>
                          </div>
                        )
                      })}
                      {!fields.length && <p>没有符合筛选条件的报文列。</p>}
                    </div>
                    <div className="dml-title">
                      <small>共 {fields.length} 列</small>
                      <span className="dl-gap" />
                      <button className="link" disabled={begin === 0} onClick={() => page(begin - 1)}>
                        <ArrowLeft size={14} />
                        上一页
                      </button>
                      <small>
                        {begin + 1} / {total}
                      </small>
                      <button className="link" disabled={begin + 1 >= total} onClick={() => page(begin + 1)}>
                        下一页
                        <ArrowRight size={14} />
                      </button>
                    </div>
                  </>
                )}
              </>
            )}
          </div>
        )
      )}
    </Overlay>
  )
}
