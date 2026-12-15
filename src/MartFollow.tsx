import { useRef, useState } from 'react'
import { CornerDownRight, FileSearch, MessagesSquare } from 'lucide-react'
import { type Fields, type QueryPreview, type QueryResult, type View } from './mart'

export type PriorQuestion = { preview: QueryPreview; answer: QueryResult; text: string }

type Props = {
  preview: QueryPreview
  role: Fields
  view: View
  demo: boolean
  submit: (text: string) => void
}

export function MartFollow({ preview, role, view, demo, submit }: Props) {
  const [open, toggle] = useState(false)
  const [text, edit] = useState('')
  const input = useRef<HTMLInputElement>(null)
  const { plan, scope } = preview
  const step = (plan.follow?.step ?? 0) + 1
  const name = (col: string) => {
    const title = view.titles[col]
    return title && Object.values(view.titles).filter((t) => t === title).length === 1 ? title : col
  }
  const free = (column: string) =>
    column && !plan.filters.some((item) => item.field === column && item.operator === '=')
  const options: string[] = []
  if (plan.filters.length < 4) {
    if (demo && free(role.product)) options.push(`只看${name(role.product)} P1`)
    if (scope.orgs.length > 1 && free(view.scope.org)) options.push(`只看机构 ${scope.orgs[0]}`)
  }
  if (plan.groups.length < 4) {
    const field = [role.product, role.state, view.scope.org].find(
      (col) => free(col) && col !== plan.field && !plan.groups.includes(col),
    )
    if (field) options.push(`再按${name(field)}细分`)
  }
  if (['filledCount', 'filledRate', 'nullCount', 'nullRate'].includes(plan.operation))
    options.push(plan.operation.startsWith('null') ? '改看已填率' : '改看空值率')
  else if (role.value && role.currency)
    options.push(plan.operation === 'sum' ? `改看平均${name(role.value)}` : `改看${name(role.value)}合计`)
  if (plan.operation !== 'count') options.push('改看笔数')

  return (
    <div className={open ? 'mt-follow open' : 'mt-follow'}>
      <div className="mt-line">
        <button
          className="link"
          type="button"
          aria-expanded={open}
          onClick={() => {
            toggle(!open)
            if (!open) requestAnimationFrame(() => input.current?.focus())
          }}
        >
          <MessagesSquare size={16} />
          {open ? '收起追问' : '继续追问'}
        </button>
        <small>
          {open
            ? `第 ${step} / 4 次 · 重新读取整个查询范围，每次需确认`
            : '沿用当前范围和条件，可追加筛选、细分或切换统计。'}
        </small>
      </div>
      {open && (
        <>
          <div className="mt-follow-input">
            <CornerDownRight size={16} />
            <input
              ref={input}
              aria-label="数据库追问"
              value={text}
              maxLength={240}
              placeholder={`例如，${options[0] ?? '只看机构 ' + scope.orgs[0]}`}
              onChange={(e) => edit(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !e.nativeEvent.isComposing && text.trim()) {
                  e.preventDefault()
                  submit(text.trim())
                }
              }}
            />
            <button
              className="primary"
              type="button"
              disabled={!text.trim()}
              onClick={() => submit(text.trim())}
            >
              <FileSearch size={15} />
              预览追问
            </button>
          </div>
          <div className="mt-examples">
            {options.map((item) => (
              <button
                key={item}
                type="button"
                onClick={() => {
                  edit(item)
                  input.current?.focus()
                }}
              >
                {item}
              </button>
            ))}
          </div>
        </>
      )}
    </div>
  )
}
