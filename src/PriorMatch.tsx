import { useState } from 'react'
import { BookOpenCheck } from 'lucide-react'
import { Overlay, Spinner } from './common'
import { askInterview } from './interview'
import { badge, type Source, type Scan } from './proposals'
import './prior.css'

export type Tags = { product: string; edition: string; topic: string }
export const blankTags: Tags = { product: '', edition: '', topic: '' }
export type Reference = Tags & {
  token: string
  source: string
  matched: number
  conflicts: number
  confirmed?: boolean
}
type Match = Reference & {
  skipped: Record<string, number>
  matches: {
    field: string
    label: string
    column: string
    options: { source: string; rule: string; count: number }[]
  }[]
}

export function Profile({ value, change }: { value: Tags; change: (tags: Tags) => void }) {
  const field = (key: keyof Tags, title: string, hint: string) => (
    <label>
      {title}
      <input
        maxLength={32}
        value={value[key]}
        onChange={(e) => change({ ...value, [key]: e.target.value })}
        placeholder={hint}
      />
    </label>
  )
  return (
    <div className="pt-grid">
      {field('product', '上游产品代号', '如 COMSTAR')}
      {field('edition', '适用版本', '如 LAB-1')}
      {field('topic', '业务场景代号', '如 BOND')}
    </div>
  )
}

type Args = {
  project: string
  main: Source
  scan: Scan
  prior?: Reference
  save: (v?: Reference) => void
  close: () => void
}

export default function PriorMatch({ project, main, scan, prior, save, close }: Args) {
  const [tags, change] = useState<Tags>(
    prior ? { product: prior.product, edition: prior.edition, topic: prior.topic } : blankTags,
  )
  const [ok, confirm] = useState(false)
  const [result, show] = useState<Match>()
  const [busy, wait] = useState(false),
    [error, fail] = useState('')
  async function check() {
    wait(true)
    show(undefined)
    fail('')
    confirm(false)
    try {
      const data = await askInterview<Match>(project, 'priorMatch', {
        ...tags,
        asset: main.asset,
        source: main.id,
        table: main.table,
        target: scan.target,
        version: scan.version,
        purpose: scan.purpose,
        token: scan.token,
      })
      show(data)
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  function pin(v: Match) {
    save({
      source: v.source,
      token: v.token,
      matched: v.matched,
      conflicts: v.conflicts,
      product: v.product,
      edition: v.edition,
      topic: v.topic,
      confirmed: true,
    })
  }
  return (
    <Overlay
      title="匹配已验收取法"
      size="pt-panel"
      onClose={() => !busy && close()}
      footer={
        <>
          {prior && (
            <button className="link" disabled={busy} onClick={() => save()}>
              取消本表引用
            </button>
          )}
          <button className="secondary" onClick={close} disabled={busy}>
            返回
          </button>
          <button
            className="primary"
            disabled={busy || !result?.matched || !ok}
            onClick={() => result && pin(result)}
          >
            带入初稿候选
          </button>
        </>
      }
    >
      <div className="ed-form">
        <div className="ed-log">
          <strong>{badge(main)}</strong>　字典 V{main.version}
          <p>
            目标　{scan.label} / {scan.table}　工作簿 V{scan.version}
          </p>
        </div>
        <p>
          使用来源项目获准共享的三个代号。系统只在本实例的其他项目中核对主表和目标表、两侧完整主键与字段定义。过滤条件、默认值和客户资料留在原项目。
        </p>
        <fieldset disabled={busy}>
          <Profile
            value={tags}
            change={(t) => {
              change(t)
              show(undefined)
              confirm(false)
              fail('')
            }}
          />
          <div className="pt-actions">
            <small>字典 V{main.version} 是本项目的登记序号。产品版本需向厂商核实。</small>
            <button
              className="secondary"
              disabled={busy || !Object.values(tags).every((v) => v.trim())}
              onClick={check}
            >
              {busy ? <Spinner /> : <BookOpenCheck size={15} />}查找参考
            </button>
          </div>
        </fieldset>
        {error && <p role="alert">{error}</p>}
        {result && (
          <>
            <div className="pt-result">
              <strong>
                匹配 {result.matched} / {scan.targetCount} 个字段
              </strong>
              <span>{result.conflicts} 项历史分歧</span>
            </div>
            {Object.keys(result.skipped).length > 0 && (
              <small>
                已排除　{result.skipped.edition || 0} 份版本不同　{result.skipped.shape || 0} 份表或粒度不同　
                {result.skipped.definition || 0} 处字段定义不同
              </small>
            )}
            {!result.matched ? (
              <p>没有可引用的取法。请核实三个代号、表和列定义，以及来源方是否已完成共享复核。</p>
            ) : (
              <>
                <div className="pt-table">
                  <table>
                    <thead>
                      <tr>
                        <th>本项目目标列</th>
                        <th>本项目来源列</th>
                        <th>原取法</th>
                        <th>项目数</th>
                      </tr>
                    </thead>
                    <tbody>
                      {result.matches.map((m) =>
                        m.options.map((c) => (
                          <tr key={m.field + c.source + c.rule}>
                            <td>
                              {m.label} <small>{m.column}</small>
                            </td>
                            <td>{c.source}</td>
                            <td>{c.rule}</td>
                            <td>
                              {c.count}
                              {m.options.length > 1 && <b>分歧</b>}
                            </td>
                          </tr>
                        )),
                      )}
                    </tbody>
                  </table>
                </div>
                <label className="ed-tick">
                  <input type="checkbox" checked={ok} onChange={(e) => confirm(e.target.checked)} />
                  已核对上游产品、版本和业务范围。历史取法由本项目专家逐项评审，存在分歧时保留全部候选。
                </label>
              </>
            )}
          </>
        )}
      </div>
    </Overlay>
  )
}
