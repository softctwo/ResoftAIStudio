import { useEffect, useState, useRef } from 'react'
import { createPortal } from 'react-dom'
import { ArrowLeft, ArrowUpRight, Download, GitCompareArrows } from 'lucide-react'
import { useAccess } from './Access'
import { formatTime } from './domain'
import { count, label } from './batch'
import { Overlay, Spinner } from './common'
import { downloadQa, qa, type Detail, type QualityProps, type TwinDraft } from './quality'
import { QualityTwinResult, blank, type Query, type Review } from './QualityTwinResult'
import './quality-twins.css'

type Peer = {
  id: string
  revision: number
  created: number
  name: string
  rows: number
  issues: number
  matched: number
  hold: string
}
type Choices = { side: 'left' | 'right'; choices: Peer[] }
type Props = Pick<QualityProps, 'project' | 'showWire' | 'showRulebook' | 'investigate'> & {
  run: Detail
  start: (v: { twin: TwinDraft }) => void
  choose: (id: string) => void
}

export function QualityTwins(props: Props) {
  const [visible, show] = useState(false)
  return (
    <>
      <button className="secondary" onClick={() => show(true)}>
        <GitCompareArrows size={16} />
        双侧命中核对
      </button>
      {visible &&
        createPortal(<ReviewDesk {...props} close={() => show(false)} key={props.run.id} />, document.body)}
    </>
  )
}

function ReviewDesk({
  project,
  run,
  start,
  choose,
  showWire,
  showRulebook,
  investigate,
  close,
}: Props & { close: () => void }) {
  const { can } = useAccess()
  const [list, setList] = useState<Choices>()
  const [value, set] = useState<Review>()
  const [holds, block] = useState<{ id: string; why: string }[]>([])
  const live = useRef(true)
  useEffect(() => {
    live.current = true
    return () => {
      live.current = false
    }
  }, [])
  const [busy, wait] = useState(false)
  const [error, fail] = useState('')
  const [confirm, prompt] = useState(false)
  const wire = run.config.wire!
  const visit = (id: string) => {
    close()
    choose(id)
  }
  const peer = value && (run.id === value.left.id ? value.right.id : value.left.id)
  const request = async (action: () => Promise<void>) => {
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
  const refresh = () =>
    request(async () => {
      set(undefined)
      setList(await qa<Choices>(project, 'twinChoices', { id: run.id }))
    })
  const load = (id: string, query: Query = blank, page = 1) =>
    request(async () => {
      set(
        await qa<Review>(project, 'twinReview', {
          id: run.id,
          peer: id,
          ...query,
          page,
          token: value?.token,
        }),
      )
    })
  const send = () =>
    request(async () => {
      if (!value || !peer) return
      await downloadQa(project, 'twinFile', run.id, false, { peer, token: value.token, ...value.filters })
      prompt(false)
    })
  const build = () =>
    request(async () => {
      block([])
      const draft = await qa<TwinDraft & { holds: { id: string; why: string }[] }>(project, 'twinDraft', {
        id: run.id,
      })
      if (!live.current) return
      if (draft.holds.length) {
        block(draft.holds)
        return
      }
      close()
      start({ twin: draft })
    })
  const linked = run.config.mirror
  useLoad(project, run.id, setList, fail, wait, linked?.run === wire.run ? linked.id : undefined, set)
  return (
    <Overlay
      size="qa qt-pop"
      title="双侧命中核对"
      onClose={close}
      footer={
        <>
          {value && (
            <button className="link" onClick={refresh} disabled={busy}>
              <ArrowLeft size={15} />
              重选轮次
            </button>
          )}
          {busy && <Spinner />}
          {error && <span role="alert">{error}</span>}
          {showWire && (
            <button
              type="button"
              className="link"
              onClick={() => {
                close()
                showWire(wire.run)
              }}
            >
              原核对批次 <ArrowUpRight size={14} />
            </button>
          )}
          <button className="secondary" onClick={close}>
            返回测试
          </button>
          {value && can('internal') && (
            <button className="primary" onClick={() => prompt(true)} disabled={busy}>
              <Download size={15} />
              导出核对底稿
            </button>
          )}
        </>
      }
    >
      <div className="qa-stack">
        <div className="qa-bar">
          <b>
            {wire.name} · V{wire.revision} · {wire.date}
          </b>
          <small>
            {wire.scheme}　{run.config.demo ? '演练材料' : '项目材料'}
          </small>
        </div>
        {!value ? (
          <>
            <div className="qa-note">
              已选{label(wire.side)}测试　{run.config.plan.name} · R{run.revision}　{run.file}
              <p>
                按该批次锁定的报文业务键配对。只纳入两份测试中编号、字段对应、条件及检查口径均一致的规则。
              </p>
            </div>
            {list && (
              <>
                <div className="qa-bar">
                  <h3>
                    选择{label(list.side)}测试 · {list.choices.length} 份
                  </h3>
                  <button className="link" disabled={busy} onClick={refresh}>
                    刷新轮次
                  </button>
                </div>
                {can('batch') ? (
                  <div className="qt-choice">
                    <div>
                      <b>沿用全部 {run.config.plan.rules.length} 条规则</b>
                      <p>
                        {list.choices.some((v) => !v.hold)
                          ? '已有可核对轮次。另行送测会创建一份独立测试。'
                          : '生成计划可先看列对应和送测原值，确认后才执行。'}
                      </p>
                    </div>
                    <button
                      className={list.choices.length ? 'secondary' : 'primary'}
                      disabled={busy}
                      onClick={build}
                    >
                      生成{label(list.side)}测试计划
                    </button>
                  </div>
                ) : (
                  !list.choices.length && <p>对侧还没有已完成的测试，请联系负责送测的同事。</p>
                )}
                {holds.length > 0 && (
                  <div className="qa-warn" role="status">
                    <b>不能完整沿用本轮计划，未创建测试</b>
                    {holds.map((h, i) => (
                      <p key={i}>
                        {h.id}　{h.why}
                      </p>
                    ))}
                    <p>请核实原报文列对应、单位或版本。需要更换规则时，请另建独立测试。</p>
                  </div>
                )}
                {list.choices.map((p) => (
                  <div className="qt-choice" key={p.id}>
                    <div>
                      <b>
                        {p.name} · R{p.revision}
                      </b>
                      <p>
                        {formatTime(p.created)} · {p.id.slice(0, 8)}　{count(p.rows)} 行参检　
                        {count(p.issues)} 项命中
                      </p>
                      {p.hold ? <p className="qt-hit">{p.hold}</p> : <span>{p.matched} 条同口径规则</span>}
                    </div>
                    <div className="qa-line">
                      <button className="link" onClick={() => visit(p.id)}>
                        打开测试
                      </button>
                      <button className="primary" disabled={!!p.hold || busy} onClick={() => load(p.id)}>
                        核对两侧
                      </button>
                    </div>
                  </div>
                ))}
              </>
            )}
            {!list && !busy && (
              <button disabled={busy} className="secondary" onClick={refresh}>
                重新加载
              </button>
            )}
          </>
        ) : (
          <QualityTwinResult
            project={project}
            value={value}
            investigate={
              investigate
                ? (origin) => {
                    close()
                    investigate(origin)
                  }
                : undefined
            }
            write={can('issue') && can('analysis')}
            pending={busy}
            load={(query, page) => load(peer!, query, page)}
            visit={visit}
            basis={
              showRulebook
                ? (id) => {
                    close()
                    showRulebook(id)
                  }
                : undefined
            }
          />
        )}
      </div>
      {confirm && value && (
        <Overlay
          size="qa qt-pop qt-export"
          title="导出双侧命中核对"
          onClose={() => prompt(false)}
          footer={
            <>
              <button className="secondary" onClick={() => prompt(false)}>
                取消
              </button>
              <button className="primary" disabled={busy} onClick={send}>
                确认内部导出
              </button>
            </>
          }
        >
          <div className="qa-stack">
            <b>全量统计和当前筛选的 {count(value.rows.total)} 项明细</b>
            <p>文件包含业务键、两侧原值、规则内容及原件信息。仅用于项目内部核查，请确认保管和访问范围。</p>
            {error && <span role="alert">{error}</span>}
          </div>
        </Overlay>
      )}
    </Overlay>
  )
}

function useLoad(
  project: string,
  id: string,
  set: (v: Choices) => void,
  fail: (v: string) => void,
  wait: (v: boolean) => void,
  linked: string | undefined,
  view: (v: Review) => void,
) {
  useEffect(() => {
    let stopped = false
    wait(true)
    qa<Choices>(project, 'twinChoices', { id })
      .then(async (v) => {
        if (stopped) return
        set(v)
        if (linked && v.choices.some((p) => p.id === linked && !p.hold)) {
          const data = await qa<Review>(project, 'twinReview', { id, peer: linked })
          if (!stopped) view(data)
        }
      })
      .catch((e) => {
        if (!stopped) fail(e.message)
      })
      .finally(() => {
        if (!stopped) wait(false)
      })
    return () => {
      stopped = true
    }
  }, [project, id, set, fail, wait, linked, view])
}
