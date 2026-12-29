import { useEffect, useState } from 'react'
import { Package, RotateCcw, Upload } from 'lucide-react'
import { releaseApi } from './release'
import { useAccess } from './Access'
import { Spinner } from './common'

type Item = {
  version: string
  kind: string
  name: string
  sha256: string
  bytes: number
  created: number
  actor: string
  sample: number
}
type Inventory = {
  items: Item[]
  current: string
  previous: string
  kinds: Record<string, string>
}

async function encode(file: File) {
  if (file.size > 16 * 1024 * 1024) throw Error('工程包最大为 16 MB')
  const buffer = await file.arrayBuffer()
  const bytes = new Uint8Array(buffer)
  let binary = ''
  for (const value of bytes) binary += String.fromCharCode(value)
  return btoa(binary)
}

export function PackageRelease({
  project,
  actor,
  launch,
  reload,
  tick,
}: {
  project: string
  actor: string
  launch: (action: string, version: string) => void
  reload: () => void
  tick: number
}) {
  const access = useAccess(),
    can = access.can('deploy')
  const [data, show] = useState<Inventory>()
  const [version, setVersion] = useState('1.0.0')
  const [kind, setKind] = useState('extract')
  const [error, fail] = useState('')
  const [busy, wait] = useState('')
  const refresh = () =>
    releaseApi<Inventory>(project, 'pkgList')
      .then((row) => {
        show(row)
        fail('')
      })
      .catch((e) => fail((e as Error).message))
  useEffect(() => {
    void refresh()
  }, [project, tick])
  async function save(sample: boolean, file?: File) {
    wait(sample ? 'sample' : 'upload')
    fail('')
    try {
      await releaseApi(project, 'pkgReg', {
        version,
        kind,
        actor,
        sample,
        name: file?.name || 'package.zip',
        encoded: file ? await encode(file) : '',
      })
      await refresh()
      reload()
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait('')
    }
  }
  return (
    <section className="card">
      <div className="rl-line">
        <h2>
          <Package size={19} />
          取数工程包
        </h2>
        <span className={'rl-state ' + (data?.current ? 'good' : '')}>
          {data?.current ? '活动版本 ' + data.current : '尚未发布'}
        </span>
      </div>
      <p>
        登记已经生成的取数工程或作业包，预检只核对本机文件摘要。确认后切换活动版本并留下回执。不连接客户库，也不保存口令。
      </p>
      {error && (
        <div role="alert" className="form-error">
          {error}
        </div>
      )}
      {!data ? (
        !error && <Spinner />
      ) : (
        <>
          <div className="rl-build">
            <div>
              <b>{data.current ? '当前 ' + data.current : '还没有活动工程包'}</b>
              <small>上版 {data.previous || '无'}　·　已登记 {data.items.length} 个版本</small>
            </div>
          </div>
          {can && (
            <div className="rl-fields">
              <label>
                登记版本
                <input
                  aria-label="工程包版本"
                  maxLength={45}
                  value={version}
                  onChange={(e) => setVersion(e.target.value)}
                />
              </label>
              <label>
                包类型
                <select aria-label="工程包类型" value={kind} onChange={(e) => setKind(e.target.value)}>
                  <option value="extract">取数工程</option>
                  <option value="job">作业包</option>
                </select>
              </label>
              <label>
                上传工程包
                <input
                  aria-label="上传工程包"
                  type="file"
                  accept=".zip,application/zip"
                  onChange={(e) => {
                    const file = e.target.files?.[0]
                    if (file) void save(false, file)
                  }}
                />
              </label>
            </div>
          )}
          <div className="rl-buttons">
            {can && (
              <button className="secondary" disabled={!!busy} onClick={() => void save(true)}>
                {busy === 'sample' ? <Spinner /> : <Upload size={15} />}
                登记合成工程包
              </button>
            )}
            {can && data.items.some((item) => item.version === version) && (
              <button className="primary" onClick={() => launch('发布', version)}>
                预检工程包
              </button>
            )}
            {can && data.previous && (
              <button className="secondary" onClick={() => launch('回滚', data.previous)}>
                <RotateCcw size={15} />
                回退至 {data.previous}
              </button>
            )}
          </div>
          {!!data.items.length && (
            <div className="rl-scroll">
              <table>
                <thead>
                  <tr>
                    {['版本', '类型', '摘要', '登记人'].map((label) => (
                      <th key={label}>{label}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {data.items.map((item) => (
                    <tr key={item.version}>
                      <td>{item.version}</td>
                      <td>
                        {data.kinds[item.kind] || item.kind}
                        {item.sample ? ' · 合成' : ''}
                      </td>
                      <td>
                        <code>{item.sha256.slice(0, 12)}</code>
                      </td>
                      <td>{item.actor}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
    </section>
  )
}
