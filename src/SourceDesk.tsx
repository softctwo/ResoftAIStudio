import { useEffect, useRef, useState } from 'react'
import {
  ArrowRight,
  ArrowLeft,
  ChevronLeft,
  ChevronRight,
  Database,
  Download,
  FileSpreadsheet,
  FolderSearch,
  Search,
  Table2,
  RefreshCw,
} from 'lucide-react'
import { useAccess } from './Access'
import { saveBlob } from './domain'
import { Spinner } from './common'
import { askInterview, type Index, type Scene } from './interview'
import {
  optionsFor,
  payload,
  type Match,
  type Impact,
  type Pick,
  type Preview,
  type Suggestions,
  type Target,
  type TableChoice,
} from './sourceDesign'
import { SourceDrafts } from './SourceDrafts'
import { SourceChoice } from './SourceChoice'
import { SourceGrid } from './SourceGrid'
import { SourcePreview } from './SourcePreview'
import './source.css'

type Props = {
  project: string
  version: number
  scene: string
  dirty: boolean
  actor: string
  model: boolean
  archive: () => void
  customer: () => void
  standards: () => void
  reload: (scene: string) => void
  change: (s: string) => void
  link: () => void
  history: () => void
  message: (s: string) => void
}
type Data = { scene: Scene; info: Index }
export default function SourceDesk(props: Props) {
  const { project, version, dirty, archive, customer, standards, reload } = props
  const [info, list] = useState<Index>()
  const [error, fail] = useState('')
  const [refresh, update] = useState(0)
  const access = useAccess()
  useEffect(() => {
    if (!version || dirty) return
    let live = true
    list(undefined)
    fail('')
    askInterview<Index>(project, 'index')
      .then((data) => {
        if (live) list(data)
      })
      .catch((e) => {
        if (live) fail(e.message)
      })
    return () => {
      live = false
    }
  }, [project, version, dirty, refresh])
  const scene = info?.scenes.find((r) => r.id === props.scene) || info?.scenes[0]
  const stale = info && info.version !== version
  if (dirty || !version || error || !scene || !info || !info.assets.length || stale) {
    const needsSave = dirty || !version
    const working = !info && !error && !needsSave
    return (
      <div className="sd-intro">
        {working ? (
          <Spinner />
        ) : (
          <>
            <FolderSearch size={34} />
            <h2>
              {error
                ? '无法载入来源'
                : needsSave
                  ? '先归档目标定义'
                  : stale
                    ? '发现工作簿新版本'
                    : !scene
                      ? '尚无可对源的取数场景'
                      : '先建立客户元数据'}
            </h2>
            <p>
              {error ||
                (needsSave
                  ? '智能对源只读取已保存的工作簿和当前项目的客户字典。'
                  : stale
                    ? '同步后即可读取最新目标定义。'
                    : !scene
                      ? '从标准接口库选择要实施的目标表，或在字段设计页新增取数场景。'
                      : '在项目资产登记当前客户的系统字典，即可按目标字段覆盖情况选择物理源表。')}
            </p>
            <div className="sd-actions">
              {error ? (
                <button className="secondary" onClick={() => update((v) => v + 1)}>
                  重新载入
                </button>
              ) : needsSave ? (
                <>
                  {access.can('mapping') && (
                    <button className="primary" onClick={archive}>
                      归档当前工作簿
                    </button>
                  )}
                  {!dirty && (
                    <button className="secondary" onClick={standards}>
                      选择标准接口
                    </button>
                  )}
                </>
              ) : stale ? (
                <button className="primary" onClick={() => reload(props.scene)}>
                  同步工作簿
                </button>
              ) : !scene ? (
                <button className="primary" onClick={standards}>
                  打开标准接口库
                </button>
              ) : (
                <button className="primary" onClick={customer}>
                  打开客户元数据
                </button>
              )}
            </div>
          </>
        )}
      </div>
    )
  }
  return <SourceBody {...props} key={project + ':' + version + ':' + scene.id} info={info} scene={scene} />
}
type BodyProps = Omit<Props, 'scene'> & Data
function SourceBody({
  info,
  project,
  version,
  scene,
  change,
  actor,
  model,
  reload,
  message,
  customer,
  link,
  history,
}: BodyProps) {
  const access = useAccess()
  const editAllowed = access.can('mapping')
  const [asset, scope] = useState('')
  const [q, search] = useState('')
  const [query, filter] = useState('')
  const [offset, turn] = useState(0)
  const [suggestions, list] = useState<Suggestions>()
  const [table, choose] = useState<TableChoice>()
  const [match, load] = useState<Match>()
  const [picks, select] = useState<Record<string, Pick>>({})
  const [drafts, shelf] = useState(false)
  const [target, edit] = useState<Target>()
  const [impact, preview] = useState<Preview>()
  const [busy, wait] = useState('')
  const [error, fail] = useState('')
  const [tableError, reject] = useState('')
  const root = useRef<HTMLDivElement>(null)
  const [panel, toggle] = useState(() => window.innerWidth > 1050)
  useEffect(() => {
    if (!root.current) return
    let compact: boolean | undefined
    const resize = new ResizeObserver(([entry]) => {
      if (!entry.contentRect.width) return
      const next = entry.contentRect.width <= 820
      if (compact !== next) {
        compact = next
        toggle(!next)
      }
    })
    resize.observe(root.current)
    return () => resize.disconnect()
  }, [])
  const [counter, bump] = useState(0)
  const total = Object.keys(picks).length
  const pending = !!total || !!busy
  useEffect(() => {
    let active = true
    reject('')
    list(undefined)
    askInterview<Suggestions>(project, 'sourceTables', { version, scene: scene.id, asset, offset, q: query })
      .then((data) => {
        if (!active) return
        list(data)
        choose(data.tables[0])
      })
      .catch((e) => {
        if (active) reject(e.message)
      })
    return () => {
      active = false
    }
  }, [project, version, asset, scene.id, offset, query, counter])
  useEffect(() => {
    load(undefined)
    fail('')
    select({})
    if (!table) return
    let active = true
    askInterview<Match>(project, 'sourceFields', {
      version,
      scene: scene.id,
      asset: table.asset,
      table: table.table,
    })
      .then((data) => {
        if (active) load(data)
      })
      .catch((e) => {
        if (active) fail(e.message)
      })
    return () => {
      active = false
    }
  }, [project, version, scene.id, table])
  const submitFilter = (value: string) => {
    if (!pending) {
      choose(undefined)
      turn(0)
      filter(value.trim())
      bump((c) => c + 1)
    }
  }
  async function perform(op: 'sourceReport' | 'sourceImpact') {
    if (!match || busy) return
    wait(op)
    fail('')
    const data = { ...payload(match), choices: optionsFor(picks) }
    try {
      if (op === 'sourceReport') {
        const file = await askInterview<{ encoded: string }>(project, op, data)
        saveBlob(
          new Blob([Uint8Array.from(atob(file.encoded), (c) => c.charCodeAt(0))], {
            type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
          }),
          '内部对源核对表-V' + version + '.xlsx',
        )
      } else preview(await askInterview<Preview>(project, op, data))
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait('')
    }
  }
  function saved(v: number, x: Impact) {
    preview(undefined)
    select({})
    message(
      '已归档 V' +
        v +
        ' · 补录 ' +
        x.rows +
        ' 行 · ' +
        (x.afterInfo.ready ? '可进行联调' : '仍有 ' + x.afterInfo.errors + ' 项阻塞'),
    )
    reload(scene.id)
  }
  return (
    <div className="sd" ref={root}>
      <div className="sd-toolbar">
        <div className="sd-actions">
          <button
            onClick={() => toggle(!panel)}
            className={'sd-side-button ' + (panel ? 'on' : '')}
            title={panel ? '收起来源表' : '展开来源表'}
            aria-label="切换来源表"
          >
            <Database size={16} />
          </button>
          <select
            aria-label="对源场景"
            title={scene.label + ' · ' + scene.name}
            disabled={pending}
            value={scene.id}
            onChange={(e) => change(e.target.value)}
          >
            {info.scenes.map((s) => (
              <option key={s.id} value={s.id}>
                {s.target || s.label} · {s.name || s.id}　{s.gaps} 个缺项
              </option>
            ))}
          </select>
          <span className="sd-total">
            V{version} · {scene.links} 条取数
          </span>
        </div>
        <div className="sd-actions">
          {access.can('internal') && (
            <button
              className="secondary"
              disabled={!!busy || !match}
              onClick={() => void perform('sourceReport')}
            >
              {busy === 'sourceReport' ? <Spinner /> : <Download size={14} />}导出核对表
            </button>
          )}
          {editAllowed && (
            <button
              className="primary"
              disabled={!match || !total || !!busy}
              onClick={() => void perform('sourceImpact')}
            >
              {busy === 'sourceImpact' ? <Spinner /> : <FileSpreadsheet size={15} />}预检选择
              {total ? ' · ' + total : ''}
            </button>
          )}
        </div>
      </div>
      {(error || tableError) && (
        <div className="sd-error" role="alert">
          <span>{error || tableError}</span>
          <button className="link" onClick={() => reload(scene.id)}>
            <RefreshCw size={14} />
            同步最新版本
          </button>
        </div>
      )}
      <div className={'sd-content ' + (panel ? 'with-list' : '')}>
        {panel && (
          <>
            <button className="sd-close-list" aria-label="收起候选面板" onClick={() => toggle(false)} />
            <div className="sd-sources">
              <div className="sd-source-head">
                <h3>
                  <Table2 size={15} />
                  候选源表 <b>{suggestions?.total ?? '—'}</b>
                  <button className="link" disabled={pending} onClick={customer}>
                    字典
                  </button>
                </h3>
                <select
                  aria-label="来源系统"
                  disabled={pending}
                  value={asset}
                  onChange={(e) => {
                    choose(undefined)
                    turn(0)
                    scope(e.target.value)
                  }}
                >
                  <option value="">全部系统 · {info.assets.length}</option>
                  {info.assets.map((a) => (
                    <option value={a.id} key={a.id}>
                      {a.system} V{a.version}
                    </option>
                  ))}
                </select>
                <form
                  className="sd-search"
                  onSubmit={(e) => {
                    e.preventDefault()
                    submitFilter(q)
                  }}
                >
                  <input
                    placeholder="搜索源表"
                    value={q}
                    disabled={pending}
                    onChange={(e) => {
                      search(e.target.value)
                      if (!e.target.value && query) submitFilter('')
                    }}
                  />
                  <button type="submit" disabled={pending} title="查找物理表">
                    <Search size={15} />
                  </button>
                </form>
              </div>
              <div className="sd-sources-scroll" key={offset + '-' + asset + '-' + query}>
                {suggestions ? (
                  suggestions.tables.length ? (
                    suggestions.tables.map((t) => {
                      const on = table?.asset === t.asset && table.table === t.table
                      return (
                        <button
                          key={t.asset + '-' + t.table}
                          disabled={pending && !on}
                          className={on ? 'on' : ''}
                          title={t.system + ' · ' + t.table + ' · ' + t.label}
                          onClick={() => {
                            choose(t)
                            if ((root.current?.clientWidth || 0) <= 820) toggle(false)
                          }}
                        >
                          <strong>{t.table}</strong>
                          <small>
                            {t.system}
                            {t.label ? ' · ' + t.label : ''} · {t.fields} 列
                          </small>
                          <div className="sd-scale">
                            <i style={{ width: (t.matches / Math.max(1, suggestions.gaps)) * 100 + '%' }} />
                          </div>
                          <div className="sd-spread">
                            <span>
                              匹配 {t.matches}/{suggestions.gaps}
                            </span>
                            <span>
                              必填 {t.essential}/{suggestions.required}
                            </span>
                          </div>
                        </button>
                      )
                    })
                  ) : (
                    <p>未找到匹配的物理表</p>
                  )
                ) : (
                  !tableError && <Spinner />
                )}
              </div>
              {!!suggestions && suggestions.total > 60 && (
                <div className="sd-pager">
                  <button
                    aria-label="上一页源表"
                    disabled={pending || offset === 0}
                    onClick={() => {
                      choose(undefined)
                      turn(offset - 60)
                    }}
                  >
                    <ChevronLeft size={15} />
                  </button>
                  {offset / 60 + 1} / {Math.ceil(suggestions.total / 60)}
                  <button
                    aria-label="下一页源表"
                    disabled={pending || offset + 60 >= suggestions.total}
                    onClick={() => {
                      choose(undefined)
                      turn(offset + 60)
                    }}
                  >
                    <ChevronRight size={15} />
                  </button>
                </div>
              )}
              <small className="sd-help">
                {total
                  ? '预检归档或清空选择后可切换来源。'
                  : '按已有来源、必填覆盖与名称匹配排序。匹配数只计待补的映射行。'}
              </small>
            </div>
          </>
        )}
        <div className="sd-main">
          {match ? (
            <SourceGrid
              key={match.token}
              match={match}
              picks={picks}
              set={select}
              edit={edit}
              enabled={editAllowed && !busy}
            />
          ) : (
            <div className="sd-none">
              {error || tableError ? (
                '请核对来源和版本'
              ) : suggestions && !table ? (
                <span>
                  <ArrowLeft size={14} /> 选择物理来源
                </span>
              ) : (
                <Spinner />
              )}
            </div>
          )}
        </div>
      </div>
      <div className="sd-nav">
        <span>
          {scene.target || '未登记物理目标表'} · {scene.label} · 缺来源 {scene.missing} · 缺类型 {scene.types}{' '}
          · 缺规则 {scene.rules}
        </span>
        {match && editAllowed && (
          <button className="link" disabled={!!busy} onClick={() => shelf(true)}>
            对源草稿{match.drafts.length ? ' · ' + match.drafts.length : ''}
          </button>
        )}
        <button className="link" disabled={pending} onClick={history}>
          回填记录
        </button>
        <button className="link" disabled={pending} onClick={link}>
          源表联调
          <ArrowRight size={14} />
        </button>
      </div>
      {match && drafts && (
        <SourceDrafts
          project={project}
          actor={actor}
          match={match}
          picks={picks}
          close={() => shelf(false)}
          complete={(items, added) => {
            if (added) select(added)
            load({ ...match, drafts: items })
            shelf(false)
            message(added ? '已恢复可用选择，请预检后归档' : '本次选择已暂存，可在本场景和源表下恢复')
          }}
        />
      )}
      {match && target && (
        <SourceChoice
          project={project}
          selected={picks[target.id]}
          row={target}
          match={match}
          model={model}
          close={() => edit(undefined)}
          save={(next) => {
            const copy = { ...picks }
            if (next) copy[target.id] = next
            else delete copy[target.id]
            select(copy)
            edit(undefined)
          }}
        />
      )}
      {match && impact && (
        <SourcePreview
          project={project}
          match={match}
          preview={impact}
          choices={optionsFor(picks)}
          actor={actor}
          saved={saved}
          close={() => preview(undefined)}
        />
      )}
    </div>
  )
}
