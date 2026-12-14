import { createPortal } from 'react-dom'
import { useState } from 'react'
import { Plus, ListFilter, Trash2, Check } from 'lucide-react'
import { Overlay } from './common'
import './trigger-editor.css'

type Term = { key: string; codes: string }
const empty = (): Term => ({ key: '', codes: '' })
function read(value: string) {
  return value
    ? value.split('&').map((entry) => {
        const ix = entry.indexOf('=')
        return ix < 0 ? { key: entry, codes: '' } : { key: entry.slice(0, ix), codes: entry.slice(ix + 1) }
      })
    : []
}
const parts = (v: string) => v.split(/[、|，,]/).map((code) => code.trim())
const serialize = (items: Term[]) => items.map((x) => x.key + '=' + parts(x.codes).join('|')).join('&')
function label(key: string, names?: Record<string, string>) {
  return names && Object.prototype.hasOwnProperty.call(names, key) && names[key] ? names[key] : key
}
const describe = (items: Term[], names?: Record<string, string>) =>
  items
    .map(
      ({ key, codes }) =>
        (label(key, names) || '未选字段') +
        ' 为 ' +
        (parts(codes)
          .filter(Boolean)
          .map((v) => '“' + v + '”')
          .join(' 或 ') || '待填写'),
    )
    .join('，且 ')
export function wording(field: string, arg: string, names?: Record<string, string>, prohibited = false) {
  const [positive, negative] = arg.split('!')
  if (arg.split('!').length > 2) return '请核对条件，最多一个例外组。'
  return (
    '当 ' +
    describe(read(positive), names) +
    ' 时，' +
    label(field, names) +
    (prohibited ? ' 禁填，空格和 0 都算有值' : ' 必填') +
    (negative ? '。以下情况除外，' + describe(read(negative), names) : '') +
    '。'
  )
}

type Props = {
  prohibited: boolean
  target: string
  headers: string[]
  value: string
  names?: Record<string, string>
  change: (v: string) => void
}

function Edit({ prohibited, target, headers, names, value, change, exit }: Props & { exit: () => void }) {
  const [include, set] = useState(() => read(value.split('!')[0] || '='))
  const [exclude, omit] = useState(() => read(value.split('!').slice(1).join('!')))
  const fields = headers.filter((k) => k !== target)
  const combined = include.concat(exclude)
  const expr = serialize(include) + (exclude.length ? '!' + serialize(exclude) : '')
  const problem = () => {
    if (!target || !headers.includes(target)) return '请先选择检查字段'
    if (include.length > 4 || exclude.length > 2) return '最多选择 4 个触发字段及 2 个例外字段'
    if (combined.some((t) => !fields.includes(t.key))) return '请为每项条件选择不同于检查目标的有效字段'
    if (combined.some((t) => !/^[\p{L}\p{N}_.-]{1,64}$/u.test(t.key)))
      return '字段名限 64 位文字、数字、点、下划线或短横线'
    if (new Set(combined.map((v) => v.key)).size !== combined.length)
      return '触发与例外组之间也不能重复使用同一字段'
    for (const t of combined) {
      const values = parts(t.codes)
      if (!t.codes.trim()) return '请填写 ' + t.key + ' 的码值'
      if (values.length > 12 || values.some((v) => !/^[a-zA-Z0-9一-鿿_.-]{1,32}$/.test(v)))
        return t.key + ' 需 1 至 12 个码值，每码限 32 位字母、汉字、数字、点、下划线或短横线'
      if (new Set(values).size !== values.length) return t.key + ' 存在重复码值'
    }
    return expr.length > 256 ? '组合表达式不能超过 256 字符' : ''
  }
  const warning = problem()
  function group(negative: boolean) {
    const items = negative ? exclude : include
    const update = negative ? omit : set
    const name = negative ? '例外' : '触发'
    return (
      <section className={negative ? 'exception' : ''}>
        <div className="te-bar">
          <b>{negative ? '符合以下全部条件时排除' : '同时满足以下条件时' + (prohibited ? '禁填' : '必填')}</b>
          <button
            type="button"
            className="link"
            disabled={items.length >= (negative ? 2 : 4) || combined.length >= fields.length}
            onClick={() => update([...items, empty()])}
          >
            <Plus size={14} />
            增加{name}条件
          </button>
        </div>
        {items.length === 0 && <p>本条尚无例外。仅在条文明示时设置。</p>}
        {items.map(({ key, codes }, i) => {
          const patch = (t: Partial<Term>) => update(items.map((v, n) => (n === i ? { ...v, ...t } : v)))
          return (
            <div key={i} className="te-item">
              <span>{i ? '且' : negative ? '除外' : '当'}</span>
              <select
                aria-label={name + '字段 ' + (i + 1)}
                value={key}
                onChange={(e) => patch({ key: e.target.value })}
              >
                <option value="">选择字段</option>
                {key && !fields.includes(key) && <option value={key}>待核 · {key}</option>}
                {fields.map((h) => (
                  <option key={h} value={h} disabled={key !== h && combined.some((v) => v.key === h)}>
                    {h}
                    {names?.[h] && names[h] !== h ? ' · ' + names[h] : ''}
                  </option>
                ))}
              </select>
              <input
                aria-label={name + '码值 ' + (i + 1)}
                placeholder="任一代码，如 01、02"
                maxLength={256}
                value={codes}
                onChange={(e) => patch({ codes: e.target.value })}
              />
              <button
                type="button"
                className="icon-btn"
                aria-label={'移除' + name + '条件 ' + (i + 1)}
                disabled={!negative && items.length === 1}
                onClick={() => update(items.filter((_, n) => n !== i))}
              >
                <Trash2 size={15} />
              </button>
            </div>
          )
        })}
      </section>
    )
  }
  return (
    <Overlay
      title={(prohibited ? '条件禁填 · ' : '组合条件必填 · ') + target}
      size="te-window"
      onClose={exit}
      footer={
        <>
          <button type="button" className="secondary" onClick={exit}>
            取消
          </button>
          <button
            type="button"
            className="primary"
            disabled={!!warning}
            onClick={() => {
              change(expr)
              exit()
            }}
          >
            <Check size={15} />
            写入规则
          </button>
        </>
      }
    >
      <div className="te-content">
        <p>同一字段命中任一码即可。使用顿号、逗号或竖线分隔，保留前导零，按原始大小写匹配。</p>
        {group(false)}
        {group(true)}
        <div className="te-preview">
          <b>核对业务含义</b>
          {warning ? (
            <p className="te-error">{warning}</p>
          ) : (
            <>
              <p>{wording(target, expr, names, prohibited)}</p>
              <code>{expr}</code>
            </>
          )}
          <small>实际数据中的空值或异常空白不能作为例外凭据。另配枚举规则验证代码合法性。</small>
        </div>
      </div>
    </Overlay>
  )
}

export function TriggerEditor(props: Props) {
  const [open, view] = useState(false)
  return (
    <>
      <button
        type="button"
        title={props.value ? wording(props.target, props.value, props.names, props.prohibited) : undefined}
        className="link te-btn"
        onClick={() => view(true)}
      >
        <ListFilter size={14} />
        编辑条件
      </button>
      {open && createPortal(<Edit {...props} exit={() => view(false)} />, document.body)}
    </>
  )
}
