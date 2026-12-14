/** Compare only published manual artifacts. Untracked reader copies and README screenshots are independent. */
import { createHash } from 'node:crypto'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

export function checkManualSnapshot(root, manifest) {
  if (!/^\d+\.\d+\.\d+$/.test(manifest?.version) || !Object.keys(manifest?.sha256 ?? {}).length)
    return ['产品手册基线缺少版本或文件']
  const errors = []
  for (const [name, expected] of Object.entries(manifest.sha256)) {
    if (
      !/^manuals\/(?:screens\/)?[a-zA-Z0-9_-]+\.(?:docx|pdf|md|xlsx|png)$/.test(name) ||
      !/^[a-f0-9]{64}$/.test(expected)
    ) {
      errors.push('产品手册基线登记无效 ' + name)
      continue
    }
    let value
    try {
      value = readFileSync(resolve(root, name))
    } catch {
      errors.push('无法读取归档资料 ' + name)
      continue
    }
    // Windows Git can check Markdown out with CRLF. Office, PDF and image bytes must be identical.
    if (name.endsWith('.md')) value = value.toString('utf8').replaceAll('\r\n', '\n')
    if (createHash('sha256').update(value).digest('hex') !== expected)
      errors.push('与 ' + manifest.version + ' 产品手册快照不符 ' + name)
  }
  return errors
}
