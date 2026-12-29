/** Mapping 字段配置面板。作者：张彦龙 */
import { ArrowRight, ChevronRight, GitMerge, Layers, Sparkles, X } from 'lucide-react'
import { MappingJoin } from './MappingJoin'
import { items, operations, type Book, type CanonicalField, type Row, type Sheet } from './mappingBook'
import { mappingAdoptSource, mappingColumnPatch, mappingRuleChoice } from './mappingInspectEdits'

type Issue = { sheet?: string; rowNo: number; message: string; severity: string; suggestion: string }
type Candidate = { v: string[]; score: number }
type Edit = (changes: Record<number, { n: number; patch: Record<number, string> }>) => void

export function MappingInspect({
  selected,
  inspector,
  src,
  codes,
  book,
  combined,
  canonical,
  issues,
  candidates,
  model,
  ai,
  edit,
  work,
  setTab,
  setSelection,
  setInspector,
  setAI,
  guard,
  suggest,
}: {
  selected?: CanonicalField
  inspector: boolean
  src: Row[]
  codes?: Sheet
  book: Book
  combined: boolean
  canonical: CanonicalField[]
  issues?: Issue[]
  candidates: Candidate[]
  model: boolean
  ai?: { index: number; reason: string; model: string }
  edit: Edit
  work: (i: number, n?: number) => void
  setTab: (tab: string) => void
  setSelection: (n: number) => void
  setInspector: (open: boolean) => void
  setAI: (value: { index: number; reason: string; model: string }) => void
  guard: (label: string, fn: () => Promise<void>) => Promise<void>
  suggest: (target: string, options: string[]) => Promise<{ index: number; reason: string; model: string }>
}) {
  if (!selected || !inspector) return null
  const { v, t, m, f, row } = selected
  const change = (col: number, value: string) =>
    edit({
      3: {
        n: m.n,
        patch: mappingColumnPatch(col, value),
      },
    })
  const field = (col: number, value: string) => f && edit({ 1: { n: f.n, patch: { [col]: value } } })
  const input = (label: string, col: number, target = false, opts?: string[]) => {
    const list = 'col' + col + (target ? 't' : 'm')
    return (
      <label key={list}>
        {label}
        <input
          value={(target ? t : v)[col] || ''}
          list={opts ? list : undefined}
          placeholder="待补充"
          onChange={(e) => (target ? field(col, e.target.value) : change(col, e.target.value))}
        />
        {opts && (
          <datalist id={list}>
            {[...new Set(opts)]
              .filter(Boolean)
              .slice(0, 500)
              .map((x) => (
                <option key={x} value={x} />
              ))}
          </datalist>
        )}
      </label>
    )
  }
  return (
    <div className="mp-inspect">
      <div className="mp-subtitle">
        <Layers size={17} />
        字段配置 <span>第 {row.rowNo} 行</span>
        <button title="关闭配置" onClick={() => setInspector(false)}>
          <X size={17} />
        </button>
      </div>
      <div className="mp-fields">
        <div className="mp-pair">
          {input('目标字段', 2, true)}
          {input('中文名', 3, true)}
        </div>
        <div className="mp-pair">
          {input('目标类型', 4, true)}
          <label>
            必填
            <select value={t[6]} onChange={(e) => field(6, e.target.value)}>
              <option value="">未定</option>
              <option value="Y">是</option>
              <option value="N">否</option>
              <option value="C">条件必填</option>
            </select>
          </label>
        </div>
        <div className="mp-pair">
          {input(
            '源系统',
            2,
            false,
            src.map((r) => r.v[0]),
          )}
          {input(
            '源表',
            3,
            false,
            src.filter((r) => r.v[0] === v[2]).map((r) => r.v[1]),
          )}
        </div>
        {input(
          '源字段',
          4,
          false,
          src.filter((r) => r.v[1] === v[3] && (!v[2] || r.v[0] === v[2])).map((r) => r.v[2]),
        )}
        <label>
          加工逻辑
          <select
            aria-label="规则类型"
            value={mappingRuleChoice(v[5], operations)}
            onChange={(e) => change(5, e.target.value)}
          >
            <option value="">自定义 / 待确认</option>
            {operations.map((o) => (
              <option key={o}>{o}</option>
            ))}
          </select>
        </label>
        {!operations.includes(v[5]) && (
          <textarea
            aria-label="加工逻辑原文"
            rows={4}
            value={v[5]}
            onChange={(e) => change(5, e.target.value)}
          />
        )}
        {['常量', '字典转换'].includes(v[5])
          ? input(v[5] === '常量' ? '常量值' : '字典默认值', 6)
          : (v[6] ||
              (t[5] !== 'Y' &&
                operations.includes(v[5]) &&
                !['当期日期', '优先级', '置空', '组合取值'].includes(v[5]))) && (
              <details className="mj-default" open={!!v[6]}>
                <summary>空值处理{v[6] ? ' · 已填写默认值' : ' · 保留 NULL'}</summary>
                {input('默认值（输出口径）', 6)}
                <small>仅当源值为 NULL 时补入，需保留业务依据。错误的日期和金额仍会拦截。</small>
              </details>
            )}
        {v[5] === '字典转换' && (
          <>
            {input(
              '字典 ID',
              7,
              false,
              items(codes).map((r) => r.v[0]),
            )}
            <button className="link" onClick={() => work(5)}>
              查看码值转换 <ChevronRight size={14} />
            </button>
          </>
        )}
        {combined ? (
          <button className="link" onClick={() => setTab('组合取数')}>
            <GitMerge size={14} />
            组合取数与关联键
          </button>
        ) : (
          <MappingJoin
            key={m.n}
            row={m}
            inputs={src}
            rows={canonical.map((c) => c.m)}
            patch={(patch) => edit({ 3: { n: m.n, patch } })}
            focus={setSelection}
          />
        )}
        <label>
          访谈纪要
          <textarea
            rows={2}
            value={v[12]}
            onChange={(e) => change(12, e.target.value)}
            placeholder="记录业务口径或待确认事项"
          />
        </label>
        {issues?.map((i, n) => (
          <div key={n} className="mp-issue">
            {i.message} · {i.suggestion}
          </div>
        ))}
        {v[5] !== '组合取值' && (
          <div className="mp-assist">
            <strong>
              <Sparkles size={15} /> 取数建议
            </strong>
            {candidates.length ? (
              <>
                {model && (
                  <button
                    className="link"
                    onClick={() =>
                      void guard('分析源字段', async () => {
                        const r = await suggest(
                          t.slice(2, 5).join(' '),
                          candidates.map((c) => c.v.slice(0, 5).join(' ')),
                        )
                        setAI(r)
                      })
                    }
                  >
                    本地模型复核
                  </button>
                )}
                {ai && (
                  <p>
                    {ai.model} · {ai.reason}
                  </p>
                )}
                {candidates.map(({ v: s }, i) => (
                  <button
                    key={i}
                    title="采用来源"
                    onClick={() => edit({ 3: { n: m.n, patch: mappingAdoptSource(s, v[5]) } })}
                  >
                    {ai?.index === i ? '推荐 · ' : ''}
                    {s[0]} / {s[1]}.{s[2]} <ArrowRight size={13} />
                  </button>
                ))}
              </>
            ) : (
              <small>未找到同名字段，请维护源字段目录。</small>
            )}
          </div>
        )}
        {v[13] && book.sheets.some((s) => s.name === v[13]) && (
          <button
            className="link"
            onClick={() =>
              work(
                book.sheets.findIndex((s) => s.name === v[13]),
                +v[14],
              )
            }
          >
            定位访谈原表 · 第 {v[14]} 行
          </button>
        )}
      </div>
    </div>
  )
}
