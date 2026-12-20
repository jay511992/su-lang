import type { Library } from '../src/contracts.js'
// 浏览器和 Node 服务共用数字版本规则，缺少的版本段按零处理。
export function parts(value: string) {
  if (typeof value !== 'string' || !/^[0-9]{1,9}(\.[0-9]{1,9}){0,3}$/.test(value)) {
    throw new Error('请输入一至四段数字版本号，例如 1.2.0')
  }
  return value.split('.').map(Number)
}
export function compare(a: string, b: string) {
  const x = parts(a),
    y = parts(b)
  for (let i = 0; i < 4; i++) {
    const delta = (x[i] || 0) - (y[i] || 0)
    if (delta) return delta
  }
  return 0
}
export function validateTarget(key: string, version: string, row?: Library) {
  if (typeof key !== 'string' || !/^[A-Za-z][A-Za-z0-9_-]{0,79}$/.test(key)) throw new Error('支持库 ID 无效')
  parts(version)
  if (row && row.key !== key) throw new Error('支持库 ID 大小写不一致')
  if (row?.highest && compare(version, row.highest) <= 0)
    throw new Error('新版本必须高于历史最高版本 ' + row.highest)
  if (row?.builtin && compare(version, row.builtin) < 0) throw new Error('不能低于内置版本 ' + row.builtin)
}
