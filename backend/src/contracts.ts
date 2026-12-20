// 管理页与服务端共享的数据结构。浏览器通过类型导入使用，不加载 Node 模块。
export type Kind = 'ide' | 'library'
export interface Requirements {
  manifest_version: number
  api_version: string
  ide_version: string
}
export interface Release extends Partial<Requirements> {
  kind: Kind
  key: string
  name: string
  version: string
  notes: string
  sha256: string
  size: number
  active?: boolean
}
export interface Library {
  key: string
  name: string
  builtin?: string
  description?: string
  highest?: string
  published?: string
}
export interface Feedback {
  category: string
  body: string
  contact?: string
}
export interface Reply {
  ticket: string
  status: string
  reply: string
}
export interface Ticket extends Feedback, Reply {
  created: string
  updated: string
}
export interface Dashboard {
  counts: Record<string, number>
  states: string[]
  page: number
  total: number
  tickets: Ticket[]
  releases: Release[]
  latest: Release[]
  libraries: Library[]
}
export interface Visibility {
  key: string
  version: string
  active: boolean
}
export interface Publication {
  key: string
  version: string
  notes?: string
}
export interface Manifest extends Partial<Requirements> {
  id: string
  name?: string
  version: string
  kind?: string
  documentation?: string
  description?: string
  component_runtime?: string
  component_adapter?: string
  symbol_index?: string
  headers?: string[]
  sources?: string[]
  files?: string[]
  libraries?: string[]
  runtime_files?: string[]
  include_dirs?: string[]
  library_dirs?: string[]
}

export interface DashboardQuery {
  page?: number
  status?: string
}

export interface AdminRequests {
  dashboard: DashboardQuery
  visibility: Visibility
  respond: Reply
  'publish/library': File
  'publish/ide': File
}
export interface AdminResults {
  dashboard: Dashboard
  visibility: { ok: boolean }
  respond: { ok: boolean }
  'publish/library': Release
  'publish/ide': Release
}
