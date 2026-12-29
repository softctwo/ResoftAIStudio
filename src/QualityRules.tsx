import { compound } from './trigger-fields'
import { bound } from './rule-order'
import { BoundField } from './BoundField'
import { TriggerEditor } from './TriggerEditor'
import { useEffect, useState, useRef } from 'react'
import {
  Check,
  Plus,
  FileInput,
  FileSpreadsheet,
  Trash2,
  WandSparkles,
  Search,
  ListChecks,
} from 'lucide-react'
import type { Sample } from './batch'
import { Overlay, Spinner } from './common'
import {
  qa,
  checks,
  downloadQa,
  canSkip,
  type Suggestion,
  type CheckRule,
  type Choices,
  type Choice,
  type Plan,
} from './quality'

function SuggestRules({
  project,
  sample,
  close,
  use,
}: {
  project: string
  sample: Sample
  close: () => void
  use: (s: Suggestion, append: boolean) => void
}) {
  const [options, list] = useState<Choices>()
  const [from, select] = useState('headers')
  const [data, show] = useState<Choice[]>()
  const [name, choose] = useState('')
  const [term, search] = useState('')
  const [suggestion, preview] = useState<Suggestion>()
  const [error, fail] = useState('')
  const [busy, wait] = useState(false)
  const [category, ref] = from.split(':')
  const book = category === 'version',
    asset = category === 'asset'
  const item = data?.find((v) => v.id === name) || data?.[0]
  const source: object = book
    ? { version: Number(ref), scene: item?.id }
    : asset
      ? { asset: ref, table: item?.id }
      : category === 'knowledge'
        ? { knowledge: ref, edition: options?.library.find((v) => v.id === ref)?.version }
        : {}
  useEffect(() => {
    qa<Choices>(project, 'choices')
      .then(list)
      .catch((e) => fail(e.message))
  }, [project])
  useEffect(() => {
    if (!asset && !book) return
    let alive = true
    const timer = setTimeout(
      () =>
        qa<Choice[]>(project, 'choices', book ? { version: Number(ref) } : { asset: ref, q: term })
          .then((d) => {
            if (alive) show(d)
          })
          .catch((e) => {
            if (alive) fail(e.message)
          }),
      term ? 230 : 0,
    )
    return () => {
      clearTimeout(timer)
      alive = false
    }
  }, [project, from, term])
  const change = (value: string) => {
    select(value)
    choose('')
    search('')
    show(undefined)
    fail('')
    preview(undefined)
  }
  async function generate() {
    wait(true)
    fail('')
    try {
      preview(await qa<Suggestion>(project, 'suggest', { source: sample.source, ...source }))
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  return (
    <Overlay
      title={
        <>
          <WandSparkles size={20} />
          生成检查建议
        </>
      }
      size="qa-suggest"
      onClose={close}
      footer={
        <>
          <button className="secondary" onClick={close}>
            取消
          </button>
          {suggestion?.rules.length ? (
            <>
              <button className="secondary" onClick={() => use(suggestion, true)}>
                追加规则
              </button>
              <button className="primary" onClick={() => use(suggestion, false)}>
                替换现有规则
              </button>
            </>
          ) : (
            <button className="primary" disabled={busy || ((book || asset) && !item)} onClick={generate}>
              {busy ? <Spinner /> : <WandSparkles size={15} />}生成候选
            </button>
          )}
        </>
      }
    >
      <div className="qa qa-stack">
        <p className="qa-note">
          只根据表头、指定的字段定义或项目已引用的规则推导。请复核日期格式、允许码值及必填性。
        </p>
        <label>
          依据
          <select value={from} disabled={busy} onChange={(e) => change(e.target.value)}>
            <option value="headers">当前明细表头 · 常用字段建议</option>
            {options?.books.length ? (
              <optgroup label="归档 Mapping · 目标定义">
                {options.books.map((v) => (
                  <option value={'version:' + v.version} key={v.version}>
                    工作簿 V{v.version} · {v.name}
                  </option>
                ))}
              </optgroup>
            ) : null}
            {options?.assets.length ? (
              <optgroup label="客户元数据 · 物理表">
                {options.assets.map((v) => (
                  <option value={'asset:' + v.id} key={v.id}>
                    {v.system} · V{v.version}
                  </option>
                ))}
              </optgroup>
            ) : null}
            {options?.library.length ? (
              <optgroup label="交付经验库 · 项目已引用">
                {options.library.map((v) => (
                  <option value={'knowledge:' + v.id} key={v.id}>
                    {v.name} · V{v.version}
                  </option>
                ))}
              </optgroup>
            ) : null}
          </select>
        </label>
        {asset && (
          <input
            aria-label="查找来源表"
            placeholder="按表名搜索，最多列出 100 张表"
            value={term}
            disabled={busy}
            onChange={(e) => {
              search(e.target.value)
              show(undefined)
              choose('')
              preview(undefined)
            }}
          />
        )}
        {(book || asset) && (
          <label>
            {book ? '取数场景' : '客户表'}
            <select
              value={item?.id || ''}
              disabled={busy}
              onChange={(e) => {
                choose(e.target.value)
                preview(undefined)
                fail('')
              }}
            >
              {!item && <option value="">{!data ? '读取中…' : '没有匹配的定义'}</option>}
              {data?.map((v) => (
                <option value={v.id} key={v.id}>
                  {[v.id, v.name, v.table, v.total + ' 个字段'].filter(Boolean).join(' · ')}
                </option>
              ))}
            </select>
          </label>
        )}
        {error && <div className="form-error">{error}</div>}
        {suggestion ? (
          <>
            <strong>
              {suggestion.rules.length} 条候选 · 建议业务键 {suggestion.keys.join(' + ') || '待指定'}
            </strong>
            {suggestion.warnings.map((w, i) => (
              <div className="qa-warn" key={i}>
                {w}
              </div>
            ))}
            <RuleList rules={suggestion.rules} />
          </>
        ) : (
          <small>在项目资产中导入字典、归档工作簿或在交付经验库引用测试规则后，可在这里直接选取。</small>
        )}
      </div>
    </Overlay>
  )
}

const DIGIT_SAMPLES = [
  ['1234567890123456.12', '16 位整数、2 位小数', '金额、精度 18|2、范围均可通过'],
  ['12345678901234567', '17 位整数', '金额不通过；精度 20|0 和足够宽的范围可通过'],
  ['1.234', '3 位小数', '金额不通过；精度 18|3 和范围可通过'],
]

function DigitLimits() {
  return (
    <details className="qa-note">
      <summary>金额、数值精度和数值范围的位数上限</summary>
      <table>
        <thead>
          <tr>
            <th>规则</th>
            <th>整数或总位数</th>
            <th>小数位</th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <td>金额、非负金额</td>
            <td>整数最多 16 位</td>
            <td>最多 2 位</td>
          </tr>
          <tr>
            <td>数值精度</td>
            <td>总位数 1 至 38，整数位为总位数减小数位</td>
            <td>不超过总位数</td>
          </tr>
          <tr>
            <td>数值范围</td>
            <td>整数最多 18 位</td>
            <td>最多 8 位</td>
          </tr>
        </tbody>
      </table>
      <p>同一余额走不同规则时，通过条件可能不同。下面是合成边界样例，不是客户数据。</p>
      <table>
        <thead>
          <tr>
            <th>合成值</th>
            <th>位数</th>
            <th>对照</th>
          </tr>
        </thead>
        <tbody>
          {DIGIT_SAMPLES.map(([value, size, note]) => (
            <tr key={value}>
              <td>{value}</td>
              <td>{size}</td>
              <td>{note}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </details>
  )
}

export function RuleList({ rules }: { rules: CheckRule[] }) {
  if (!rules.length) return null
  return (
    <div className="qa-scroll">
      <table>
        <thead>
          <tr>
            <th>编号</th>
            <th>检查字段</th>
            <th>检查项</th>
            <th>参数</th>
            <th>级别</th>
            <th>空值</th>
            <th>口径说明</th>
          </tr>
        </thead>
        <tbody>
          {rules.map((r, i) => (
            <tr key={i}>
              <td>{r.id}</td>
              <td>{r.field}</td>
              <td>{checks[r.check]?.[0]}</td>
              <td>{r.arg || '—'}</td>
              <td>{r.level}</td>
              <td>{r.skipBlank ? '跳过' : '检查'}</td>
              <td>{r.message}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function numbered(existing: CheckRule[], items: CheckRule[]) {
  let n = 1
  const used = new Set(existing.map((r) => r.id.toLowerCase()))
  return items.map((r) => {
    let id = r.id
    while (!id || used.has(id.toLowerCase())) id = 'Q' + String(n++).padStart(3, '0')
    used.add(id.toLowerCase())
    return { ...r, id }
  })
}

export function RulesEditor({
  project,
  plan,
  update,
  sample,
}: {
  project: string
  plan: Plan
  update: (p: Partial<Plan>) => void
  sample: Sample
}) {
  const { rules, keys } = plan
  const [index, select] = useState(0)
  const [error, fail] = useState('')
  const [busy, wait] = useState(false)
  const [suggest, ask] = useState(false)
  const [search, filter] = useState('')
  const [incoming, setIncoming] = useState<CheckRule[]>()
  const file = useRef<HTMLInputElement>(null)
  function patch(i: number, d: Partial<CheckRule>) {
    update({ rules: rules.map((r, n) => (n === i ? { ...r, ...d } : r)) })
  }
  async function importFile(f?: File) {
    if (!f) return
    wait(true)
    fail('')
    try {
      if (!/\.xlsx$/i.test(f.name) || f.size > 3 * 1024 * 1024)
        throw Error('请选择 3 MB 以内的检查规则 Excel 文件')
      const encoded = await new Promise<string>((ok, no) => {
        const reader = new FileReader()
        reader.onload = () => ok(String(reader.result).split(',')[1])
        reader.onerror = () => no(Error('无法读取规则文件'))
        reader.readAsDataURL(f)
      })
      const result = await qa<{ rules: CheckRule[] }>(project, 'import', { source: sample.source, encoded })
      setIncoming(result.rules)
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  function apply(items: CheckRule[], append: boolean, basis?: Suggestion) {
    const all = append ? [...rules, ...numbered(rules, items)] : items
    ask(false)
    setIncoming(undefined)
    if (all.length > 96) {
      fail('合计超过 96 条，请拆分为多个计划')
      return
    }
    const patch: Partial<Plan> = { rules: all }
    if (basis?.keys.length && (!append || !keys.length)) patch.keys = basis.keys
    if (basis && (!append || !plan.scope)) patch.scope = basis.label
    update(patch)
    select(append ? rules.length : 0)
    fail('')
    filter('')
  }
  const headers = sample.headers
  const selected = rules[index]
  const matches = search
    ? rules
        .map((r, i) => ({ ...r, i }))
        .filter((r) =>
          [r.id, r.field, r.message, checks[r.check][0]]
            .join(' ')
            .toLowerCase()
            .includes(search.toLowerCase()),
        )
    : rules.map((r, i) => ({ ...r, i }))
  return (
    <div className="qa-stack">
      <div className="qa-fields qa-criteria">
        <div className="qa-key">
          <strong>
            复测业务键 <small>最多 8 列</small>
          </strong>
          <div className="qa-line">
            {keys.map((k) => (
              <button
                key={k}
                className="qa-chip"
                onClick={() => update({ keys: keys.filter((x) => x !== k) })}
              >
                {k} ×
              </button>
            ))}
            <select
              aria-label="加入业务键"
              value=""
              disabled={keys.length >= 8}
              onChange={(e) => {
                if (e.target.value) update({ keys: [...keys, e.target.value] })
              }}
            >
              <option value="">＋ 选择业务键</option>
              {headers
                .filter((k) => !keys.includes(k))
                .map((k) => (
                  <option key={k}>{k}</option>
                ))}
            </select>
          </div>
        </div>
        <label>
          规则依据与适用范围
          <input
            maxLength={240}
            placeholder="填写制度条款、适用机构或口径版本"
            value={plan.scope}
            onChange={(e) => update({ scope: e.target.value })}
          />
        </label>
      </div>
      {!keys.length && (
        <small className="qa-warn">未指定业务键时只按规则统计，复测不能逐笔对齐或批量确认关闭。</small>
      )}
      <DigitLimits />
      <div className="qa-bar">
        <div className="qa-line">
          <b>{rules.length} / 96 条规则</b>
          <div className="qa-search">
            <Search size={14} />
            <input
              aria-label="查找规则"
              value={search}
              placeholder="编号、字段或口径"
              onChange={(e) => filter(e.target.value)}
            />
          </div>
        </div>
        <div className="qa-line">
          <button
            type="button"
            className="link"
            onClick={() => downloadQa(project, 'template').catch((e) => fail(e.message))}
          >
            <FileSpreadsheet size={15} />
            Excel 模板
          </button>
          <input
            hidden
            aria-label="导入规则工作簿"
            ref={file}
            type="file"
            accept=".xlsx"
            onChange={(e) => {
              void importFile(e.target.files?.[0])
              e.target.value = ''
            }}
          />
          <button className="secondary" disabled={busy} onClick={() => file.current?.click()}>
            {busy ? <Spinner /> : <FileInput size={15} />}导入规则
          </button>
          <button className="secondary" onClick={() => ask(true)}>
            <WandSparkles size={15} />
            生成建议
          </button>
          <button
            className="primary"
            disabled={rules.length >= 96}
            onClick={() =>
              apply(
                [
                  {
                    id: '',
                    field: headers[0],
                    check: 'required',
                    arg: '',
                    message: '',
                    level: '阻断',
                    skipBlank: false,
                  },
                ],
                true,
              )
            }
          >
            <Plus size={15} />
            添加规则
          </button>
        </div>
      </div>
      {error && <div className="form-error">{error}</div>}
      {!rules.length ? (
        <div className="qa-blank">
          <ListChecks size={32} />
          <strong>先确定要检查的业务口径</strong>
          <small>可根据表头或项目定义生成建议，也可导入编写好的 Excel 规则。</small>
        </div>
      ) : (
        <div className="qa-scroll qa-grid">
          <table>
            <thead>
              <tr>
                {['编号', '检查字段', '检查项', '参数', '级别', '跳空', '口径说明', ''].map((h) => (
                  <th key={h}>{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {matches.map((r) => {
                const i = r.i
                return (
                  <tr key={i} className={i === index ? 'qa-current' : ''} onFocus={() => select(i)}>
                    <td>
                      <input
                        aria-label={'规则编号 ' + (i + 1)}
                        maxLength={40}
                        value={r.id}
                        onChange={(e) => patch(i, { id: e.target.value })}
                      />
                    </td>
                    <td>
                      <select
                        aria-label={'检查字段 ' + (i + 1)}
                        value={r.field}
                        onChange={(e) => patch(i, { field: e.target.value })}
                      >
                        {!headers.includes(r.field) && <option>{r.field}</option>}
                        {headers.map((k) => (
                          <option key={k}>{k}</option>
                        ))}
                      </select>
                    </td>
                    <td>
                      <select
                        aria-label={'检查项 ' + (i + 1)}
                        value={r.check}
                        onChange={(e) => {
                          const k = e.target.value
                          patch(i, { check: k, arg: '', skipBlank: r.skipBlank && canSkip(k) })
                        }}
                      >
                        {Object.entries(checks).map(([k, [name]]) => (
                          <option key={k} value={k}>
                            {name}
                          </option>
                        ))}
                      </select>
                    </td>
                    <td>
                      {bound(r.check) ? (
                        <BoundField
                          name={'参数 ' + (i + 1)}
                          target={r.field}
                          kind={r.check}
                          value={r.arg}
                          fields={headers}
                          change={(arg) => patch(i, { arg })}
                        />
                      ) : (
                        <input
                          aria-label={'参数 ' + (i + 1)}
                          disabled={!checks[r.check][1]}
                          value={r.arg}
                          maxLength={256}
                          placeholder={checks[r.check][1] || '—'}
                          onChange={(e) => patch(i, { arg: e.target.value })}
                        />
                      )}
                      {compound(r.check) && (
                        <TriggerEditor
                          prohibited={r.check === 'blank_when'}
                          target={r.field}
                          headers={headers}
                          value={r.arg}
                          change={(arg) => patch(i, { arg })}
                        />
                      )}
                    </td>
                    <td>
                      <select
                        className={r.level === '阻断' ? 'qa-priority' : ''}
                        aria-label={'级别 ' + (i + 1)}
                        value={r.level}
                        onChange={(e) => patch(i, { level: e.target.value })}
                      >
                        <option>阻断</option>
                        <option>提示</option>
                      </select>
                    </td>
                    <td>
                      <input
                        aria-label={'跳过空值 ' + (i + 1)}
                        type="checkbox"
                        disabled={!canSkip(r.check)}
                        checked={r.skipBlank}
                        onChange={(e) => patch(i, { skipBlank: e.target.checked })}
                      />
                    </td>
                    <td>
                      <input
                        aria-label={'口径说明 ' + (i + 1)}
                        maxLength={200}
                        placeholder="描述预期条件"
                        value={r.message}
                        onChange={(e) => patch(i, { message: e.target.value })}
                      />
                    </td>
                    <td>
                      <button
                        className="icon-btn"
                        aria-label={'移除规则 ' + (i + 1)}
                        onClick={() => {
                          update({ rules: rules.filter((_, n) => i !== n) })
                          select(Math.max(i - 1, 0))
                        }}
                      >
                        <Trash2 size={14} />
                      </button>
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
          {!matches.length && <p className="qa-nothing">没有匹配的规则</p>}
        </div>
      )}
      {selected && (
        <div className="qa-note">
          <b>
            {selected.id} · {checks[selected.check][0]}
          </b>
          　{checks[selected.check][2]}
          {checks[selected.check][1] ? '，例如 ' + checks[selected.check][1] : ''}　
          <small>跳空会单独计数</small>
        </div>
      )}
      {suggest && (
        <SuggestRules
          project={project}
          sample={sample}
          close={() => ask(false)}
          use={(s, append) => apply(s.rules, append, s)}
        />
      )}
      {incoming && (
        <Overlay
          title={'确认导入 ' + incoming.length + ' 条规则'}
          onClose={() => setIncoming(undefined)}
          size="qa-suggest"
          footer={
            <>
              <button className="secondary" onClick={() => setIncoming(undefined)}>
                取消
              </button>
              <button className="secondary" onClick={() => apply(incoming, true)}>
                追加并重编重复编号
              </button>
              <button className="primary" onClick={() => apply(incoming, false)}>
                <Check size={15} />
                替换现有规则
              </button>
            </>
          }
        >
          <div className="qa">
            <RuleList rules={incoming} />
          </div>
        </Overlay>
      )}
    </div>
  )
}
