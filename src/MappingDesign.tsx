/** Mapping 字段设计面板。作者：张彦龙 */
import {
  CheckCircle2,
  GitMerge,
  KeyRound,
  PanelRight,
  Plus,
  Search,
  TriangleAlert,
} from 'lucide-react'
import { Empty } from './common'
import { MappingInspect } from './MappingInspect'
import { pairsLabel } from './MappingJoin'
import { mappingDesignOptions } from './mappingDesignFilter'
import type { Book, CanonicalField, Row, Sheet } from './mappingBook'

type Issue = { sheet?: string; rowNo: number; message: string; severity: string; suggestion: string }
type Candidate = { v: string[]; score: number }
type Check = {
  eligible: number[]
  scope?: { terms?: { mapping: number; lane: number; sign: number }[]; sources: { table: string }[] }
}

export function MappingDesign({
  search,
  setSearch,
  filter,
  setFilter,
  table,
  add,
  inspector,
  setInspector,
  canonical,
  check,
  selected,
  setSelection,
  combined,
  setTab,
  eligible,
  src,
  codes,
  book,
  issues,
  candidates,
  model,
  ai,
  edit,
  work,
  setAI,
  guard,
  suggest,
}: {
  search: string
  setSearch: (value: string) => void
  filter: string
  setFilter: (value: string) => void
  table?: Row
  add: () => void
  inspector: boolean
  setInspector: (open: boolean) => void
  canonical: CanonicalField[]
  check?: Check
  selected?: CanonicalField
  setSelection: (n: number) => void
  combined: boolean
  setTab: (tab: string) => void
  eligible: number
  src: Row[]
  codes?: Sheet
  book: Book
  issues?: Issue[]
  candidates: Candidate[]
  model: boolean
  ai?: { index: number; reason: string; model: string }
  edit: (changes: Record<number, { n: number; patch: Record<number, string> }>) => void
  work: (i: number, n?: number) => void
  setAI: (value: { index: number; reason: string; model: string }) => void
  guard: (label: string, fn: () => Promise<void>) => Promise<void>
  suggest: (target: string, options: string[]) => Promise<{ index: number; reason: string; model: string }>
}) {
  const options = mappingDesignOptions(canonical, search, filter, check?.eligible)
  return (
    <div className="mp-design">
      <div className="mp-main">
        <div className="mp-toolbar">
          <div className="mp-search">
            <Search size={15} />
            <input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="查找字段、源表或逻辑"
            />
          </div>
          <select aria-label="映射状态" value={filter} onChange={(e) => setFilter(e.target.value)}>
            {['全部字段', '可执行', '待完善'].map((x) => (
              <option key={x}>{x}</option>
            ))}
          </select>
          <div className="mp-right" />
          <button disabled={!table} className="link" onClick={add}>
            <Plus size={15} />
            新增字段
          </button>
          <button title="切换字段配置" onClick={() => setInspector(!inspector)}>
            <PanelRight size={17} />
          </button>
        </div>
        <div className="mp-results">
          <table>
            <thead>
              <tr>
                <th>行</th>
                <th>目标字段</th>
                <th>数据类型</th>
                <th>加工逻辑</th>
                <th>源字段 / 表</th>
                <th>校验</th>
              </tr>
            </thead>
            <tbody>
              {options.map((c) => {
                const r = c.row,
                  ok = check?.eligible.includes(r.rowNo),
                  terms = check?.scope?.terms?.filter((t) => t.mapping === r.rowNo)
                return (
                  <tr
                    key={c.m.n}
                    className={selected === c ? 'on' : ''}
                    tabIndex={0}
                    onClick={() => {
                      setSelection(c.m.n)
                      setInspector(true)
                    }}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter') {
                        setSelection(c.m.n)
                        setInspector(true)
                      }
                    }}
                  >
                    <td>{r.rowNo}</td>
                    <td>
                      <strong>
                        {r.key === 'Y' && <KeyRound size={12} />}
                        {r.targetName || '未命名字段'}
                        {r.required === 'Y' && <em>*</em>}
                      </strong>
                      <small>{r.targetField || '—'}</small>
                    </td>
                    <td>{r.targetType}</td>
                    <td>
                      <span
                        title={r.rule}
                        className={
                          'mp-type t' +
                          (r.rule === '直取'
                            ? 1
                            : r.rule === '字典转换'
                              ? 2
                              : r.rule === '常量'
                                ? 3
                                : r.rule
                                  ? 4
                                  : 0)
                        }
                      >
                        {r.rule || '待配置'}
                      </span>
                    </td>
                    <td title={r.sourceTable}>
                      {r.rule === '组合取值' ? (
                        <>
                          <button
                            className="link"
                            onClick={() => {
                              setSelection(c.m.n)
                              setTab('组合取数')
                            }}
                          >
                            <GitMerge size={13} />
                            {terms?.length ? terms.length + ' 项组合' : '核对组成'}
                          </button>
                          <small>
                            {terms
                              ?.map(
                                (t, i) =>
                                  (t.sign < 0 ? '− ' : i ? ' + ' : '') +
                                  check?.scope?.sources[t.lane]?.table,
                              )
                              .join('') || '逐项核实来源'}
                          </small>
                        </>
                      ) : (
                        <>
                          <b>{r.sourceField || c.v[6] || '—'}</b>
                          <small>
                            {r.sourceTable && combined
                              ? c.v[2] + ' / ' + r.sourceTable
                              : r.sourceTable || '—'}
                          </small>
                        </>
                      )}
                      {r.relatedTable && (
                        <small className="mj-source" title={pairsLabel([r.joinKey, r.relatedKey])}>
                          ↳ {r.relatedTable} ·{' '}
                          {r.joinKey ? r.joinKey.split(/[,，、]/).length + ' 键' : '沿用'}
                        </small>
                      )}
                    </td>
                    <td>
                      {check ? (
                        ok ? (
                          <CheckCircle2 size={16} color="#0ca77a" />
                        ) : (
                          <TriangleAlert size={16} color="#d98a23" />
                        )
                      ) : (
                        '—'
                      )}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
          {!options.length && <Empty>没有匹配的字段</Empty>}
        </div>
        <div className="mp-foot">
          共 {canonical.length} 个字段 <b>{eligible} 可执行</b>
          <button onClick={() => setFilter('待完善')}>{canonical.length - eligible} 待完善</button>
          <div className="mp-right" />
          <small>* 必填</small>
        </div>
      </div>
      <MappingInspect
        selected={selected}
        inspector={inspector}
        src={src}
        codes={codes}
        book={book}
        combined={combined}
        canonical={canonical}
        issues={issues}
        candidates={candidates}
        model={model}
        ai={ai}
        edit={edit}
        work={work}
        setTab={setTab}
        setSelection={setSelection}
        setInspector={setInspector}
        setAI={setAI}
        guard={guard}
        suggest={suggest}
      />
    </div>
  )
}
