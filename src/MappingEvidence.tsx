import { useState } from 'react'
import {
  ArrowLeft,
  ArrowRight,
  BookOpenText,
  CircleCheck,
  FileSearch2,
  GitBranch,
  Link2Off,
  MessagesSquare,
  Route,
} from 'lucide-react'
import { Overlay } from './common'
import { changedLabels, contexts, status, type Trace, type Evidence } from './delta-mapping'
import './delta-mapping.css'

function Record({ v, t }: { v: Evidence; t: Trace }) {
  const a = v.column,
    r = v.mapping,
    d = v.decision,
    reply = v.reply,
    m = t.meeting
  const history = status(v)
  return (
    <>
      <div className="dml-route">
        <div>
          <small>本次 · {a.kind}</small>
          <b>{a.left}</b>
          <span>基准　{a.right}</span>
        </div>
        <ArrowLeft size={15} />
        <div>
          <small>目标字段 · 第 {r.line} 行</small>
          <b>
            {r.table}.{r.field}
          </b>
          <span>
            {r.label}　{r.dataType}
            {r.required ? ' · 必填' : ''}
            {r.key ? ' · 键' : ''}
          </span>
        </div>
        <ArrowLeft size={15} />
        <div>
          <small>字段映射 · 第 {r.row} 行</small>
          <b>{r.rule || '尚未确认'}</b>
          <span>{r.constant || r.dictionary || v.match}</span>
        </div>
        <ArrowLeft size={15} />
        <div>
          <small>{r.system || '物理来源'}</small>
          <b>{r.source || '未指定'}</b>
          <span>
            {r.sourceName}　{r.sourceType}
          </span>
        </div>
      </div>
      <section className="dml-rules">
        <div>
          <small>取数范围</small>
          <span>{t.predicate || '未设置过滤条件'}</span>
        </div>
        {r.constraints && (
          <div>
            <small>分路取数约束</small>
            <span>{r.constraints}</span>
          </div>
        )}
        {r.related && (
          <div>
            <small>关联或备选</small>
            <span>
              {r.relatedSystem || '系统待核'} · {r.related}　{r.join.join(' = ')}
            </span>
          </div>
        )}
        {r.domain && (
          <div>
            <small>目标值域</small>
            <span>{r.domain}</span>
          </div>
        )}
        {r.dictionary && (
          <div>
            <small>代码转换</small>
            <span>
              {r.dictionary} · 共 {r.codeCount} 项{r.codeCount > 10 ? '，前 10 项' : ''}　
              {r.codes.map(([f, u]) => f + ' → ' + u).join('　')}
            </span>
          </div>
        )}
        {r.originalSheet && (
          <div>
            <small>原始底稿</small>
            <span>
              {r.originalSheet}　第 {r.originalRow || '—'} 行
            </span>
          </div>
        )}
        {r.memo && (
          <div>
            <small>取数备注</small>
            <span>{r.memo}</span>
          </div>
        )}
        {v.manual && (
          <div>
            <small>单独确认</small>
            <span>使用 {v.match}，需核实对应关系与列序。</span>
          </div>
        )}
      </section>
      <div className="dml-papers">
        <div>
          <div className="dml-title">
            <MessagesSquare size={16} />
            <b>业务确认依据</b>
            <span className="dl-gap" />
            <span className={history === '引文与定义一致' ? 'dml-ok' : 'dml-warn'}>{history}</span>
          </div>
          {m && d ? (
            <>
              <p>
                {m.title} · {m.day} · V{m.version} 入版
                <br />
                业务确认人 {m.owner}　经办或复核 {m.actor}
              </p>
              {d.quotes.map((q) => (
                <blockquote key={q.index}>
                  <b>P{q.index}</b>
                  {q.text}
                </blockquote>
              ))}
              {!!d.differences.length && (
                <p className="dml-warn">较访谈入版有变化　{d.differences.join('、')}</p>
              )}
              <p>
                {d.action}　{d.note}
              </p>
              <details>
                <summary>访谈上下文及待核事项</summary>
                {Object.entries(m.topics).map(
                  ([k, s]) =>
                    s && (
                      <p key={k}>
                        {contexts[k] || k}　{s}
                      </p>
                    ),
                )}
                {d.risks.length > 0 && <p>访谈时提示　{d.risks.join('、')}</p>}
                <small>版本摘要　{m.digest}</small>
              </details>
            </>
          ) : (
            <p>没有定位到本字段的入版访谈，请核实原始依据。</p>
          )}
          {reply && (
            <details open>
              <summary>
                书面回函 · V{reply.version} · {reply.title}
              </summary>
              <p>
                {reply.owner}　{reply.actor}　{reply.note}
              </p>
              {reply.changed.map((r) => (
                <p key={r.name}>
                  {r.name}　{r.new || '已清除'}
                </p>
              ))}
              <small>历史回填记录　{reply.id}</small>
            </details>
          )}
        </div>
        <div>
          <div className="dml-title">
            <GitBranch size={16} />
            <b>版本核对</b>
            <span className="dl-gap" />
            <span className={v.differences.length ? 'dml-warn' : 'dml-ok'}>
              {v.differences.length ? '定义有变化' : '定义一致'}
            </span>
          </div>
          <p>
            关联 V{t.config.version}　对照 V{t.config.against}
          </p>
          {v.differences.length > 0 && <p className="dml-warn">{v.differences.join('、')}</p>}
          {v.changed.map((c) => (
            <div key={c.field} className="dml-change">
              <small>{changedLabels[c.field] || c.field}</small>
              <span>{c.old || '空'}</span>
              <ArrowRight size={13} />
              <b>{c.new || '空'}</b>
            </div>
          ))}
          <div className="dml-title">
            <Route size={16} />
            <b>建议回访与复验</b>
          </div>
          {v.checks.map((c, i) => (
            <p key={i} className="dml-todo">
              <b>{c.team}</b> {c.step}
            </p>
          ))}
        </div>
      </div>
    </>
  )
}

export function Records({ t }: { t: Trace }) {
  const [i, select] = useState(0)
  const v = t.items[i]
  return (
    <div className="dml-view">
      <div className="dml-title dml-info">
        <BookOpenText size={16} />
        <b>
          V{t.config.version}　{t.scene}
        </b>
        <small>
          {t.owner}　取数场景第 {t.sceneRow} 行
        </small>
        <span className="dl-gap" />
        <span>
          {t.items.length} 列 · 有一致访谈引文 {t.matched} 列
        </span>
        <span className={t.changed ? 'dml-warn' : ''}>
          对照 V{t.config.against} · 变化 {t.changed} 列
        </span>
      </div>
      {t.basis && <p className="dml-basis">版本依据　{t.basis}</p>}
      {!t.ready && (
        <div className="dml-alert">
          该版本有 {t.reasonCount} 个结构预检问题。{t.reason}。请核实实际作业。
        </div>
      )}
      {t.items.length > 1 && (
        <div className="dml-switch">
          {t.items.map(({ column: c, differences }, n) => (
            <button key={c.id} aria-pressed={i === n} onClick={() => select(n)}>
              {c.left}
              {!!differences.length && <span>变更</span>}
            </button>
          ))}
        </div>
      )}
      <Record key={i} t={t} v={v} />
      <details>
        <summary>版本摘要与引用范围</summary>
        <p>
          {t.name} · V{t.config.version}　{t.digest}
        </p>
        <p>
          对照 V{t.config.against}　{t.againstDigest || '非标准表'}
        </p>
        <p>取数定义　{v.mapping.fingerprint}</p>
        <p>
          对应最近一次该场景的已入版访谈。书面回函在本项目前 30
          个最近采纳的问卷版本内，按目标标识找出最近一份。长引文仅摘录前 600 字，原件见需求访谈。
        </p>
      </details>
    </div>
  )
}

export function MappingEvidence({ data, detach }: { data?: Trace; detach?: () => void }) {
  const [opened, toggle] = useState(false)
  const [warn, ask] = useState(false)
  if (!data) return null
  return (
    <section className="dml-saved">
      <div className="dml-title">
        <GitBranch size={16} />
        <b>
          已关联 V{data.config.version} · {data.scene}
        </b>
        <span>{data.items.length} 列</span>
        <span className={data.changed ? 'dml-warn' : ''}>
          对照 V{data.config.against} · {data.changed} 列有变化
        </span>
        <span className="dl-gap" />
        <button className="link" onClick={() => toggle(true)}>
          <FileSearch2 size={14} />
          查看取数依据
        </button>
        {detach && (
          <button className="link" onClick={() => ask(!warn)}>
            <Link2Off size={14} />
            {warn ? '取消' : '解除取数引用'}
          </button>
        )}
      </div>
      {detach && warn && (
        <div className="dml-title">
          <small>仅移除正在编写的版本中的引用，保留历史记录。</small>
          <button className="link" onClick={detach}>
            <CircleCheck size={14} />
            确认解除取数引用
          </button>
        </div>
      )}
      {opened && (
        <Overlay
          title={
            <>
              <BookOpenText size={17} />
              取数依据 · 关联时快照
            </>
          }
          size="dl-pop dml-pop"
          onClose={() => toggle(false)}
          footer={
            <button className="secondary" onClick={() => toggle(false)}>
              返回调查
            </button>
          }
        >
          <Records t={data} />
        </Overlay>
      )}
    </section>
  )
}
