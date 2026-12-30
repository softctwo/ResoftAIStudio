import { useEffect, useState } from 'react'
import {
  Boxes,
  ChevronLeft,
  ChevronRight,
  Download,
  ExternalLink,
  FlaskConical,
  Layers,
  Monitor,
  Plus,
  RefreshCw,
  RotateCcw,
  Search,
  Server,
  ShieldCheck,
} from 'lucide-react'
import { api, formatTime } from './domain'
import { useAccess } from './Access'
import { Overlay, Spinner } from './common'
import { ReleasePlan } from './ReleasePlan'
import { ReleaseDetail } from './ReleaseDetail'
import { PackageRelease } from './PackageRelease'
import {
  exportRelease,
  releaseApi,
  stage,
  styleFor,
  type ReleaseIndex,
  type Props,
  type Env,
  type Start,
} from './release'
import './release.css'

export default function ReleaseDesk(props: Props) {
  const { project, actor, focus, changed } = props
  const access = useAccess(),
    can = access.can('deploy')
  const [env, inventory] = useState<Env>()
  const [data, show] = useState<ReleaseIndex>()
  const [shown, stamp] = useState('')
  const [active, inspect] = useState(focus || '')
  const [start, wizard] = useState<Start>()
  const [tick, set] = useState(0)
  const [seen, mark] = useState(0)
  const [state, status] = useState('')
  const [mode, choose] = useState('')
  const [offset, page] = useState(0)
  const [q, search] = useState('')
  const [error, fail] = useState('')
  const [current, preview] = useState<{ html: string; version: string }>()
  const [busy, wait] = useState('')
  const selection = JSON.stringify([project, offset, q, state, mode])
  const reload = () => set((i) => i + 1)
  const reset = () => {
    page(0)
    search('')
    choose('')
    status('')
  }
  const started = (id: string) => {
    wizard(undefined)
    inspect(id)
    reset()
    reload()
    changed()
  }
  useEffect(() => {
    let active = true
    let timer: ReturnType<typeof setTimeout>
    async function get() {
      try {
        const [info, r] = await Promise.all([
          api<Env>('inventory?project=' + encodeURIComponent(project)),
          releaseApi<ReleaseIndex>(project, 'index', { offset, q, state, mode }),
        ])
        if (!active) return
        inventory(info)
        show(r)
        stamp(selection)
        mark((n) => n + 1)
        fail('')
        if (r.stats.busy || r.stats.waiting) timer = setTimeout(get, r.stats.busy ? 1200 : 25000)
      } catch (e) {
        if (active) fail((e as Error).message)
      }
    }
    timer = setTimeout(get, q ? 200 : 0)
    return () => {
      active = false
      clearTimeout(timer)
    }
  }, [project, offset, q, state, mode, tick])
  async function view(op: string) {
    wait(op)
    fail('')
    try {
      if (op === 'kit') await exportRelease(project, 'kit')
      else
        preview(
          await api<{ html: string; version: string }>('preview?project=' + encodeURIComponent(project)),
        )
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait('')
    }
  }
  const launch = (v: Start) => {
    if (v.mode === 'ssh' && !env?.remote.some((x) => x.alias === v.target)) {
      inspect('')
      fail('该环境未登记或授权已变化，请重新核对服务端清单')
    } else {
      inspect('')
      wizard(v)
    }
  }
  const local = env?.local
  return (
    <div className="rl rl-desk rl-stack">
      <div className="rp-title">
        <h1>应用部署</h1>
        <div className="rl-buttons">
          <button className="secondary" onClick={reload} aria-label="刷新环境清单">
            <RefreshCw size={15} />
          </button>
          {can && (
            <>
              <button className="secondary" disabled={!!busy} onClick={() => view('kit')}>
                {busy === 'kit' ? <Spinner /> : <Download size={15} />}接入包
              </button>
              <button className="secondary" onClick={() => launch({ mode: 'drill' })}>
                <FlaskConical size={15} />
                离线演练
              </button>
              <button className="primary" onClick={() => launch({ mode: 'local' })}>
                <Plus size={16} />
                发布本地应用
              </button>
            </>
          )}
        </div>
      </div>
      <p className="rl-note" role="status">
        G01 演示应用只用于本地沙箱试算和回滚演练，不能代替跨表勾稽，也不能作为 G01 一致性已核对的依据。
      </p>
      {error && (
        <div role="alert" className="form-error">
          {error}
        </div>
      )}
      {data?.stats.uncertain ? (
        <button
          className="rl-note warn rl-line"
          onClick={() => {
            reset()
            status('uncertain')
          }}
        >
          <strong>{data.stats.uncertain} 次远程变更尚待核实，请在同环境再次操作前确认服务状态。</strong>
          <ChevronRight size={16} />
        </button>
      ) : null}
      {!env || !data ? (
        !error && <Spinner />
      ) : (
        <>
          <div className="rl-envs">
            <section className="card">
              <div className="rl-line">
                <h2>
                  <Monitor size={19} />
                  本地沙箱
                </h2>
                <span className={'rl-state ' + (local?.error ? 'risk' : local?.current ? 'good' : '')}>
                  {local?.error ? '校验异常' : local?.current ? '文件校验通过' : '未发布'}
                </span>
              </div>
              <div className="rl-build">
                <div className="rl-logo">
                  <Boxes size={22} />
                </div>
                <div>
                  <b>G01 演示应用</b>
                  <small>
                    {local?.current
                      ? '活动版本 ' + local.current + '　·　上版 ' + (local.previous || '无')
                      : '本地沙箱演示　·　仅当前项目可用'}
                  </small>
                </div>
              </div>
              {local?.error && <p className="form-error">{local.error}</p>}
              <p className="rl-note">
                G01 演示应用只演示试算平衡和发布回滚。试算平衡不代表 G01 与总账、EAST 或 1104 已经勾稽。
              </p>
              <div className="rl-buttons">
                {local?.current ? (
                  <>
                    <button className="secondary" disabled={!!busy} onClick={() => view('preview')}>
                      <ExternalLink size={15} />
                      打开应用
                    </button>
                    {can && local.previous && (
                      <button className="secondary" onClick={() => launch({ mode: 'local', action: '回滚' })}>
                        <RotateCcw size={15} />
                        回滚至 {local.previous}
                      </button>
                    )}
                  </>
                ) : (
                  <small>发布后可验证报表平衡关系和版本回滚。</small>
                )}
              </div>
            </section>
            <section className="card">
              <div className="rl-line">
                <h2>
                  <Server size={19} />
                  SSH 远程环境
                </h2>
                <span className="rl-state">{env.remote.length} 个已登记</span>
              </div>
              {env.error && <div className="form-error">{env.error}</div>}
              {!env.remote.length ? (
                <div className="rl-empty-env">
                  <b>本项目暂无受信任目标</b>
                  <p>管理员可下载接入包，按项目编号登记目标、制品和主机指纹。完成登记后刷新环境清单。</p>
                  <small>
                    <ShieldCheck size={15} />
                    预检不联网　·　人工确认后才连接目标
                  </small>
                </div>
              ) : (
                <div className="rl-remotes">
                  {env.remote.map((v) => {
                    const last = data.last.find((r) => r.target === v.alias)
                    return (
                      <div key={v.alias} className="rl-line">
                        <div>
                          <b>
                            {v.alias}　
                            <small>
                              {v.versions.length} 个制品 {v.requireProof ? '· 需测试依据' : ''}
                            </small>
                          </b>
                          <small>
                            {last
                              ? '末次记录 ' +
                                last.version +
                                ' · ' +
                                (last.resolution ? '已人工核实' : data.labels[last.state]) +
                                ' · ' +
                                formatTime(last.updated)
                              : '暂无远程变更回执'}
                          </small>
                        </div>
                        {can && (
                          <button
                            className="secondary"
                            onClick={() => launch({ mode: 'ssh', target: v.alias })}
                          >
                            发起预检
                            <ChevronRight size={15} />
                          </button>
                        )}
                      </div>
                    )
                  })}
                  <small>仅显示沙箱留存的回执，未查询实时运行状态。</small>
                </div>
              )}
            </section>
          </div>
          <PackageRelease
            project={project}
            actor={actor}
            reload={reload}
            launch={(action, version) => launch({ mode: 'package', action, target: version })}
            tick={tick + seen}
          />
          <section className="card rl-records">
            <div className="rl-line">
              <h2>
                <Layers size={18} />
                发布记录 <small>{data.stats.total}</small>
              </h2>
              <div className="rl-buttons">
                <button
                  className={'rl-state ' + (data.stats.waiting ? 'attention' : '')}
                  onClick={() => {
                    reset()
                    status('waiting')
                  }}
                >
                  待审批 {data.stats.waiting}
                </button>
                <button
                  className="rl-state good"
                  onClick={() => {
                    reset()
                    status('released')
                  }}
                >
                  健康回执 {data.stats.healthy}
                </button>
              </div>
            </div>
            <div className="rl-filter">
              <div className="rl-buttons">
                {[['', '全部'], ...Object.entries(stage)].map(([k, v]) => (
                  <button
                    key={k}
                    onClick={() => {
                      choose(k)
                      status('')
                      page(0)
                    }}
                    className={mode === k ? 'active' : ''}
                  >
                    {v}
                  </button>
                ))}
              </div>
              <div className="rl-buttons">
                <select
                  aria-label="筛选发布状态"
                  value={state}
                  onChange={(e) => {
                    status(e.target.value)
                    page(0)
                  }}
                >
                  <option value="">全部状态</option>
                  {Object.entries(data.labels).map(([k, v]) => (
                    <option key={k} value={k}>
                      {v}
                    </option>
                  ))}
                </select>
                <label className="rl-search">
                  <Search size={15} />
                  <input
                    placeholder="环境、版本或变更编号"
                    value={q}
                    onChange={(e) => {
                      search(e.target.value)
                      page(0)
                    }}
                  />
                </label>
              </div>
            </div>
            {shown !== selection ? (
              <Spinner />
            ) : data.items.length ? (
              <div className="rl-scroll">
                <table>
                  <thead>
                    <tr>
                      {['环境 / 编号', '版本', '操作', '经办人', '审批人', '更新时间', '状态', ''].map(
                        (k) => (
                          <th key={k}>{k}</th>
                        ),
                      )}
                    </tr>
                  </thead>
                  <tbody>
                    {data.items.map((r) => (
                      <tr key={r.id}>
                        <td>
                          <button className="rl-ref" onClick={() => inspect(r.id)}>
                            {r.mode === 'ssh' || r.mode === 'package' ? r.target + ' / ' + r.version : stage[r.mode]}
                          </button>
                          <small>{r.change || r.id.slice(0, 8).toUpperCase()}</small>
                        </td>
                        <td>{r.version}</td>
                        <td>{r.action}</td>
                        <td>{r.actor}</td>
                        <td>{r.reviewer || '—'}</td>
                        <td>{formatTime(r.updated)}</td>
                        <td>
                          <span className={'rl-state ' + styleFor(r.state)}>
                            {r.resolution ? '已人工核实' : r.label}
                          </span>
                        </td>
                        <td>
                          <button className="link" onClick={() => inspect(r.id)}>
                            查看记录
                            <ChevronRight size={14} />
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <div className="rl-none">
                <Layers size={30} />
                <b>{data.stats.total ? '没有符合条件的发布记录' : '还没有发布记录'}</b>
                {data.stats.total ? (
                  <button className="link" onClick={reset}>
                    清空筛选
                  </button>
                ) : (
                  <p>可以先运行离线演练，检验版本切换和回退。</p>
                )}
              </div>
            )}
            {shown === selection && !!data.total && (
              <div className="rl-line rl-foot">
                <small>
                  共 {data.total} 条记录　·　预检有效期 30 分钟　·　同环境变更确认后，其他待审批预检失效。
                </small>
                {data.total > 30 && (
                  <div className="rl-buttons">
                    <button aria-label="上一页" disabled={!offset} onClick={() => page(offset - 30)}>
                      <ChevronLeft size={14} />
                    </button>
                    {offset / 30 + 1}/{Math.ceil(data.total / 30)}
                    <button
                      aria-label="下一页"
                      disabled={offset + 30 >= data.total}
                      onClick={() => page(offset + 30)}
                    >
                      <ChevronRight size={14} />
                    </button>
                  </div>
                )}
              </div>
            )}
          </section>
          {start && (
            <ReleasePlan
              env={env}
              start={start}
              project={project}
              actor={actor}
              close={() => wizard(undefined)}
              done={started}
            />
          )}
          {active && (
            <ReleaseDetail
              {...props}
              key={active}
              focus={active}
              start={launch}
              close={() => {
                inspect('')
                reload()
                changed()
              }}
              changed={() => {
                reload()
                changed()
              }}
              visit={(kind, id) => {
                inspect('')
                props.visit(kind, id)
              }}
            />
          )}
          {current && (
            <Overlay
              title={'G01 演示应用 · ' + current.version}
              onClose={() => preview(undefined)}
              size="rl-plan"
            >
              <div className="preview">
                <iframe title="G01 演示应用" sandbox="allow-scripts" srcDoc={current.html} />
              </div>
            </Overlay>
          )}
        </>
      )}
    </div>
  )
}
