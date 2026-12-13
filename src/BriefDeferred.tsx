import { FileClock } from 'lucide-react'
import type { Config } from './brief-returns'

type Props = { files: Config[]; busy?: boolean; toggle?: (hash: string) => void; title?: string }
export function Deferred({ files, busy, toggle, title }: Props) {
  const marks = files.filter((f) => f.pauses?.length)
  if (!marks.length) return null
  return (
    <section className="bret-deferred">
      <div className="bret-line">
        <FileClock size={16} />
        <b>
          {title || '有暂停场次的岗位表'} · {marks.length} 份
        </b>
      </div>
      {toggle && (
        <p>
          保留回传原件。只核对仍适用的场次，其他行不进入候选。切换范围会重新预检全部文件，清空勾选和取舍理由。
        </p>
      )}
      {marks.map((f) => (
        <div className="bret-mixed" key={f.sha}>
          <div className="bret-line">
            <b>
              文件 {f.index} · {f.role}
            </b>
            <span>
              {f.separate ? '分开核对' : '整表暂停'} · 暂停 {(f.answers || 0) - (f.ready || 0)} 行
            </span>
            {toggle && !!f.ready && (
              <button className="secondary" disabled={busy} onClick={() => toggle(f.sha)}>
                {f.separate ? '恢复整表暂停' : '仅核对可回收的 ' + f.ready + ' 行'}
              </button>
            )}
          </div>
          <div className="bret-by-scene">
            {f.pauses?.map((s) => (
              <details key={s.code}>
                <summary>
                  {s.code} · {s.reason} · {s.lines.length} 行　{s.title}
                </summary>
                <p>
                  发出 R{s.base} → 回收核对时 R{s.revision}
                  {'　'}
                  {s.lines.map((r) => r.label + ' 第 ' + r.line + ' 行').join('、')}
                </p>
              </details>
            ))}
          </div>
        </div>
      ))}
    </section>
  )
}
