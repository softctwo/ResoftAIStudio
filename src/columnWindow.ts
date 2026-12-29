/** 宽表列窗口：大列数只渲染当前页，避免一次挂载全部单元格。作者：张彦龙。 */

export const COL_PAGE = 40

export function colPages(count: number, size = COL_PAGE) {
  return Math.max(1, Math.ceil(Math.max(0, count) / size))
}

export function colRange(count: number, page: number, size = COL_PAGE) {
  const pages = colPages(count, size)
  const current = Math.min(Math.max(0, page), pages - 1)
  const start = current * size
  return { current, pages, start, end: Math.min(count, start + size) }
}
