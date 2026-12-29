/** 客户项目关闭正式问题的团队模式提示。作者：张彦龙 */

export const CLOSE_TEAM =
  '客户项目关闭正式问题须启用团队模式，并由另一位成员核实。单机模式可登记、复测和重新打开，但不能关闭正式问题。'

export function standaloneCloseBlocked(team: boolean, project: string) {
  return !team && project !== 'huadong'
}
