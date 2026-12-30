/** 批次报送类型选择。只记录经办人标记，不代替监管口径认定。作者：张彦龙。 */

import { useEffect, useState } from 'react'
import { batchApi, filings, type BatchHead, type Filing } from './batch'

type Value = { filing?: Filing; origin?: string; replaces?: string }

export function filingReady(value: { filing?: Filing; origin?: string; replaces?: string }) {
  const filing = value.filing || '原报'
  if (filing === '补报' && !value.origin) return '补报须引用原报批次'
  if (filing === '重报' && !value.replaces) return '重报须引用被替换批次'
  return ''
}

export function filingLabel(item: {
  filing?: Filing
  filingSeq?: number
  filingLabel?: string
  replaces?: string
}) {
  if (item.filingLabel) return item.filingLabel
  if (item.filing === '补报') return `第 ${item.filingSeq || 0} 次补报`
  if (item.filing === '重报')
    return item.replaces ? `重报 · 替换 ${item.replaces.slice(0, 8).toUpperCase()}` : '重报'
  return '原报'
}

export function BatchFiling({
  project,
  value,
  locked,
  onChange,
}: {
  project: string
  value: Value
  locked?: boolean
  onChange: (next: Value) => void
}) {
  const [items, setItems] = useState<BatchHead[]>([])
  useEffect(() => {
    let active = true
    void batchApi<{ items: BatchHead[] }>(project, 'index')
      .then((data) => {
        if (active) setItems(data.items.filter((item) => item.state === 'ready'))
      })
      .catch(() => {
        if (active) setItems([])
      })
    return () => {
      active = false
    }
  }, [project])
  const filing = value.filing || '原报'
  const latest = items.filter(
    (item) => !items.some((other) => other.family === item.family && other.revision > item.revision),
  )
  const originals = latest.filter((item) => (item.filing || '原报') === '原报')
  const replaceable = latest
  return (
    <div className="bw-basics">
      <label>
        报送类型
        <select
          disabled={locked}
          value={filing}
          onChange={(e) => onChange({ filing: e.target.value as Filing, origin: '', replaces: '' })}
        >
          {filings.map((kind) => (
            <option key={kind}>{kind}</option>
          ))}
        </select>
      </label>
      {filing === '补报' && (
        <label>
          对应原报批次
          <select
            disabled={locked}
            value={value.origin || ''}
            onChange={(e) => onChange({ filing, origin: e.target.value, replaces: '' })}
          >
            <option value="">请选择原报批次</option>
            {originals.map((item) => (
              <option key={item.id} value={item.id}>
                {item.name} · {item.date} · {item.family.slice(0, 8).toUpperCase()}
              </option>
            ))}
          </select>
        </label>
      )}
      {filing === '重报' && (
        <label>
          被替换批次
          <select
            disabled={locked}
            value={value.replaces || ''}
            onChange={(e) => onChange({ filing, origin: '', replaces: e.target.value })}
          >
            <option value="">请选择被替换批次</option>
            {replaceable.map((item) => (
              <option key={item.id} value={item.id}>
                {filingLabel(item)} · {item.name} · {item.date}
              </option>
            ))}
          </select>
        </label>
      )}
      <p className="bw-note">
        报送类型由经办人标记，用于区分原报、补报和重报批次。重报须另开批次并引用被替换批次，不会改写原报验收结论。
      </p>
    </div>
  )
}
