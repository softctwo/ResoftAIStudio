import { useState } from 'react'
import {
  ArrowRight,
  ChevronRight,
  CircleCheck,
  CircleX,
  Download,
  FlaskConical,
  RefreshCcw,
  ShieldCheck,
} from 'lucide-react'
import { useAccess, requireLogin } from './Access'
import { Overlay, Spinner } from './common'
import { api, saveBlob } from './domain'
import './reuse-trial.css'

export type Exercise = { code: string; cause: string; checks: string[]; edition: number }
type Props = { project: string; link?: { id: string; version: number; adopted: boolean; exercise: Exercise } }
type Step = {
  title: string
  topic: string
  code: string
  method: string
  stage: string
  note: string
  inputs: string[]
  ok: boolean
  metrics: { field: string; actual: string; expected: string; ok: boolean }[]
}
type Result = {
  checks: number
  passed: number
  steps: Step[]
  files: { name: string; sha: string; bytes: number }[]
  token: string
  scenario: { title: string; version: number; edition: number; causes: string[]; checks: string[] }
}
const display = (v: string) => (v === 'True' ? '是' : v === 'False' ? '否' : v)
export function ReuseTrial({ project, link }: Props) {
  const session = useAccess()
  const [visible, show] = useState(false)
  const [index, select] = useState(0)
  const [error, warn] = useState('')
  const [result, set] = useState<Result>()
  const [pending, busy] = useState(false)
  if (!session.can('analysis')) return null
  const payload = link
    ? {
        project,
        id: link.id,
        version: link.version,
        edition: link.exercise.edition,
        scope: link.adopted ? 'adopted' : 'latest',
      }
    : { project, scope: 'suite' }
  async function start() {
    warn('')
    show(true)
    busy(true)
    set(undefined)
    try {
      const next = await api<Result>('knowledge', { ...payload, op: 'rehearse' })
      select(
        Math.max(
          0,
          next.steps.findIndex((x) => !x.ok),
        ),
      )
      set(next)
    } catch (e) {
      warn((e as Error).message)
    } finally {
      busy(false)
    }
  }
  async function pack() {
    if (!result) return
    busy(true)
    warn('')
    try {
      const response = await fetch('/api/knowledge', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ...payload, op: 'rehearsalPack', token: result.token }),
      })
      if (response.status === 401) requireLogin()
      if (!response.ok) throw Error((await response.json()).error || '未能导出')
      if (!response.headers.get('Content-Type')?.includes('application/zip')) throw Error('未收到完整回归包')
      saveBlob(await response.blob(), 'RegPilot-Lab-' + result.token.slice(0, 12) + '.zip')
    } catch (e) {
      warn((e as Error).message)
    } finally {
      busy(false)
    }
  }
  const step = result?.steps[index]
  const complete = result?.passed === result?.checks
  const action = (
    <button className="secondary" onClick={start} disabled={pending}>
      <FlaskConical size={15} />
      {link ? '复跑合成用例' : '回归用例库'}
    </button>
  )
  return (
    <>
      {link ? (
        <div className="rx-launch">
          <div>
            <b>{link.exercise.cause}</b>　{link.adopted ? '项目引用版' : '当前版'} V{link.version}
            <small>
              含检出、拦截和复测
              {link.exercise.checks.length ? '，另有 ' + link.exercise.checks.length + ' 个专项检查' : ''}
            </small>
          </div>
          {action}
        </div>
      ) : (
        action
      )}
      {visible && (
        <Overlay
          title="合成回归用例"
          size="rx-pop"
          onClose={() => show(false)}
          footer={
            <>
              {error && (
                <div role="alert" className="form-error">
                  {error}
                </div>
              )}
              <button className="secondary" onClick={start} disabled={pending}>
                <RefreshCcw size={14} />
                重新运行
              </button>
              {session.can('internal') && (
                <button className="primary" disabled={pending || !result} onClick={pack}>
                  <Download size={15} />
                  {pending && result ? '正在复核结果' : '导出用例包'}
                </button>
              )}
            </>
          }
        >
          {!result ? (
            pending ? (
              <Spinner />
            ) : (
              <div className="rx-empty">检查未完成。请核对所选版本后重新运行。</div>
            )
          ) : (
            step && (
              <>
                <div className="rx-head">
                  <div>
                    <h3>
                      {result.scenario.title} <small>V{result.scenario.version}</small>
                    </h3>
                    <span>
                      {result.scenario.causes.length} 类归因　{result.scenario.checks.length} 个专项　
                      {result.steps.length} 个步骤　{result.files.length} 份材料
                    </span>
                  </div>
                  <div className={complete ? '' : 'rx-fail'}>
                    {complete ? <CircleCheck size={22} /> : <CircleX size={22} />}
                    <b>
                      {result.passed} / {result.checks}
                    </b>{' '}
                    项符合
                  </div>
                </div>
                <div className="rx-view">
                  <nav aria-label="用例步骤">
                    {result.steps.map((v, i) => (
                      <div key={i}>
                        {result.steps[i - 1]?.code !== v.code && <strong>{v.topic}</strong>}
                        <button
                          aria-current={i === index ? 'step' : undefined}
                          className={v.ok ? '' : 'rx-fail'}
                          onClick={() => select(i)}
                        >
                          <span>{(i + 1).toString().padStart(2, '0')}</span>
                          {v.title}
                          {i === index ? (
                            <ChevronRight size={15} />
                          ) : v.ok ? (
                            <CircleCheck size={15} />
                          ) : (
                            <CircleX size={15} />
                          )}
                        </button>
                      </div>
                    ))}
                  </nav>
                  <div className="rx-result">
                    <div className="rx-stage">
                      <span>{step.stage}</span>
                      {step.method}
                    </div>
                    <h3>{step.title}</h3>
                    <p>{step.note}</p>
                    <div className="rx-list">
                      <div>
                        <b>核对项</b>
                        <b>预期</b>
                        <b>工作台实测</b>
                        <b>结论</b>
                      </div>
                      {step.metrics.map((v) => (
                        <div key={v.field}>
                          <span>{v.field}</span>
                          <span>{display(v.expected)}</span>
                          <b>{display(v.actual)}</b>
                          <strong className={v.ok ? '' : 'rx-fail'}>{v.ok ? '符合' : '偏离'}</strong>
                        </div>
                      ))}
                    </div>
                    <h4>本组材料 · 截至当前步骤</h4>
                    {step.inputs.map((path) => (
                      <div className="rx-doc" key={path}>
                        <span>{path.split('/').at(-1)}</span>
                        <code title={result.files.find((x) => x.name === path)?.sha}>
                          {result.files.find((x) => x.name === path)?.sha.slice(0, 12)}
                        </code>
                      </div>
                    ))}
                    {index < result.steps.length - 1 && (
                      <button
                        className="link"
                        onClick={() => {
                          select(index + 1)
                          const active = document.querySelector('.rx-view nav button[aria-current]')
                          active?.parentElement?.nextElementSibling?.scrollIntoView({ block: 'nearest' })
                        }}
                      >
                        下一步 <ArrowRight size={14} />
                      </button>
                    )}
                  </div>
                </div>
                <div className="rx-foot">
                  <ShieldCheck size={17} />
                  仅核对本工作台的合成数据结果。未测试客户或其他报送产品，不能替代交付复测、审批或产品验收。
                </div>
              </>
            )
          )}
        </Overlay>
      )}
    </>
  )
}
