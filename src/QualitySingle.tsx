import { useEffect, useRef, useState } from 'react'
import { FileCheck2, FileSearch, LockKeyhole } from 'lucide-react'
import { Spinner } from './common'
import { count, uploadFile, type Material, type Sample } from './batch'
import { defaults, spec, type WireSource } from './wire'
import { units, pads, where } from './fixed'
import { SourceSample } from './QualityWire'
import { qa, type Config, type SingleFile, type SingleReport, type SingleOriginal } from './quality'
import { wireSpec, type WireCheck, type WirePack } from './wireSpec'
import WireSourceCard from './WireSourceCard'
import './wire.css'
import './quality-single.css'

export type SinglePreview = { doc: Material; single: SingleFile; sample: Sample; demo: boolean }
const methods = { xml: 'XML', plain: '分隔报文', fixed: '定长报文', table: '表格' }

export function SingleBasis({ cfg, report }: { cfg: Config; report?: SingleReport }) {
  const t = cfg.single
  if (!t || !report) return null
  const control = report.controls
  const xml = control && !Array.isArray(control) ? control : null
  const fixed = Array.isArray(control) ? control : []
  const layout = cfg.source as WireSource
  return (
    <div className="qw-basis qs-basis">
      <header>
        <FileCheck2 size={16} />
        <strong>单份报文 · {methods[t.method]}</strong>
        <span>{t.date}</span>
      </header>
      <div className="qw-labels">
        <span>
          全件 {count(report.rows)} 笔 · {cfg.headers.length} 列
        </span>
        {xml?.count && <span>声明 {xml.count.value} 笔吻合</span>}
        {xml?.day && <span>报告日 {xml.day.value} 吻合</span>}
        {fixed.map((c) => (
          <span key={c.kind}>
            {where[c.kind]} {count(c.rows)} 笔吻合{c.date && ' · ' + c.date}
          </span>
        ))}
        {!fixed.length && !xml?.count && <span className="qs-attn">未核对文件声明笔数</span>}
        {!fixed.some((c) => c.date) && !xml?.day && <span className="qs-attn">未核对文件级报告日</span>}
      </div>
      <details>
        <summary>解析依据与适用范围</summary>
        <small>
          {spec(layout)} · {t.encoding.toUpperCase()}
        </small>
        {layout.xml?.inherit?.map((v) => (
          <small key={v}>上级字段　{v}</small>
        ))}
        <small>解析约定 SHA-256　{t.contract}</small>
        <small>
          按原单位检查。报告日和声明笔数只核对已指定的控制项。逐笔日期和机构范围按计划执行。未与历史报送比对。
        </small>
      </details>
    </div>
  )
}

export function SinglePosition({ original, field }: { original?: SingleOriginal; field: string }) {
  if (!original) return null
  if (original.method === 'xml') {
    const pos = original.fields.find((x) => x.name === field)
    return pos ? (
      <small className="qs-location">
        第 {pos.line} 行第 {pos.col} 列 · {pos.path}
      </small>
    ) : null
  }
  const pos = original.fields.find((x) => x.name === field)
  return pos ? (
    <small className="qs-location">
      {pos.start} – {pos.end} {units[original.unit]} · {pads[pos.pad]}
      <br />
      原文　<code>{pos.raw.replaceAll(' ', '␠')}</code>
    </small>
  ) : null
}

export function SingleSource({
  project,
  docs,
  previous,
  copy,
  day,
  value,
  reset,
  receive,
  remember,
  loading,
}: {
  project: string
  docs: Material[]
  previous?: Config
  copy?: Config
  day?: string
  value?: SinglePreview
  reset: () => void
  receive: (v: SinglePreview) => void
  remember: (v: Material) => void
  loading: (b: boolean) => void
}) {
  const initial = previous?.single ? previous : copy?.single ? copy : undefined
  const locked = !!previous?.single
  const [date, change] = useState(value?.single.date || previous?.single?.date || day || '')
  const [source, edit] = useState<WireSource>(() =>
    value
      ? (value.sample.source as WireSource)
      : initial
        ? { ...(initial.source as WireSource), id: '' }
        : defaults(),
  )
  const [reuse, keep] = useState(!!initial)
  const sampleRef = useRef<HTMLDivElement>(null)
  const [progress, wait] = useState('')
  const [error, fail] = useState('')
  const [formatPack, setFormatPack] = useState<WirePack>()
  const [formatCheck, setFormatCheck] = useState<WireCheck>()
  const doc = docs.find((d) => d.id === source.id)
  const busy = !!progress
  useEffect(() => {
    const id = source.formatPack
    if (!id || formatPack?.id === id) return
    let live = true
    wireSpec<WirePack>(project, 'pack', { id })
      .then((loaded) => {
        if (live) setFormatPack(loaded)
      })
      .catch((e) => {
        if (live) fail((e as Error).message)
      })
    return () => {
      live = false
    }
  }, [project, source.formatPack, formatPack?.id])
  useEffect(() => {
    if (!formatPack || !doc) {
      setFormatCheck(undefined)
      return
    }
    let live = true
    setFormatCheck(undefined)
    reset()
    wireSpec<WireCheck>(project, 'validate', {
      id: formatPack.id,
      material: doc.id,
      checkName: false,
    })
      .then((checked) => {
        if (!live) return
        setFormatCheck(checked)
        if (!checked.ok) reset()
      })
      .catch((e) => {
        if (!live) return
        reset()
        fail((e as Error).message)
      })
    return () => {
      live = false
    }
  }, [project, formatPack, doc?.id, doc?.sha])
  function patch(v: Partial<WireSource>) {
    reset()
    fail('')
    edit((s) => ({ ...s, ...v }))
  }
  function choose(d?: Material) {
    if (reuse && d && (source.method === 'xml') !== (d.format === 'xml')) {
      fail('原计划与所选文件格式不同，请核实报文版本。')
      return
    }
    reset()
    fail('')
    setFormatCheck(undefined)
    edit(reuse ? { ...source, id: d?.id || '' } : defaults(d))
    if (!reuse && formatPack) applyPack(formatPack)
  }
  function applyPack(pack: WirePack) {
    const layout = pack.structure.layout
    if (layout === 'xml') {
      const record = pack.structure.recordTag || 'record'
      const count = pack.structure.control?.countField
      edit((s) => ({
        ...s,
        method: 'xml',
        formatPack: pack.id,
        xml: {
          record: '/wire/' + record,
          count: count ? '/wire/' + count : '',
          day: '',
        },
      }))
      return
    }
    if (layout === 'delimited') {
      edit((s) => ({
        ...s,
        method: 'plain',
        sep: pack.structure.delimiter || '|',
        header: pack.structure.header ? 1 : s.header,
        names: [],
        terminated: false,
        formatPack: pack.id,
      }))
    }
  }
  function loadFormat(id: string) {
    void act('加载格式校验包', async () => {
      reset()
      const loaded = await wireSpec<WirePack>(project, 'pack', { id })
      setFormatPack(loaded)
      applyPack(loaded)
    })
  }
  async function act(title: string, action: () => Promise<void>) {
    if (busy) return
    fail('')
    wait(title)
    loading(true)
    try {
      await action()
    } catch (e) {
      fail((e as Error).message)
    } finally {
      loading(false)
      wait('')
    }
  }
  function upload(f: File) {
    void act('正在上传', async () => {
      const item = await uploadFile(project, f, (n) => wait('上传 ' + n + '%'), true)
      remember(item)
      choose(item)
    })
  }
  function peek() {
    void act('核实结构', async () => {
      const result = await qa<SinglePreview>(project, 'singlePreview', {
        source: { ...source, single: { date }, formatPack: formatPack?.id || source.formatPack },
      })
      if (result.doc.id !== doc?.id || result.doc.sha !== doc.sha || result.single.date !== date)
        throw Error('原件已变化，请重新试读。')
      if (locked && result.single.contract !== previous?.single?.contract)
        throw Error('结构、编码或报告日与上轮不符，请核实后重新选件。')
      receive(result)
      requestAnimationFrame(() => sampleRef.current?.scrollIntoView({ block: 'nearest' }))
    })
  }
  return (
    <div className="qw-pick qs-file">
      <div className="qs-top">
        <label>
          报文报告日
          <input
            type="date"
            value={date}
            disabled={locked || busy || !!day}
            onChange={(e) => {
              change(e.target.value)
              reset()
              fail('')
            }}
          />
        </label>
        <div>
          {locked ? (
            <>
              <LockKeyhole size={14} /> 沿用上轮的结构、报告日和检查计划。请更换报文原件。
            </>
          ) : reuse ? (
            <>
              已带入「{copy?.name}」的解析结构。
              <button
                className="link"
                disabled={busy}
                onClick={() => {
                  keep(false)
                  reset()
                  edit(defaults(doc))
                  fail('')
                }}
              >
                重设结构
              </button>
            </>
          ) : (
            <>
              尚无历史基准时，可用一份原件检查数据质量。
              {day ? '报告日沿用当前规则。' : '请填写本次送测的报告日。'}
            </>
          )}
        </div>
      </div>
      <div className="qs-format">
        <p>
          单份报文的字段规则不能代替格式校验。可一键加载合成 EAST 或一表通示例校验包；缺控制记录或笔数不符时直接阻断。示例包不代表监管报文格式。
        </p>
        <div className="qs-format-actions">
          <button className="secondary" disabled={busy} onClick={() => loadFormat('east-example')}>
            一键加载合成 EAST 示例校验包
          </button>
          <button className="secondary" disabled={busy} onClick={() => loadFormat('ybt-example')}>
            一键加载合成一表通示例校验包
          </button>
        </div>
        {formatPack && (
          <small>
            已加载 {formatPack.title}。{formatPack.disclaimer}
          </small>
        )}
        {formatCheck && (
          <div className={formatCheck.ok ? 'qs-format-ok' : 'mt-alert'} role={formatCheck.ok ? 'status' : 'alert'}>
            {formatCheck.ok
              ? `格式校验通过 · ${formatCheck.records} 笔`
              : '格式校验未通过，已阻断。' + formatCheck.issues.map((item) => item.message).join('；')}
          </div>
        )}
      </div>
      <fieldset disabled={busy} className="qs-source">
        <WireSourceCard
          key={(reuse ? 'keep' : 'new') + source.id}
          side="left"
          project={project}
          docs={docs}
          doc={doc}
          source={source}
          other={defaults()}
          choose={choose}
          drop={upload}
          busy={busy}
          edit={patch}
          retest={locked}
        />
      </fieldset>
      <div className="qa-bar">
        <small>
          {value
            ? '试读前 ' + value.sample.rows.length + ' 笔，每值至多 240 字。预检时核实完整文件。'
            : '选择文件，核对解析结构后试读。金额沿用原单位。'}
        </small>
        <button
          className="secondary"
          disabled={
            busy ||
            !date ||
            !doc ||
            (source.method === 'xml' && !source.xml?.record) ||
            (!!formatPack && !formatCheck?.ok)
          }
          onClick={peek}
        >
          {busy ? <Spinner /> : <FileSearch size={15} />}
          {progress || '试读单份报文'}
        </button>
      </div>
      {error && (
        <div className="mt-alert" role="alert">
          {error}
        </div>
      )}
      {value && (
        <div className="qw-pick" ref={sampleRef}>
          <SourceSample sample={value.sample} name={value.doc.name} xml={!!value.single.record} />
        </div>
      )}
    </div>
  )
}
