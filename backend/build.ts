// 构建自包含部署包，只收录明确列出的源码、内置库清单及声明文件与锁定的纯 JS 依赖。
import { ZipFile } from 'yazl'
import { createWriteStream, mkdirSync, readdirSync, readFileSync } from 'node:fs'
import { join, relative, sep } from 'node:path'
import { pipeline } from 'node:stream/promises'
import { bundled, declaredFiles } from './src/builtins.js'

const compiled = import.meta.dirname
const root = join(compiled, '..')
const archive = new ZipFile()
function add(path: string) {
  for (const item of readdirSync(path, { withFileTypes: true })) {
    const file = join(path, item.name)
    if (item.isDirectory()) add(file)
    else if (item.isFile()) archive.addFile(file, relative(root, file).split(sep).join('/'))
  }
}
for (const name of ['README.md', 'public/index.html', 'public/style.css'])
  archive.addFile(join(root, name), name)
for (const name of [
  'src/store.js',
  'src/packages.js',
  'src/api.js',
  'src/builtins.js',
  'public/app.js',
  'public/versions.js',
])
  archive.addFile(join(compiled, name), name)
archive.addFile(join(compiled, 'server.js'), 'server.mjs')
const pkg = JSON.parse(readFileSync(join(root, 'package.json'), 'utf8'))
archive.addBuffer(
  Buffer.from(
    JSON.stringify(
      {
        name: pkg.name,
        private: true,
        type: 'module',
        engines: pkg.engines,
        scripts: { start: 'node server.mjs' },
        dependencies: pkg.dependencies,
      },
      null,
      2,
    ),
  ),
  'package.json',
)
const lock = JSON.parse(readFileSync(join(root, 'package-lock.json'), 'utf8'))
for (const name of Object.keys(lock.packages)) if (name && !lock.packages[name].dev) add(join(root, name))
for (const source of bundled(root)) {
  for (const { path, name } of declaredFiles(source))
    archive.addFile(path, 'lib/' + source.folder + '/' + name)
}
mkdirSync(join(root, 'dist'), { recursive: true })
const target = join(root, 'dist', 'sulang-server.zip')
const done = pipeline(archive.outputStream, createWriteStream(target))
archive.end()
await done
console.log(target)
