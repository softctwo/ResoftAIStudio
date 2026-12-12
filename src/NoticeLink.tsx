import { lazy, Suspense, useState } from 'react'
import { FileSearch } from 'lucide-react'
import { Overlay, Spinner } from './common'
import { methodTitle, pageSummary, type ReadProps, type NoticeSource, type NoticeMark } from './notice'

const Reader = lazy(() => import('./NoticeReader'))
export function ReadNotice(props: ReadProps) {
  return (
    <Suspense
      fallback={
        <Overlay onClose={props.close} title="发文原件核对">
          <Spinner />
          正在打开本机阅读器
        </Overlay>
      }
    >
      <Reader {...props} />
    </Suspense>
  )
}

export function CheckOriginal({ mark, text }: { mark: NoticeMark; text: string }) {
  const [file, open] = useState<File>()
  return (
    <>
      <div className="pf-link">
        <span>
          PDF 第 {mark.number} 页 · 第 {mark.line} 行　{methodTitle[mark.method]}
          {mark.edited ? ' · 有人工修改' : ''}
        </span>
        <label className="link upload" title={'重新选择本机的 ' + mark.name + '，先比对 SHA-256，再定位原页'}>
          <FileSearch size={15} />
          核对 PDF 原页
          <input
            type="file"
            accept=".pdf"
            aria-label="选择 PDF 原件复核"
            onChange={(e) => {
              open(e.target.files?.[0])
              e.target.value = ''
            }}
          />
        </label>
      </div>
      {file && <ReadNotice file={file} proof={{ mark, text }} close={() => open(undefined)} />}
    </>
  )
}

export function NoticeInfo({
  source,
  remove,
  text,
}: {
  source: NoticeSource
  remove?: () => void
  text: string
}) {
  const p = source.pages[0]
  const mark: NoticeMark = {
    ...p,
    task: '',
    line: 1,
    total: source.total,
    name: source.name,
    sha: source.sha,
  }
  return (
    <div className="pf-ref">
      <strong>{source.name}</strong>
      <small>
        已关联第 {pageSummary(source.pages.map((p) => p.number))} 页　·　共 {source.total} 页
      </small>
      <small>SHA-256　{source.sha}</small>
      {remove ? (
        <button className="link" onClick={remove}>
          解除页码关联后编辑
        </button>
      ) : (
        <CheckOriginal mark={mark} text={text.split('\n').slice(0, p.lines).join('\n')} />
      )}
    </div>
  )
}
