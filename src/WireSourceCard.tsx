import { XmlLayout } from './XmlLayout'
import FixedEditor from './FixedEditor'
import { useRef, useState } from 'react'
import { FileText, UploadCloud, LockKeyhole } from 'lucide-react'
import { label, sizes, TEXT_MAX_MB, type Material, type Side } from './batch'
import { spec, type WireSource } from './wire'

export default function WireSourceCard({
  side,
  project,
  other,
  source,
  doc,
  docs,
  choose,
  edit,
  drop,
  busy,
  retest,
}: {
  side: Side
  project: string
  other: WireSource
  source: WireSource
  doc?: Material
  docs: Material[]
  choose: (d?: Material) => void
  edit: (patch: Partial<WireSource>) => void
  drop: (f: File) => void
  busy: boolean
  retest: boolean
}) {
  const file = useRef<HTMLInputElement>(null)
  const locked = retest && side === 'right'
  const [drag, hover] = useState(false)
  const [custom, setCustom] = useState(source.method !== 'fixed' && !!source.names.length)
  const [names, write] = useState(source.names.join('\n'))
  const [editing, configure] = useState(false)
  const fixed = source.method === 'fixed'
  const plain = source.method === 'plain'
  const head = label(side)
  const excel = doc?.format === 'xlsx'
  const parse = (v: string) =>
    v
      .trim()
      .split(/[\t\n,，]/)
      .map((c) => c.trim())
  return (
    <section
      className={'wm-source' + (drag ? ' over' : '')}
      onDragOver={(e) => {
        e.preventDefault()
        if (!locked && !busy) hover(true)
      }}
      onDragLeave={() => hover(false)}
      onDrop={(e) => {
        e.preventDefault()
        hover(false)
        if (!locked && !busy && e.dataTransfer.files[0]) drop(e.dataTransfer.files[0])
      }}
    >
      <header>
        <span>
          <FileText size={17} />
          <b>{head}报文</b>
        </span>
        {locked ? (
          <span>
            <LockKeyhole size={14} />
            已锁定
          </span>
        ) : (
          <>
            <input
              ref={file}
              aria-label={'导入' + head + '报文'}
              hidden
              type="file"
              accept=".csv,.tsv,.txt,.dat,.xml,.xlsx"
              onChange={(e) => {
                const f = e.target.files?.[0]
                if (f) drop(f)
                e.target.value = ''
              }}
            />
            <button className="secondary" onClick={() => file.current?.click()}>
              <UploadCloud size={15} />
              {doc ? '更换文件' : '选择文件'}
            </button>
          </>
        )}
      </header>
      {!locked && (
        <select
          aria-label={head + '已有文件'}
          value={doc?.id || ''}
          onChange={(e) => choose(docs.find((x) => x.id === e.target.value))}
        >
          <option value="">从项目材料中选择…</option>
          {docs.map((x) => (
            <option key={x.id} value={x.id}>
              {x.name} · {x.sha.slice(0, 8)}
            </option>
          ))}
        </select>
      )}
      {doc ? (
        <>
          <small className="wm-file" title={doc.sha}>
            {locked && <b>{doc.name}　</b>}
            {sizes(doc.size)} · {excel ? 'Excel' : doc.encoding.toUpperCase()} · SHA-256{' '}
            {doc.sha.slice(0, 12)}…
          </small>
          {doc.warnings.map((w) => (
            <small key={w} className="wm-warn">
              {w}
            </small>
          ))}
        </>
      ) : (
        <div className="wm-empty">
          将{head}文件拖到这里
          <small>XML、DAT、TXT、CSV、TSV ≤ {TEXT_MAX_MB} MB · XLSX ≤ 16 MB</small>
        </div>
      )}
      {retest ? (
        <small className="wm-info">
          {spec(source)}
          {source.names.length ? ' · ' + source.names.length + ' 个预设字段' : ''}
        </small>
      ) : doc?.format === 'xml' ? (
        <XmlLayout
          doc={doc}
          side={side}
          project={project}
          value={source.xml}
          change={(xml) => edit({ method: 'xml', xml, names: [] })}
        />
      ) : (
        doc && (
          <>
            <div className="wm-row">
              {excel ? (
                <label>
                  工作表
                  <select
                    value={source.sheet}
                    onChange={(e) =>
                      edit({
                        sheet: e.target.value,
                        header: doc.sheets.find((x) => x.name === e.target.value)?.header || 1,
                      })
                    }
                  >
                    {doc.sheets.map((x) => (
                      <option key={x.name}>{x.name}</option>
                    ))}
                  </select>
                </label>
              ) : (
                <>
                  <label>
                    文件结构
                    <select
                      value={source.method}
                      onChange={(e) =>
                        e.target.value === 'fixed'
                          ? configure(true)
                          : edit({
                              method: e.target.value as WireSource['method'],
                              sep: source.sep || '|+|',
                              names: custom ? parse(names) : [],
                            })
                      }
                    >
                      <option value="table">标准表格</option>
                      <option value="plain">分隔报文</option>
                      <option value="fixed">定长报文</option>
                    </select>
                  </label>
                  {fixed ? (
                    <label>
                      定长布局
                      <button disabled={busy} className="secondary" onClick={() => configure(true)}>
                        编辑 {source.names.length} 列
                      </button>
                    </label>
                  ) : plain ? (
                    <label>
                      分隔串
                      <input
                        maxLength={12}
                        value={source.sep === '\t' ? '\\t' : source.sep}
                        onChange={(e) => edit({ sep: e.target.value === '\\t' ? '\t' : e.target.value })}
                      />
                    </label>
                  ) : (
                    <label>
                      分隔符
                      <select value={source.delimiter} onChange={(e) => edit({ delimiter: e.target.value })}>
                        <option value=",">逗号</option>
                        <option value={'\t'}>制表符</option>
                        <option value="|">竖线</option>
                        <option value=";">分号</option>
                      </select>
                    </label>
                  )}
                </>
              )}
              <label>
                {fixed || custom ? '首笔行' : '表头行'}
                <input
                  type="number"
                  min="1"
                  max="100"
                  value={source.header || ''}
                  disabled={fixed}
                  onChange={(e) => edit({ header: Number(e.target.value) })}
                />
              </label>
            </div>
            {editing && (
              <FixedEditor
                project={project}
                doc={doc}
                source={source}
                side={side}
                other={other}
                close={() => configure(false)}
                apply={(v) => {
                  edit(v)
                  setCustom(false)
                  configure(false)
                }}
              />
            )}
            {fixed ? (
              <small className="wm-info">
                {spec(source)}
                {source.fixed?.head ? ' · 核对文件头' : ''}
                {source.fixed?.tail ? ' · 核对文件尾' : ''}
              </small>
            ) : (
              <>
                <div className="wm-flags">
                  <label className="bw-check">
                    <input
                      type="checkbox"
                      checked={custom}
                      onChange={(e) => {
                        setCustom(e.target.checked)
                        edit({ names: e.target.checked ? parse(names) : [] })
                      }}
                    />
                    文件无表头
                  </label>
                  {plain && (
                    <label className="bw-check">
                      <input
                        type="checkbox"
                        checked={source.terminated}
                        onChange={(e) => edit({ terminated: e.target.checked })}
                      />
                      每行都有尾分隔串
                    </label>
                  )}
                </div>
                {custom && (
                  <label>
                    字段顺序 · 可从 Excel 复制一列或一行
                    <textarea
                      rows={3}
                      value={names}
                      placeholder={'机构号\n合同编号\n余额'}
                      onChange={(e) => {
                        write(e.target.value)
                        edit({ names: parse(e.target.value) })
                      }}
                    />
                  </label>
                )}
                <small>
                  {excel
                    ? '建议按文本保存业务键，避免 Excel 丢失前导零。'
                    : plain
                      ? '按字面切分，可填多字符分隔串或 \\t，不转义引号。'
                      : '遵循 CSV 引号规则，文本自动识别 UTF-8 或 GB18030。'}
                </small>
              </>
            )}
          </>
        )
      )}
    </section>
  )
}
