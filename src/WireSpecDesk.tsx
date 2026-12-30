import { useEffect, useRef, useState } from 'react'
import { FileCheck2, KeyRound, ShieldCheck, Upload } from 'lucide-react'
import { Overlay, Spinner } from './common'
import {
  downloadWire,
  encodeWireFile,
  wireSpec,
  type WireCheck,
  type WireGenerated,
  type WireKey,
  type WirePack,
  type WirePackInfo,
} from './wireSpec'
import './wire-spec.css'

export default function WireSpecDesk({ project, close }: { project: string; close: () => void }) {
  const packPicker = useRef<HTMLInputElement>(null)
  const filePicker = useRef<HTMLInputElement>(null)
  const [packs, setPacks] = useState<WirePackInfo[]>([])
  const [pack, setPack] = useState<WirePack>()
  const [imported, setImported] = useState('')
  const [keys, setKeys] = useState<WireKey[]>([])
  const [csv, setCsv] = useState('')
  const [org, setOrg] = useState('0101')
  const [date, setDate] = useState('20261130')
  const [seq, setSeq] = useState('01')
  const [signKey, setSignKey] = useState('')
  const [cipherKey, setCipherKey] = useState('')
  const [generated, setGenerated] = useState<WireGenerated>()
  const [check, setCheck] = useState<WireCheck>()
  const [landed, setLanded] = useState('')
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const errorBox = useRef<HTMLDivElement>(null)
  const resultBox = useRef<HTMLDivElement>(null)
  const epoch = useRef(0)

  const packBody = () => (imported ? { text: imported } : { id: pack?.id })
  useEffect(() => {
    if (error) errorBox.current?.scrollIntoView({ block: 'nearest' })
  }, [error])
  useEffect(() => {
    if (generated) resultBox.current?.scrollIntoView({ block: 'nearest' })
  }, [generated])

  async function refreshKeys() {
    const result = await wireSpec<{ items: WireKey[] }>(project, 'keys')
    setKeys(result.items)
  }

  useEffect(() => {
    let live = true
    wireSpec<{ items: WirePackInfo[] }>(project, 'packs')
      .then((result) => {
        if (live) setPacks(result.items)
      })
      .catch((e) => {
        if (live) setError(e.message)
      })
    wireSpec<{ items: WireKey[] }>(project, 'keys')
      .then((result) => {
        if (live) setKeys(result.items)
      })
      .catch((e) => {
        if (live) setError(e.message)
      })
    return () => {
      live = false
    }
  }, [project])

  async function loadPack(id: string) {
    const ticket = ++epoch.current
    setBusy('读取规范包')
    setError('')
    try {
      const loaded = await wireSpec<WirePack>(project, 'pack', { id })
      if (ticket !== epoch.current) return
      setPack(loaded)
      setImported('')
      setCsv(loaded.sampleCsv)
      setSignKey('')
      setCipherKey('')
      setGenerated(undefined)
      setCheck(undefined)
      setLanded('')
    } catch (e) {
      if (ticket === epoch.current) setError((e as Error).message)
    } finally {
      if (ticket === epoch.current) setBusy('')
    }
  }

  async function importPack(file?: File) {
    if (!file) return
    const ticket = ++epoch.current
    setBusy('导入规范包')
    setError('')
    try {
      if (!/\.json$/i.test(file.name) || file.size > 512 * 1024) throw Error('请使用 512 KB 以内的规范包 JSON')
      const text = await file.text()
      const loaded = await wireSpec<WirePack>(project, 'importPack', { text })
      if (ticket !== epoch.current) return
      setPack(loaded)
      setImported(text)
      setCsv(loaded.sampleCsv)
      setSignKey('')
      setCipherKey('')
      setGenerated(undefined)
      setCheck(undefined)
      setLanded('')
    } catch (e) {
      if (ticket === epoch.current) setError((e as Error).message)
    } finally {
      if (ticket === epoch.current) setBusy('')
    }
  }

  async function makeKey(kind: 'sm2' | 'sm4') {
    const ticket = epoch.current
    const keyId = (kind === 'sm2' ? 'sign-' : 'cipher-') + String(keys.length + 1).padStart(2, '0')
    setBusy('生成本机密钥')
    setError('')
    try {
      await wireSpec(project, 'makeKey', { keyId, kind })
      await refreshKeys()
      if (ticket !== epoch.current) return
      if (kind === 'sm2' && pack?.signature.alg) setSignKey(keyId)
      if (kind === 'sm4' && pack?.encryption.alg) setCipherKey(keyId)
    } catch (e) {
      if (ticket === epoch.current) setError((e as Error).message)
    } finally {
      if (ticket === epoch.current) setBusy('')
    }
  }

  async function generate() {
    if (!pack) throw Error('请先选择规范包')
    const ticket = epoch.current
    setBusy('按规范包生成')
    setError('')
    try {
      const result = await wireSpec<WireGenerated>(project, 'generate', {
        ...packBody(),
        csv,
        org,
        date,
        seq,
        signKey,
        cipherKey,
      })
      if (ticket !== epoch.current) return
      setGenerated(result)
      setCheck(undefined)
      setLanded('')
    } catch (e) {
      if (ticket === epoch.current) setError((e as Error).message)
    } finally {
      if (ticket === epoch.current) setBusy('')
    }
  }

  async function validateArchive(archive?: string, file?: File) {
    if (!pack) throw Error('请先选择规范包')
    const ticket = epoch.current
    setBusy('按规范包校验')
    setError('')
    try {
      const body: Record<string, string | undefined> = { ...packBody(), signKey, cipherKey }
      if (archive) body.archive = archive
      else if (file) {
        body.name = file.name
        body.encoded = await encodeWireFile(file)
      } else throw Error('请选择要校验的报文')
      const result = await wireSpec<WireCheck>(project, 'validate', body)
      if (ticket !== epoch.current) return
      setCheck(result)
    } catch (e) {
      if (ticket === epoch.current) setError((e as Error).message)
    } finally {
      if (ticket === epoch.current) setBusy('')
    }
  }

  async function land() {
    if (!generated) return
    const ticket = epoch.current
    setBusy('本机落地')
    setError('')
    try {
      const receipt = await wireSpec<{ note: string; file: string }>(project, 'land', {
        archive: generated.archive,
        protocol: 'file-drop',
      })
      if (ticket !== epoch.current) return
      setLanded(receipt.note + ' ' + receipt.file)
    } catch (e) {
      if (ticket === epoch.current) setError((e as Error).message)
    } finally {
      if (ticket === epoch.current) setBusy('')
    }
  }

  const sm2 = keys.filter((item) => item.kind === 'sm2')
  const sm4 = keys.filter((item) => item.kind === 'sm4')

  return (
    <Overlay title="报文生成与制度校验" onClose={close} size="results">
      <div className="ws-desk">
        <p>
          生成器和校验器只按导入的报文规范包执行。内置包全部标注为「示例」，不代表监管报文格式。通讯只做本机文件落地，不连接监管或客户系统。
        </p>
        {error && (
          <div className="bw-error" role="alert" ref={errorBox}>
            {error}
          </div>
        )}
        {busy && (
          <div className="qa-line">
            <Spinner />
            {busy}…
          </div>
        )}
        <div className="ws-actions">
          <input
            ref={packPicker}
            type="file"
            hidden
            aria-label="选择报文规范包"
            accept=".json"
            onChange={(e) => {
              void importPack(e.target.files?.[0])
              e.target.value = ''
            }}
          />
          <button className="secondary" onClick={() => packPicker.current?.click()}>
            <Upload size={15} />
            导入规范包
          </button>
          <button className="secondary" disabled={!!busy} onClick={() => void loadPack('east-example')}>
            一键加载合成 EAST 示例校验包
          </button>
          <button className="secondary" disabled={!!busy} onClick={() => void loadPack('ybt-example')}>
            一键加载合成一表通示例校验包
          </button>
        </div>
        <div className="ws-packs">
          {packs.map((item) => (
            <button
              key={item.id}
              className={pack?.id === item.id && !imported ? 'active' : ''}
              onClick={() => void loadPack(item.id)}
            >
              <b>{item.title}</b>
              <small>
                {item.source} · 版本日期 {item.sourceDate} · 包版本 {item.packVersion}
              </small>
            </button>
          ))}
        </div>
        {pack && (
          <>
            <div className="qa-note qa-stack">
              <b>
                {pack.title} · {pack.structure.layout} · {pack.structure.encoding}
              </b>
              <p>{pack.disclaimer}</p>
              <small>
                摘要 {pack.digest.alg || '无'} · 签章 {pack.signature.alg || '无'} · 加密{' '}
                {pack.encryption.alg || '无'} · 命名 {pack.naming.pattern} · 协议 {pack.channel.protocol}
              </small>
            </div>
            <label>
              合成明细 CSV
              <textarea aria-label="合成明细 CSV" rows={6} value={csv} onChange={(e) => setCsv(e.target.value)} />
            </label>
            <div className="ws-grid">
              <label>
                机构号
                <input aria-label="机构号" value={org} onChange={(e) => setOrg(e.target.value)} />
              </label>
              <label>
                报告日
                <input aria-label="报告日" value={date} onChange={(e) => setDate(e.target.value)} />
              </label>
              <label>
                序号
                <input aria-label="序号" value={seq} onChange={(e) => setSeq(e.target.value)} />
              </label>
            </div>
            <div className="ws-keys">
              <div className="ws-key-card">
                <b>
                  <KeyRound size={14} /> 本机密钥
                </b>
                <small>密钥只存在本机密钥链或权限为 600 的本机文件，不入库、不入日志。界面只显示编号和公钥。</small>
                <div className="ws-actions">
                  <button className="secondary" onClick={() => void makeKey('sm2')}>
                    生成 SM2 密钥
                  </button>
                  <button className="secondary" onClick={() => void makeKey('sm4')}>
                    生成 SM4 密钥
                  </button>
                </div>
                <div className="ws-grid">
                  <label>
                    SM2 签章密钥
                    <select aria-label="SM2 签章密钥" value={signKey} onChange={(e) => setSignKey(e.target.value)}>
                      <option value="">不签章</option>
                      {sm2.map((item) => (
                        <option key={item.id} value={item.id}>
                          {item.id}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label>
                    SM4 加密密钥
                    <select
                      aria-label="SM4 加密密钥"
                      value={cipherKey}
                      onChange={(e) => setCipherKey(e.target.value)}
                    >
                      <option value="">不加密</option>
                      {sm4.map((item) => (
                        <option key={item.id} value={item.id}>
                          {item.id}
                        </option>
                      ))}
                    </select>
                  </label>
                </div>
              </div>
            </div>
            <div className="ws-actions">
              <button className="primary" disabled={!!busy} onClick={() => void generate()}>
                <ShieldCheck size={15} />
                按规范包生成
              </button>
              {generated && (
                <>
                  <button
                    className="secondary"
                    onClick={() => {
                      void downloadWire(project, generated.archive).catch((e) => setError((e as Error).message))
                    }}
                  >
                    下载报文包
                  </button>
                  <button className="secondary" onClick={() => void validateArchive(generated.archive)}>
                    <FileCheck2 size={15} />
                    校验刚生成的报文
                  </button>
                  <button className="secondary" onClick={() => void land()}>
                    本机文件落地
                  </button>
                </>
              )}
              <input
                ref={filePicker}
                type="file"
                hidden
                aria-label="选择待校验报文"
                onChange={(e) => {
                  void validateArchive(undefined, e.target.files?.[0])
                  e.target.value = ''
                }}
              />
              <button className="secondary" onClick={() => filePicker.current?.click()}>
                校验外部报文
              </button>
            </div>
            {generated && (
              <div className="qa-note qa-stack" ref={resultBox}>
                <b>
                  已生成 {generated.file} · {generated.records} 笔
                </b>
                <small>
                  来源 {generated.manifest.source} · 版本日期 {generated.manifest.sourceDate}
                  {generated.material ? ` · 已写入项目材料 ${generated.material.name}` : ''}
                  {generated.materialNote ? ` · ${generated.materialNote}` : ''}
                </small>
                {generated.manifest.encrypted && <p>报文已加密，不展示明文预览。</p>}
                {generated.preview && <pre className="ws-preview">{generated.preview}</pre>}
              </div>
            )}
            {landed && <p className="ws-ok">{landed}</p>}
            {check && (
              <div className="qa-note qa-stack">
                <b className={check.ok ? 'ws-ok' : 'ws-bad'}>
                  {check.ok ? '规范包校验通过' : '规范包校验未通过'} · {check.records} 笔
                </b>
                <p>{check.note}</p>
                <div className="ws-issues">
                  {check.issues.map((item, i) => (
                    <small key={i}>
                      {item.level} · {item.message}
                    </small>
                  ))}
                </div>
              </div>
            )}
          </>
        )}
      </div>
    </Overlay>
  )
}
