import { useEffect, useRef, useState } from 'react'
import { Check, Download, FileText, FileUp, ScanText, Upload } from 'lucide-react'
import { useAccess } from '../Access'
import { Overlay, Spinner } from '../common'
import { digest, type DraftPage } from '../notice'
import { sizes } from '../batch'
import {
  bytes,
  categories,
  kinds,
  type Context,
  type DocumentInfo,
  type Kind,
  type Metadata,
} from './reference'
import { Hints } from './Shared'

type Props = {
  c: Context
  initial: Kind
  parent?: DocumentInfo
  close: () => void
  saved: (id: string, demo: boolean) => void
}
type LocalText = { sha: string; pages: DraftPage[] }

export default function UploadDesk({ c, initial, parent, close, saved }: Props) {
  const actor = useAccess()
  const fileInput = useRef<HTMLInputElement>(null)
  const { collections, agencies, runtime } = c.catalog
  const [m, write] = useState<Metadata>(() =>
    parent
      ? { ...parent.meta, release: '', first: '', last: '' }
      : {
          kind: initial,
          title: '',
          release: '',
          topics: [],
          first: '',
          last: '',
          role: collections[initial].roles[0],
          agency: agencies[0],
        },
  )
  const [topics, editTopics] = useState(m.topics.join('，'))
  const [space, visibility] = useState(parent?.space || 'project')
  const [shared, ack] = useState(false)
  const [files, set] = useState<File[]>([])
  const [busy, wait] = useState('')
  const [error, fail] = useState('')
  const [entered, list] = useState<{ id: string; demo: boolean }[]>([])
  const [manual, toggle] = useState(!runtime.ready)
  const [raw, data] = useState<LocalText>()
  const [pos, select] = useState(0)
  const [accepted, accept] = useState(false)
  const controller = useRef<AbortController | undefined>(undefined)
  const [over, hover] = useState(false)
  const f = files[0]
  const pdf = !!f && /\.pdf$/i.test(f.name)
  const structured = m.kind === 'dictionary' && m.role === '结构化字典'
  const expected = structured ? '.csv,.xlsx' : '.pdf,.docx,.xlsx,.md,.csv,.txt'
  const choice = (patch: Partial<Metadata>) => {
    write((v) => ({ ...v, ...patch }))
    fail('')
  }
  useEffect(() => () => controller.current?.abort(), [])
  function change(k: Kind) {
    choice({ kind: k, role: collections[k].roles[0], agency: m.agency || agencies[0] })
  }
  function pick(incoming: File[]) {
    hover(false)
    if (busy || !incoming.length) return
    fail('')
    if (incoming.length > (parent ? 1 : 20)) {
      fail(parent ? '新版请仅选择一份原件' : '一次可选择 20 份同类资料')
      return
    }
    for (const file of incoming) {
      const format = file.name.split('.').pop()?.toLowerCase()
      if (!format || !expected.split(',').includes('.' + format)) {
        fail('不支持此类原件 · ' + file.name)
        return
      }
      const mb = format === 'docx' ? 2 : ['txt', 'md'].includes(format) ? 8 : 16
      if (!file.size || file.size > mb * 1024 * 1024) {
        fail(file.name + ' 请控制在 ' + mb + ' MiB 以内且非空')
        return
      }
    }
    set(incoming)
    data(undefined)
    accept(false)
    select(0)
    if (!parent) choice({ title: incoming[0].name.replace(/\.[^.]+$/, '') })
  }
  async function parse() {
    if (!f || busy) return
    fail('')
    wait('正在提取页文')
    const cancel = new AbortController()
    controller.current = cancel
    try {
      const { readPdf, extract, scanPage } = await import('../pdf')
      const { pdf, sha } = await readPdf(f, undefined, cancel.signal)
      try {
        const pages: DraftPage[] = []
        let units = 0
        for (let i = 1; i <= pdf.numPages; i++) {
          wait('正在读取 ' + i + ' / ' + pdf.numPages)
          let v = await extract(pdf, i, cancel.signal)
          if (!v.text.trim() && window.regpilotOCR) v = await scanPage(pdf, i, cancel.signal)
          units += v.text.length
          if (units > 1800000) throw Error('页文超过 180 万字，请分册导入')
          pages.push(v)
        }
        data({ sha, pages })
        select(0)
        accept(false)
      } finally {
        cancel.abort()
      }
    } catch (e) {
      if (!cancel.signal.aborted) fail((e as Error).message)
    } finally {
      wait('')
      controller.current = undefined
    }
  }
  async function save() {
    if (!f || busy) return
    wait(pdf && !manual ? '正在建立章节索引' : '正在建索引')
    fail('')
    try {
      const buffer = await f.arrayBuffer()
      const using = pdf && manual && raw
      if (using && (await digest(buffer)) !== using.sha) throw Error('选中的原件已经变化，请重新提取')
      const meta = {
        ...m,
        institution: space === 'company' ? '' : m.institution,
        topics: topics
          .split(/[,，、;\n；]/)
          .map((v) => v.trim())
          .filter(Boolean),
      }
      const item = await c.request<{ id: string; demo: boolean }>('upload', {
        meta,
        space,
        shared,
        parent: parent?.id,
        filename: f.name,
        data: bytes(buffer),
        ...(using
          ? {
              fileSha: using.sha,
              acceptText: accepted,
              pageText: using.pages.map((p, i) => ({
                number: i + 1,
                method: p.edited ? 'manual' : p.method,
                text: p.text,
              })),
            }
          : {}),
      })
      if (files.length === 1) {
        saved(item.id, item.demo)
      } else {
        c.updated()
        list((d) => [...d, item])
        data(undefined)
        accept(false)
        select(0)
        choice({ title: files[1].name.replace(/\.[^.]+$/, '') })
        set(files.slice(1))
        ack(false)
      }
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait('')
    }
  }
  const hasOrg = m.kind === 'regulation' && agencies.indexOf(m.agency || '') >= 5
  const needsArea = hasOrg && m.agency !== agencies.at(-1)
  const disabled =
    !f ||
    !m.title.trim() ||
    !m.release.trim() ||
    (pdf && manual && (!accepted || !raw?.pages.some((p) => p.text.trim()))) ||
    (space === 'company' && !shared) ||
    (m.kind === 'product' && (!m.module?.trim() || !m.product?.trim())) ||
    (m.kind === 'dictionary' && (!m.vendor?.trim() || !m.system?.trim())) ||
    (m.kind === 'regulation' &&
      (!m.regime?.trim() || (hasOrg && !m.issuer?.trim()) || (needsArea && !m.region?.trim())))
  function attr(key: keyof Metadata, label: string, hint = '', max = 100) {
    return (
      <label>
        {label}
        <input
          value={String(m[key] || '')}
          maxLength={max}
          placeholder={hint}
          onChange={(e) => choice({ [key]: e.target.value })}
        />
      </label>
    )
  }
  function stop() {
    if (controller.current) {
      controller.current.abort()
      return
    }
    if (busy) return
    if (entered.length) saved(entered[0].id, entered[0].demo)
    else close()
  }
  return (
    <Overlay
      size="ref-overlay ref-upload"
      title={parent ? '登记后续版本' : '上传知识原件'}
      onClose={stop}
      footer={
        <>
          <span className={error ? 'ref-error' : 'ref-help'} role={error ? 'alert' : undefined}>
            {error || '上传后进入待核阅区，确认原件与索引后方可查证。'}
          </span>
          <button className="secondary" disabled={!!busy && !controller.current} onClick={stop}>
            {controller.current ? '停止提取' : entered.length ? '结束导入' : '取消'}
          </button>
          <button className="primary" disabled={!!busy || disabled} onClick={save}>
            {busy ? (
              <>
                <Spinner />
                {busy}
              </>
            ) : (
              <>
                <Upload size={15} />
                {files.length > 1 ? '建索引并继续' : '上传并建索引'}
              </>
            )}
          </button>
        </>
      }
    >
      <fieldset className="ref-fields" disabled={!!busy}>
        <div className="ref-targets">
          {kinds.map((k) => {
            const { name, icon: Icon } = categories[k]
            return (
              <button key={k} aria-pressed={m.kind === k} disabled={!!parent} onClick={() => change(k)}>
                <Icon size={17} />
                {name}
                {m.kind === k && <Check size={14} />}
              </button>
            )
          })}
        </div>
        {parent && (
          <Hints
            lines={[
              '接续 R' + parent.revision + ' · ' + parent.meta.release + '。请核实适用日期、文号与新版原件。',
            ]}
          />
        )}
        <div className="ref-form">
          <label>
            文档类型
            <select value={m.role} onChange={(e) => choice({ role: e.target.value })}>
              {collections[m.kind].roles.map((v) => (
                <option key={v}>{v}</option>
              ))}
            </select>
          </label>
          <label>
            可见范围
            <select
              disabled={!!parent}
              value={space}
              onChange={(e) => {
                visibility(e.target.value as typeof space)
                ack(false)
              }}
            >
              <option value="project">本项目</option>
              {(!actor.team || actor.admin || space === 'company') && (
                <option value="company">公司共享</option>
              )}
            </select>
          </label>
        </div>
        <button
          className={'ref-drop' + (over ? ' over' : '')}
          onDragOver={(e) => {
            e.preventDefault()
            hover(true)
          }}
          onDragLeave={() => hover(false)}
          onDrop={(e) => {
            e.preventDefault()
            pick([...e.dataTransfer.files])
          }}
          onClick={() => fileInput.current?.click()}
        >
          {f ? <FileText size={24} /> : <FileUp size={25} />}
          <span>
            <b>{f ? f.name : '选择或拖入' + (structured ? '字典表格' : '文档')}</b>
            <small>
              {f
                ? sizes(f.size) +
                  (files.length > 1 ? ' · 还有 ' + (files.length - 1) + ' 份待确认' : ' · 点击可更换')
                : structured
                  ? 'XLSX 或 CSV ≤ 16 MiB'
                  : 'PDF、Excel、CSV ≤ 16 MiB · Word ≤ 2 MiB · TXT、MD ≤ 8 MiB'}
            </small>
          </span>
        </button>
        <input
          hidden
          ref={fileInput}
          multiple={!parent}
          type="file"
          accept={expected}
          aria-label="选择知识原件"
          onChange={(e) => {
            pick(Array.from(e.currentTarget.files || []))
            e.currentTarget.value = ''
          }}
        />
        {entered.length > 0 && (
          <small>已存 {entered.length} 份草稿。请分别核对剩余原件的标题、版本和范围。</small>
        )}
        {structured && (
          <div className="ref-line">
            <button className="ref-link" onClick={() => c.download('template').catch((e) => fail(e.message))}>
              <Download size={14} />
              下载空白模板
            </button>
            <button
              className="ref-link"
              onClick={() => c.download('template', { example: true }).catch((e) => fail(e.message))}
            >
              合成字典示例
            </button>
            <small>可含表定义、字段字典和表间关系。联合键按次序用逗号分隔。</small>
          </div>
        )}
        <div className="ref-form">
          {attr('title', '资料名称', '通常沿用原件名', 180)}
          {attr('release', m.kind === 'regulation' ? '发文文号或版本' : '原件版本', '按原件填写', 90)}
          {m.kind === 'dictionary' ? (
            <>
              {attr('vendor', '系统厂商', '提供方', 80)}
              {attr('system', '系统名称', '如 信贷核心')}
              {space === 'project' && attr('institution', '金融机构（可选）', '客户专属字典仅在项目内使用')}
            </>
          ) : m.kind === 'regulation' ? (
            <>
              <label>
                监管机构
                <select value={m.agency} onChange={(e) => choice({ agency: e.target.value })}>
                  {agencies.map((v) => (
                    <option key={v}>{v}</option>
                  ))}
                </select>
              </label>
              {attr('regime', '报送制度', '按业务归类')}
              {attr('issuer', '发文单位' + (hasOrg ? '' : '（可选）'), '按落款填写', 120)}
              {attr('region', '适用辖区' + (needsArea ? '' : '（可选）'), '省、市或辖区', 70)}
            </>
          ) : (
            <>
              {attr('product', '产品线', '按产品名称填写')}
              {attr('module', '产品模块', '按手册封面填写')}
            </>
          )}
          <label>
            适用起始日（可选）
            <input type="date" value={m.first} onChange={(e) => choice({ first: e.target.value })} />
          </label>
          <label>
            适用截止日（可选）
            <input type="date" value={m.last} onChange={(e) => choice({ last: e.target.value })} />
          </label>
          <label className="ref-span">
            业务主题（可选）
            <input
              value={topics}
              onChange={(e) => editTopics(e.target.value)}
              placeholder="最多 24 项，用逗号分隔，同一主题会关联不同资料"
            />
          </label>
        </div>
        {pdf && (
          <>
            <div className="ref-line">
              <label className="ref-flag">
                <input
                  type="checkbox"
                  disabled={!runtime.ready}
                  checked={manual}
                  onChange={(e) => toggle(e.target.checked)}
                />
                使用客户端页文
              </label>
              <small>
                {manual
                  ? '逐页提取，有需要时可手工修订。'
                  : 'PageIndex Flash ' + runtime.version + ' 将在沙箱离线建树。'}
              </small>
              {manual && (
                <button className="ref-secondary" onClick={parse}>
                  <ScanText size={14} />
                  提取页文
                </button>
              )}
            </div>
            {manual && raw && (
              <>
                <div className="ref-line">
                  <select aria-label="校对原页" value={pos} onChange={(e) => select(Number(e.target.value))}>
                    {raw.pages.map((p, i) => (
                      <option key={i} value={i}>
                        第 {i + 1} 页 ·{' '}
                        {p.edited
                          ? '手工修订'
                          : p.method === 'ocr'
                            ? '本机 OCR'
                            : p.text
                              ? '文字层'
                              : '空白待核'}
                      </option>
                    ))}
                  </select>
                  <small>
                    共 {raw.pages.length} 页，{raw.pages.filter((v) => !v.text.trim()).length} 页无文字
                  </small>
                </div>
                <textarea
                  rows={7}
                  aria-label="校对页文"
                  value={raw.pages[pos].text}
                  onChange={(e) => {
                    data({
                      ...raw,
                      pages: raw.pages.map((v, i) =>
                        i === pos ? { ...v, text: e.target.value, edited: true } : v,
                      ),
                    })
                    accept(false)
                  }}
                />
                <Hints lines={raw.pages[pos].warnings} />
                {!window.regpilotOCR && raw.pages.some((page) => !page.text.trim()) && (
                  <small>当前环境没有本机识别。空白页请手工补录文字，或改用打包的 Mac 客户端后再识别。</small>
                )}
                <label className="ref-flag">
                  <input type="checkbox" checked={accepted} onChange={(e) => accept(e.target.checked)} />
                  已对照原件核实提取页文、空白页和识别结果
                </label>
              </>
            )}
          </>
        )}
        {space === 'company' && (
          <label className="ref-flag">
            <input type="checkbox" checked={shared} onChange={(e) => ack(e.target.checked)} />
            原件已获授权，可供团队所有项目查阅，已检查无客户专属内容或敏感信息。
          </label>
        )}
      </fieldset>
    </Overlay>
  )
}
