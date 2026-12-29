/** 工作台首页附件分流。作者：张彦龙 */

export type HomeAttachFile = { name: string; type?: string; size: number }

export type HomeAttachIntent =
  | { kind: 'pdf-error'; message: string }
  | { kind: 'pdf' }
  | { kind: 'mapping' }
  | { kind: 'batch' }
  | { kind: 'limit'; message: string }
  | { kind: 'read' }

const isPdfFile = (file: HomeAttachFile) => /\.pdf$/i.test(file.name) || file.type === 'application/pdf'

export function homeAttachIntent(
  added: HomeAttachFile[],
  existingCount: number,
  agent: string | undefined,
  prompt: string,
): HomeAttachIntent {
  if (added.some(isPdfFile)) {
    if (added.length !== 1 || existingCount)
      return { kind: 'pdf-error', message: '请单独添加一份 PDF 发文，核对后可继续补充字典和映射' }
    if (agent && agent !== 'policy')
      return { kind: 'pdf-error', message: 'PDF 发文请切换到监管发文解读，或在法规与需求中导入' }
    return { kind: 'pdf' }
  }
  if (
    added.length &&
    (agent === 'etl' || added.some((file) => /mapping|字段映射|映射设计/i.test(file.name))) &&
    added.every((file) => /\.(xlsx|csv)$/i.test(file.name))
  )
    return { kind: 'mapping' }
  if (
    added.length > 0 &&
    added.length <= 2 &&
    added.every((file) => /\.(xlsx|csv|tsv|txt)$/i.test(file.name)) &&
    (added.some((file) => file.size > (/\.xlsx$/i.test(file.name) ? 2097152 : 600000)) ||
      (added.length === 2 && /交付批次|复测|历史报送核对/.test(prompt)))
  )
    return { kind: 'batch' }
  if (added.length + existingCount > 4) return { kind: 'limit', message: '最多可添加 4 份材料' }
  return { kind: 'read' }
}
