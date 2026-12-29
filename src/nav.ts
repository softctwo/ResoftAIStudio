/** 工作台左侧导航的页面顺序与图标。作者：张彦龙 */
import {
  BookOpen,
  BookOpenCheck,
  Box,
  CircleAlert,
  ClipboardList,
  CodeXml,
  Cpu,
  FileSearch2,
  FlaskConical,
  Folder,
  GitCompareArrows,
  House,
  Layers3,
  LibraryBig,
  ListChecks,
  ListTodo,
  MessagesSquare,
  Rocket,
  ShieldCheck,
  UsersRound,
} from 'lucide-react'
import { groups } from './domain'

export const pages = [
  '工作台',
  '任务中心',
  '项目资产',
  ...Object.keys(groups),
  '问题台账',
  '交付经验库',
  '产品需求池',
]

export const navIcons = [
  House,
  ClipboardList,
  Folder,
  BookOpen,
  CodeXml,
  FlaskConical,
  Layers3,
  ShieldCheck,
  Box,
  Rocket,
  CircleAlert,
  LibraryBig,
  ListTodo,
  GitCompareArrows,
  UsersRound,
  MessagesSquare,
  ListChecks,
  FileSearch2,
  BookOpenCheck,
  Cpu,
]

export const extraNav = [
  '交付批次',
  '需求访谈',
  '质量规则',
  '差异调查',
  '补录台账',
  '团队与审计',
  '模型与语音',
]
