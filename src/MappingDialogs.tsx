/** Mapping 保存、验证与新增对话框。作者：张彦龙 */
import { Overlay } from './common'
import { mappingCreateDisabled, mappingRunDisabled, mappingToggleRule } from './mappingDialogRules'
import type { Book, CanonicalField, Row, Sheet } from './mappingBook'

export function MappingDialogs({
  creating,
  create,
  scenario,
  scenarioName,
  physical,
  physicalName,
  subject,
  subjectName,
  table,
  tables,
  newGroup,
  dialog,
  setDialog,
  busy,
  save,
  execute,
  selectedRules,
  setSelectedRules,
  count,
  setCount,
  date,
  book,
  setBook,
  mark,
  note,
  setNote,
  scene,
  canonical,
  eligible,
  requiredCount,
  next,
  setNext,
  check,
  error,
}: {
  creating: string
  create: (value: string) => void
  scenario: string
  scenarioName: (value: string) => void
  physical: string
  physicalName: (value: string) => void
  subject: string
  subjectName: (value: string) => void
  table?: Row
  tables?: Sheet
  newGroup: () => void
  dialog: string
  setDialog: (value: string) => void
  busy: string
  save: () => void
  execute: () => void
  selectedRules: number[]
  setSelectedRules: (value: number[]) => void
  count: string
  setCount: (value: string) => void
  date: string
  book: Book
  setBook: (book: Book) => void
  mark: (dirty: boolean) => void
  note: string
  setNote: (value: string) => void
  scene?: Row
  canonical: CanonicalField[]
  eligible: number
  requiredCount: number
  next: boolean
  setNext: (value: boolean) => void
  check?: { eligible: number[] }
  error: string
}) {
  return (
    <>
      {creating && (
        <Overlay
          title={creating}
          onClose={() => create('')}
          footer={
            <button
              className="primary"
              disabled={mappingCreateDisabled(creating, scenario, physical, subject, tables)}
              onClick={newGroup}
            >
              确认新增
            </button>
          }
        >
          {creating === '新增目标表' ? (
            <>
              <label className="field">
                目标表中文名
                <input value={subject} onChange={(e) => subjectName(e.target.value)} />
              </label>
              <label className="field">
                物理表名（不可重复）
                <input value={physical} onChange={(e) => physicalName(e.target.value)} />
              </label>
            </>
          ) : (
            <div className="hint">将沿用「{table?.v[2]}」的目标字段，另建一组取数配置。</div>
          )}
          <label className="field">
            取数场景名称
            <input value={scenario} onChange={(e) => scenarioName(e.target.value)} />
          </label>
        </Overlay>
      )}
      {dialog && (
        <Overlay
          title={dialog}
          onClose={() => setDialog('')}
          footer={
            <>
              <button className="secondary" onClick={() => setDialog('')}>
                取消
              </button>
              {dialog === '保存版本' ? (
                <button className="primary" disabled={!!busy} onClick={save}>
                  {busy || '确认保存'}
                </button>
              ) : (
                <button
                  className="primary"
                  disabled={mappingRunDisabled(selectedRules, count, date)}
                  onClick={execute}
                >
                  运行 {selectedRules.length} 个字段
                </button>
              )}
            </>
          }
        >
          {dialog === '保存版本' ? (
            <>
              <label className="field">
                工作簿名称
                <input
                  value={book.name}
                  onChange={(e) => {
                    setBook({ ...book, name: e.target.value })
                    mark(true)
                  }}
                />
              </label>
              <label className="field">
                变更说明
                <input
                  value={note}
                  onChange={(e) => setNote(e.target.value)}
                  maxLength={160}
                  placeholder="本次调整的字段和取数口径"
                />
              </label>
            </>
          ) : (
            <>
              <div className="hint">
                {scene?.v[2]} · 仅验证字段投影。{canonical.length - eligible}{' '}
                个待完善字段和书面过滤条件不执行。源类型缺失时按目标类型和规则推断。
              </div>
              <label className="field">
                每表造数行数
                <input
                  type="number"
                  value={count}
                  min="1"
                  max="500"
                  onChange={(e) => setCount(e.target.value)}
                />
              </label>
              <label className="mp-option">
                <input
                  type="checkbox"
                  disabled={!requiredCount}
                  checked={next && !!requiredCount}
                  onChange={(e) => setNext(e.target.checked)}
                />
                继续监管数据测试（生成 {Math.min(48, requiredCount)} 条必填规则，最多 48 条）
              </label>
              {canonical.map((c) => (
                <label className="mp-option" key={c.row.rowNo}>
                  <input
                    type="checkbox"
                    disabled={!check?.eligible.includes(c.row.rowNo)}
                    checked={selectedRules.includes(c.row.rowNo)}
                    onChange={(e) =>
                      setSelectedRules(mappingToggleRule(selectedRules, c.row.rowNo, e.target.checked))
                    }
                  />
                  {c.row.targetName} · {c.row.targetField}
                  <small>{c.row.rule || '待完善'}</small>
                </label>
              ))}
            </>
          )}
          {error && <div className="form-error">{error}</div>}
        </Overlay>
      )}
    </>
  )
}
