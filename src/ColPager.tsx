/** 宽表列分页控件。作者：张彦龙。 */

import { ChevronLeft, ChevronRight } from 'lucide-react'
import { colPages } from './columnWindow'

export function ColPager({
  count,
  page,
  size,
  onPage,
}: {
  count: number
  page: number
  size: number
  onPage: (page: number) => void
}) {
  const pages = colPages(count, size)
  if (pages <= 1) return null
  const current = Math.min(Math.max(0, page), pages - 1)
  return (
    <div className="dg-pages" role="navigation" aria-label="列分页">
      <button type="button" aria-label="上一列页" disabled={!current} onClick={() => onPage(current - 1)}>
        <ChevronLeft size={15} />
      </button>
      列 {current + 1} / {pages}
      <button
        type="button"
        aria-label="下一列页"
        disabled={current === pages - 1}
        onClick={() => onPage(current + 1)}
      >
        <ChevronRight size={15} />
      </button>
    </div>
  )
}
