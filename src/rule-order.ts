export const bounds: Record<string, [string, string, string]> = {
  number_le: ['数值不大于', '核准额度', '≤'],
  number_ge: ['数值不小于', '最低余额', '≥'],
  number_lt: ['数值小于', '上限', '<'],
  number_gt: ['数值大于', '下限', '>'],
}
export const bound = (check: string) => Object.prototype.hasOwnProperty.call(bounds, check)
export const reference = (check: string) => check === 'equal' || check === 'not_after' || bound(check)
export const boundChecks: Record<string, [string, string, string]> = Object.fromEntries(
  Object.entries(bounds).map(([key, [name, hint, sign]]) => [
    key,
    [name, hint, '检查列 ' + sign + ' 对照列。同币种、同单位，最多 38 位数字，对照列为空会命中'],
  ]),
)
export const boundOptions: Record<string, [string, string]> = Object.fromEntries(
  Object.entries(bounds).map(([key, [name, hint]]) => [key, [name, hint]]),
)
