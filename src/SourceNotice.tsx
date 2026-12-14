import { useState, useEffect } from 'react'
import { createPortal } from 'react-dom'
import { CodeXml } from 'lucide-react'
import { Overlay } from './common'
import './source-notice.css'

declare const __REGPILOT_BUILD__: { version: string; source: string }
const { version, source } = __REGPILOT_BUILD__

function LicenseBody() {
  const [value, set] = useState('')
  const [info, notify] = useState('')
  useEffect(() => {
    const control = new AbortController()
    fetch('/RegPilot-LICENSE.txt', { signal: control.signal, cache: 'no-store' })
      .then((r) => {
        if (!r.ok) throw new Error()
        return r.text()
      })
      .then(set)
      .catch(() => {
        if (!control.signal.aborted) set('未读取到许可文本，请核对安装包内的 LICENSE 和 NOTICE。')
      })
    return () => control.abort()
  }, [])
  return (
    <section className="rp-licence">
      <b>RegPilot {version}</b>
      <p>Copyright © 2026 张彦龙</p>
      <p>
        原创代码采用 GNU AGPL 第 3 版（仅限此版本）。本程序按现状提供，不附带担保。第三方组件沿用各自的许可。
      </p>
      <div className="rp-source-row">
        <a href={source} target="_blank" rel="noopener noreferrer" referrerPolicy="no-referrer">
          下载本版源代码
        </a>
        <button
          type="button"
          className="secondary"
          onClick={async () => {
            try {
              await navigator.clipboard.writeText(source)
              notify('已复制源码地址')
            } catch {
              notify('请选中下方地址手动复制')
            }
          }}
        >
          复制地址
        </button>
        <small role="status">{info}</small>
      </div>
      <code>{source}</code>
      <p>桌面环境限制外部链接时，可将以上地址复制到浏览器打开。</p>
      <details>
        <summary>查看许可全文与第三方声明</summary>
        <pre tabIndex={0}>{value || '正在读取随包许可…'}</pre>
      </details>
    </section>
  )
}

export function SourceNotice({ style = 'nav-item' }: { style?: string }) {
  const [open, show] = useState(false)
  return (
    <>
      <button
        type="button"
        className={style}
        aria-label="源码与许可"
        title="源码与许可"
        onClick={() => show(true)}
      >
        <CodeXml size={18} />
        <span>源码与许可</span>
      </button>
      {open &&
        createPortal(
          <Overlay title="源码与许可" onClose={() => show(false)}>
            <LicenseBody />
          </Overlay>,
          document.body,
        )}
    </>
  )
}
