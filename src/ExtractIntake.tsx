import { useState } from 'react'
import { ArrowRight, FileUp, ShieldCheck } from 'lucide-react'
import { batchApi, sameCol, sourceFor, uploadFile, type Material, type Sample, type Source } from './batch'
import { type PlanSource } from './extract'
import { Overlay, Spinner } from './common'

export type Choice = { source: Source; sample?: Sample; columns: Record<string, string> }
type Slot = { name: string; sample: Sample; sha: string }
type Assignment = { slot: Slot; choice: Choice; reason: string }
type Props = {
  project: string
  specs: PlanSource[]
  current: Record<string, Choice>
  add: (...docs: Material[]) => void
  apply: (pairs: Record<string, Choice>) => void
  close: () => void
}
const title = (s: PlanSource) =>
  [s.system, s.physical || s.table, s.physical ? s.table : ''].filter(Boolean).join(' / ')
const caption = ({ sample, name }: Slot) => name + (sample.source.sheet ? ' · ' + sample.source.sheet : '')
const keyOf = ({ sample, sha }: Slot) => JSON.stringify([sha, sample.source.sheet])
function match(spec: PlanSource, sample: Sample) {
  const columns = Object.fromEntries(spec.fields.map((f) => [f, sameCol(f, sample.headers)]))
  return { source: sample.source, sample, columns }
}
function valid(choice: Choice) {
  const names = Object.values(choice.columns)
  return names.every(Boolean) && names.length === new Set(names).size
}
function recommend(specs: PlanSource[], slots: Slot[]) {
  const choices: Record<string, Assignment> = {}
  const possibilities = specs.map((spec) => slots.filter((s) => valid(match(spec, s.sample))))
  // Each suggested pair must be unique in both directions. Even a filename cannot settle conflicting aliases.
  const tagged = specs.map((spec, i) =>
    possibilities[i].filter((slot) => {
      const words = (slot.name.replace(/\.[a-z0-9]+$/i, '') + ' ' + slot.sample.source.sheet)
        .toLowerCase()
        .split(/[^a-z0-9_]+/i)
      return words.includes(spec.table.toLowerCase())
    }),
  )
  for (const [i, spec] of specs.entries()) {
    const picks = tagged[i].length ? tagged : possibilities
    const s = picks[i][0]
    if (!s || picks[i].length !== 1 || picks.filter((items) => items.includes(s)).length !== 1) continue
    if (tagged.some((other, j) => j !== i && other.includes(s))) continue
    choices[spec.key] = {
      slot: s,
      choice: match(spec, s.sample),
      reason: tagged[i].length ? '代号及字段匹配' : '双向唯一列匹配',
    }
  }
  return choices
}
export function ExtractIntake({ project, specs, current, add, apply, close }: Props) {
  const [slots, set] = useState<Slot[]>([])
  const [plan, choose] = useState<Record<string, Assignment>>({})
  const [progress, task] = useState('')
  const [errors, fail] = useState<string[]>([])
  const [ack, check] = useState(false)
  const vacant = specs.filter((s) => !current[s.key].source.id)
  const pairs = Object.entries(plan)
  const seen = pairs.map(([, v]) => keyOf(v.slot))
  const duplicate = seen.length !== new Set(seen).size
  const invalid = pairs.some(([, v]) => !valid(v.choice))
  const confirmed = !!pairs.length && !duplicate && !invalid && ack && !progress
  async function receive(files: File[]) {
    if (!files.length || progress) return
    check(false)
    fail([])
    if (files.length > 24) {
      fail(['每次最多选 24 份文件。'])
      return
    }
    const next = new Map(slots.map((s) => [keyOf(s), s]))
    const notes: string[] = []
    for (const [i, f] of files.entries()) {
      try {
        const tag = i + 1 + ' / ' + files.length + '　' + f.name
        task('登记项目材料　' + tag)
        const doc = await uploadFile(project, f, (n) => task('上传 ' + n + '%　' + tag))
        add(doc)
        const sources = doc.sheets.length
          ? doc.sheets.map((s) => ({ ...sourceFor(doc), sheet: s.name, header: s.header }))
          : [sourceFor(doc)]
        for (const source of sources) {
          if (next.size >= 48) {
            notes.push(f.name + ' 已达 48 张预览上限，其他工作表可单独绑定。')
            break
          }
          if (
            Object.values(current).some((c) => c.source.id === source.id && c.source.sheet === source.sheet)
          ) {
            notes.push(f.name + ' 此来源已被绑定，请单独检查。')
            continue
          }
          try {
            task('核对表头　' + tag + '　' + source.sheet)
            const sample = await batchApi<Sample>(project, 'preview', { source })
            const slot = { name: doc.name, sample, sha: doc.sha }
            if (next.has(keyOf(slot))) notes.push(caption(slot) + ' 内容重复，保留一个候选。')
            else next.set(keyOf(slot), slot)
          } catch (e) {
            notes.push(doc.name + ' ' + source.sheet + ' · ' + (e as Error).message)
          }
        }
      } catch (e) {
        notes.push(f.name + ' · ' + (e as Error).message)
      }
    }
    const available = [...next.values()]
    set(available)
    choose(recommend(vacant, available))
    fail(notes)
    task('')
  }
  return (
    <Overlay
      title="批量识别来源材料"
      onClose={() => {
        if (!progress) close()
      }}
      size="results eg-box ei-box"
      footer={
        <>
          <button className="secondary" disabled={!!progress} onClick={close}>
            返回逐表绑定
          </button>
          <button
            className="primary"
            disabled={!confirmed}
            onClick={() => apply(Object.fromEntries(pairs.map(([k, v]) => [k, v.choice])))}
          >
            采用 {pairs.length} 项绑定
            <ArrowRight size={15} />
          </button>
        </>
      }
    >
      <section className="eg-review">
        <div className="eg-note">
          <div>
            <b>仅填充 {vacant.length} 个空缺来源</b>
            <small>
              选中的文件会立即存入当前项目材料，取消绑定仍保留原件。自动识别只考虑可匹配全部所需列的表。同名表请核对系统和来源代号，存在歧义时手选。
            </small>
          </div>
          <label className="secondary ei-picker">
            <FileUp size={15} />
            {slots.length ? '补充并重新识别' : '选择多份源表'}
            <input
              type="file"
              hidden
              aria-label="批量选择源表"
              disabled={!!progress}
              multiple
              accept=".csv,.tsv,.dat,.txt,.xlsx"
              onChange={(e) => {
                void receive(Array.from(e.target.files || []))
                e.target.value = ''
              }}
            />
          </label>
        </div>
        {progress && (
          <div className="eg-row">
            <Spinner />
            {progress}
          </div>
        )}
        {errors.length > 0 && (
          <div className="bw-error" role="alert">
            {errors.map((s, i) => (
              <div key={i}>{s}</div>
            ))}
          </div>
        )}
        <div className="eg-scroll ei-list">
          <table>
            <thead>
              <tr>
                <th>来源与代号</th>
                <th>原件 / 工作表</th>
                <th>匹配依据</th>
                <th>字段对应</th>
              </tr>
            </thead>
            <tbody>
              {vacant.map((spec) => {
                const v = plan[spec.key]
                const options = slots.filter((s) => valid(match(spec, s.sample)))
                const conflict = v && seen.filter((k) => k === keyOf(v.slot)).length > 1
                return (
                  <tr key={spec.key}>
                    <td>
                      <b>{title(spec)}</b>
                      <small>
                        {spec.role} · {spec.fields.length} 列
                      </small>
                    </td>
                    <td>
                      <select
                        aria-label={'批量绑定 ' + spec.table}
                        disabled={!!progress}
                        value={v ? slots.indexOf(v.slot) : ''}
                        onChange={(e) => {
                          const next = { ...plan }
                          if (!e.target.value) delete next[spec.key]
                          else {
                            const slot = slots[Number(e.target.value)]
                            next[spec.key] = { slot, choice: match(spec, slot.sample), reason: '手动指定' }
                          }
                          choose(next)
                          check(false)
                        }}
                      >
                        <option value="">留待逐表核实</option>
                        {options.map((s) => (
                          <option value={slots.indexOf(s)} key={keyOf(s)}>
                            {caption(s)}
                          </option>
                        ))}
                      </select>
                      {v && (
                        <small>
                          表头第 {v.slot.sample.source.header} 行 · {v.slot.sha.slice(0, 12)}
                        </small>
                      )}
                    </td>
                    <td className={conflict || !v ? 'eg-warn' : ''}>
                      {conflict
                        ? '同一原件已被多路使用'
                        : v?.reason ||
                          (!slots.length
                            ? '待选文件'
                            : options.length
                              ? options.length + ' 份候选 · 待核实'
                              : '无完整匹配')}
                    </td>
                    <td>
                      <details>
                        <summary>{v ? '核实 ' + spec.fields.length + ' 列' : '所需列'}</summary>
                        {spec.fields.map((f) => (
                          <small key={f}>
                            {f} {v && ' ← ' + v.choice.columns[f]}
                          </small>
                        ))}
                      </details>
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
        <small>
          文件名中以短横线分隔的来源代号可帮助定位，例如
          03-CREDIT-贷款.csv。新增文件会重算候选。表头有别名时可返回逐表指定。
        </small>
        <label className="eg-ack">
          <input
            type="checkbox"
            checked={ack}
            disabled={!!progress || !pairs.length || duplicate || invalid}
            onChange={(e) => check(e.target.checked)}
          />
          <ShieldCheck size={15} />
          已逐项核对文件所属系统、原件范围和字段对应
        </label>
      </section>
    </Overlay>
  )
}
