import { useRef, useState } from 'react'
import { ArrowLeft, ArrowRight, Check, FileUp, Trash2, Database } from 'lucide-react'
import { Overlay, Spinner } from './common'
import { useAccess } from './Access'
import { customer, infer, columnNames, type Preview, type Config, type Snapshot } from './customer'
import { batchApi, uploadFile, sourceFor, type Sample, type Source } from './batch'
import { exportFile } from './extract'
import { Findings } from './CustomerImport'
import './customer-batch.css'

type Slot = {
  title: string
  key: string
  headers: string[]
  config: Config & { split: boolean }
  header: number
  error: string
}
type Report = {
  token: string
  items: (Preview & { item: number; split?: boolean })[]
  summary: Snapshot & { changed: number }
}
type Result = { items: { id: string; duplicate?: boolean }[] }
type Props = {
  project: string
  actor: string
  systems: string[]
  close: () => void
  saved: (id: string, count: number) => void
}
function valid(s: Slot) {
  const v = s.config,
    c = v.columns
  const values = Object.values(c).filter(Boolean)
  return (
    !s.error &&
    s.header === v.source.header &&
    !!(v.split ? c.system : v.system.trim()) &&
    !!c.field &&
    !!c.type &&
    !!(v.fixed.trim() || c.table) &&
    !(v.fixed.trim() && c.table) &&
    new Set(values).size === values.length
  )
}
export default function CustomerBatch({ project, actor, systems, close, saved }: Props) {
  const auth = useAccess()
  const ref = useRef<HTMLInputElement>(null)
  const [slots, list] = useState<Slot[]>([])
  const [progress, work] = useState(''),
    [error, fail] = useState('')
  const [index, choose] = useState(0),
    [cursor, view] = useState(0)
  const [report, show] = useState<Report>(),
    [approved, confirm] = useState(false)
  const [removed, allow] = useState<string[]>([]),
    [note, setNote] = useState('')
  const [operator, identify] = useState(auth.team ? auth.name || '' : actor)
  const item = slots[index],
    cfg = item?.config
  const configs = slots.map((s) => s.config)
  const bad = slots.filter((s) => !valid(s))
  const active = report?.items[cursor]
  const pending = report?.items.filter((v) => v.summary.removed && !removed.includes(v.system)) || []
  const alter = (v: Partial<Slot>) => {
    list(slots.map((s, n) => (n === index ? { ...s, ...v } : s)))
    fail('')
  }
  const update = (v: Partial<Slot['config']>) => alter({ config: { ...cfg, ...v } })
  const canSave =
    report &&
    !progress &&
    !!operator.trim() &&
    !!report.summary.changed &&
    !report.summary.invalid &&
    approved &&
    !pending.length
  async function read(slot: Slot) {
    const source = { ...slot.config.source, header: slot.header }
    try {
      const x = await batchApi<Sample>(project, 'preview', { source })
      const columns = infer(x.headers)
      return {
        ...slot,
        headers: x.headers,
        config: {
          ...slot.config,
          columns,
          source: x.source,
          split: !!columns.system,
          fillDown: false,
          fixed: '',
        },
        error: '',
      }
    } catch (e) {
      return { ...slot, error: (e as Error).message }
    }
  }
  async function receive(files: File[]) {
    if (progress || !files.length) return
    if (files.length > 24) {
      fail('每次最多选择 24 份原件')
      return
    }
    const result = slots.slice()
    const errors: string[] = []
    const before = result.length
    for (const [i, f] of files.entries()) {
      if (result.length >= 24) {
        errors.push('已达到 24 份上限，后续文件尚未加入。')
        break
      }
      const tag = i + 1 + ' / ' + files.length + '　' + f.name
      work('登记材料 ' + tag)
      try {
        const doc = await uploadFile(project, f, (n) => work('上传 ' + n + '%　' + tag))
        const pages: Source[] = doc.sheets.length
          ? doc.sheets.map((s) => ({ ...sourceFor(doc), sheet: s.name, header: s.header }))
          : [sourceFor(doc)]
        for (const source of pages) {
          if (result.length >= 24) {
            errors.push('已达到 24 份工作表上限，后续页签尚未加入。')
            break
          }
          const key = JSON.stringify([doc.sha, source.sheet])
          if (result.some((r) => r.key === key)) {
            errors.push(f.name + ' ' + source.sheet + ' 已加入')
            continue
          }
          const system = (
            pages.length > 1
              ? source.sheet
              : f.name
                  .replace(/\.[^.]+$/, '')
                  .replace(/^(?:\d+[-_. ])/, '')
                  .replace(/[-_. ]*(?:数据)?字典$/, '')
          ).slice(0, 64)
          const title = f.name + (source.sheet ? ' · ' + source.sheet : '')
          work('核对表头 ' + title)
          result.push(
            await read({
              key,
              title,
              header: source.header,
              config: { source, system, columns: {}, split: false, fillDown: false, fixed: '' },
              headers: [],
              error: '',
            }),
          )
        }
      } catch (e) {
        errors.push(f.name + ' · ' + (e as Error).message)
      }
    }
    list(result)
    choose(Math.max(0, Math.min(before, result.length - 1)))
    fail(errors.join('　'))
    work('')
  }
  async function rebind() {
    work('重新读取表头')
    alter(await read(item))
    work('')
  }
  async function preview() {
    if (progress || !slots.length || bad.length) return
    work('核实材料、字段定义及系统基线')
    fail('')
    try {
      const response = await customer<Report>(project, 'batchPreview', { items: configs })
      show(response)
      confirm(false)
      allow([])
      view(
        Math.max(
          0,
          response.items.findIndex((v) => v.summary.invalid || v.summary.removed || v.summary.high),
        ),
      )
    } catch (e) {
      fail((e as Error).message)
    } finally {
      work('')
    }
  }
  async function submit() {
    if (!report || !canSave) return
    work('复核原件和基线，归档全部变化')
    fail('')
    try {
      const result = await customer<Result>(project, 'batchSave', {
        token: report.token,
        confirmed: approved,
        items: configs,
        acceptRemovedFor: removed,
        actor: operator,
        note,
      })
      saved(result.items.find((v) => !v.duplicate)!.id, report.summary.changed)
    } catch (e) {
      fail((e as Error).message)
    } finally {
      work('')
    }
  }
  return (
    <Overlay
      size="cb-dialog md-import"
      title={
        <>
          <Database size={18} />
          批量登记系统字典
        </>
      }
      onClose={() => {
        if (!progress) close()
      }}
      footer={
        <>
          <span role={error ? 'alert' : undefined} className={error ? 'md-danger' : ''}>
            {progress ||
              error ||
              (report
                ? report.summary.invalid
                  ? '请先修复阻断项'
                  : pending.length
                    ? pending.length + ' 个系统待确认移除'
                    : report.summary.changed +
                      ' 个系统将归档，' +
                      (report.items.length - report.summary.changed) +
                      ' 个无变化'
                : bad.length
                  ? bad.length + ' 份待核对列名'
                  : slots.length + ' / 24 份字典')}
          </span>
          {report ? (
            <>
              <button
                className="secondary"
                disabled={!!progress}
                onClick={() => {
                  show(undefined)
                  fail('')
                }}
              >
                <ArrowLeft size={16} />
                核对列名
              </button>
              <button className="primary" onClick={submit} disabled={!canSave}>
                {progress ? <Spinner /> : <Check size={16} />}确认批量归档
              </button>
            </>
          ) : (
            <>
              <button className="secondary" onClick={close} disabled={!!progress}>
                取消
              </button>
              <button
                className="primary"
                disabled={!!progress || !slots.length || !!bad.length}
                onClick={preview}
              >
                {progress ? <Spinner /> : <ArrowRight size={16} />}预检全部字典
              </button>
            </>
          )}
        </>
      }
    >
      <fieldset className="cb-root" disabled={!!progress}>
        {!report ? (
          <>
            <div className="cb-head">
              <div>
                <b>核实项目源系统与物理列</b>
                <small>
                  支持多份 CSV、多页 Excel 或按源系统列拆分。每个系统提供一份全量字典，单批不超过 20 万字段。
                </small>
              </div>
              <button
                className="link"
                onClick={async () => {
                  work('生成五系统演练')
                  try {
                    await exportFile(project, 'blendLab', {})
                  } catch (e) {
                    fail((e as Error).message)
                  } finally {
                    work('')
                  }
                }}
              >
                下载五系统练习
              </button>
              <button
                className="secondary"
                onClick={() => ref.current?.click()}
                disabled={slots.length >= 24}
              >
                <FileUp size={16} />
                {slots.length ? '继续添加' : '选择字典文件'}
              </button>
              <input
                type="file"
                aria-label="批量字典原件"
                ref={ref}
                hidden
                multiple
                accept=".csv,.tsv,.txt,.dat,.xlsx"
                onChange={(e) => {
                  void receive(Array.from(e.target.files || []))
                  e.target.value = ''
                }}
              />
            </div>
            <p className="bw-note">
              请只上传已获授权的结构定义。上传后原件保存在本项目材料中，移出本次清单不会删除原件。预检不修改字典或
              Mapping。
            </p>

            {!!item && (
              <div className="cb-grid">
                <nav aria-label="字典文件">
                  {slots.map((s, n) => (
                    <button key={s.key} className={n === index ? 'here' : ''} onClick={() => choose(n)}>
                      <b>{s.config.split ? '按源系统拆分' : s.config.system || '待填系统'}</b>
                      <small>{s.title}</small>
                      <small className={valid(s) ? 'cb-ok' : 'md-danger'}>
                        {valid(s)
                          ? '已识别 ' + Object.values(s.config.columns).filter(Boolean).length + ' 列'
                          : '待核对'}
                      </small>
                    </button>
                  ))}
                </nav>
                <div className="cb-form">
                  <div className="cb-head">
                    <b>{item.title}</b>
                    <button
                      className="link"
                      onClick={() => {
                        list(slots.filter((_, n) => n !== index))
                        choose(Math.max(0, index - 1))
                        fail('')
                      }}
                    >
                      <Trash2 size={14} />
                      移出清单
                    </button>
                  </div>
                  <div className="cb-head">
                    <label>
                      系统名称
                      <input
                        aria-label="对应系统名称"
                        disabled={cfg.split}
                        list="cb-systems"
                        value={cfg.split ? '按列自动分组' : cfg.system}
                        maxLength={64}
                        onChange={(e) => update({ system: e.target.value })}
                      />
                    </label>
                    <datalist id="cb-systems">
                      {systems.map((n) => (
                        <option key={n}>{n}</option>
                      ))}
                    </datalist>
                    <label>
                      表头行
                      <input
                        type="number"
                        min={1}
                        max={100}
                        value={item.header || ''}
                        onChange={(e) => alter({ header: Number(e.target.value) })}
                      />
                    </label>
                    <button className="link" onClick={rebind} disabled={item.header < 1 || item.header > 100}>
                      重新识别列
                    </button>
                  </div>
                  {item.error && <p className="md-danger">{item.error}</p>}
                  <div className="cb-columns">
                    {columnNames.map(([key, title]) => (
                      <label key={key}>
                        {title}
                        <select
                          aria-label={'批量字典列 · ' + title}
                          value={cfg.columns[key] || ''}
                          onChange={(e) =>
                            update({
                              columns: { ...cfg.columns, [key]: e.target.value },
                              ...(key === 'system' && !e.target.value ? { split: false } : {}),
                              ...(key === 'table' ? { fixed: '' } : {}),
                            })
                          }
                        >
                          <option value="">
                            {key === 'table' ? '单表另填' : ['field', 'type'].includes(key) ? '必选' : '不取'}
                          </option>
                          {item.headers.map((v) => (
                            <option key={v}>{v}</option>
                          ))}
                        </select>
                      </label>
                    ))}
                    {!cfg.columns.table && (
                      <label>
                        单表名称
                        <input value={cfg.fixed} onChange={(e) => update({ fixed: e.target.value })} />
                      </label>
                    )}
                  </div>
                  {cfg.columns.system && (
                    <label className="cb-check">
                      <input
                        type="checkbox"
                        checked={cfg.split}
                        onChange={(e) => update({ split: e.target.checked, fillDown: false })}
                      />
                      按源系统列拆分，每行均需填全系统和表名
                    </label>
                  )}
                  {!cfg.split && !!cfg.columns.table && (
                    <label className="cb-check">
                      <input
                        type="checkbox"
                        checked={cfg.fillDown}
                        onChange={(e) => update({ fillDown: e.target.checked })}
                      />
                      表名空白时沿用上方表名
                    </label>
                  )}
                  {valid(item) && slots.length > 1 && (
                    <button
                      className="link"
                      onClick={() => {
                        list(
                          slots.map((s) =>
                            s.headers.join('\n') === item.headers.join('\n') && s !== item
                              ? {
                                  ...s,
                                  config: {
                                    ...s.config,
                                    columns: { ...cfg.columns },
                                    split: cfg.split,
                                    fillDown: cfg.fillDown,
                                    fixed: '',
                                  },
                                }
                              : s,
                          ),
                        )
                        fail('')
                      }}
                    >
                      将列对应应用到同表头的其他字典
                    </button>
                  )}
                </div>
              </div>
            )}
          </>
        ) : (
          active && (
            <>
              <div className="cb-head">
                <b>逐系统复核全量定义</b>
                <span>
                  {report.items.length} 个系统　{report.summary.tables} 张表　{report.summary.fields} 个字段　
                  {report.summary.high} 处高风险变更
                </span>
              </div>
              <div className="cb-grid">
                <nav aria-label="字典预检结果">
                  {report.items.map((v, i) => (
                    <button className={i === cursor ? 'here' : ''} key={v.system} onClick={() => view(i)}>
                      <b>
                        {v.system}　V{v.duplicate ? v.version - 1 : v.version}
                      </b>
                      <small>
                        {v.summary.tables} 表 · {v.summary.fields} 字段 · {v.summary.keys} 主键列
                      </small>
                      <small className={v.summary.invalid || v.summary.removed ? 'md-danger' : 'cb-ok'}>
                        {v.summary.invalid
                          ? v.summary.invalid + ' 项阻断'
                          : v.duplicate
                            ? '无变化 · 跳过'
                            : v.summary.removed
                              ? '移除 ' +
                                v.summary.removed +
                                (removed.includes(v.system) ? ' · 已核实' : ' · 待核实')
                              : v.parent
                                ? '待换版'
                                : '首次归档'}
                      </small>
                    </button>
                  ))}
                </nav>
                <div className="cb-form" key={active.system}>
                  <b>
                    {active.system}　·　{slots[active.item - 1].title}
                  </b>
                  <Findings info={active} />
                  {!!active.summary.removed && (
                    <label className="cb-check">
                      <input
                        type="checkbox"
                        checked={removed.includes(active.system)}
                        onChange={(e) =>
                          allow(
                            e.target.checked
                              ? [...removed, active.system]
                              : removed.filter((s) => s !== active.system),
                          )
                        }
                      />
                      已逐项核实 {active.system} 移除的 {active.summary.removed} 个字段，确认全量替换
                    </label>
                  )}
                </div>
              </div>
              <div className="cb-head">
                <label>
                  登记人
                  <input
                    maxLength={40}
                    value={operator}
                    disabled={auth.team}
                    onChange={(e) => identify(e.target.value)}
                  />
                </label>
                <label>
                  本批说明
                  <input
                    maxLength={240}
                    value={note}
                    placeholder="如源系统清单、行方确认单或批次"
                    onChange={(e) => setNote(e.target.value)}
                  />
                </label>
              </div>
              <label className="cb-check">
                <input type="checkbox" checked={approved} onChange={(e) => confirm(e.target.checked)} />
                已获授权并核实各系统的全量范围、主键和版本。所有变化一起归档，失败时不写入任何字典版本。
              </label>
            </>
          )
        )}
      </fieldset>
    </Overlay>
  )
}
