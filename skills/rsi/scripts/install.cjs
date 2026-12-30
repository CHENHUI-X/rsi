#!/usr/bin/env node
'use strict';

const fs = require('node:fs');
const path = require('node:path');
const { homedir } = require('node:os');
const { createHash } = require('node:crypto');
const { spawnSync } = require('node:child_process');
const pkg = require('../package.json');

const source = path.resolve(__dirname, '..');
const args = process.argv.slice(2);
const claude = args.at(-1) === '--claude';
if (claude) args.pop();
const parent = claude
  ? path.resolve(process.env.CLAUDE_CONFIG_DIR || path.join(homedir(), '.claude'), 'skills')
  : path.join(homedir(), '.agents', 'skills');
const target = path.join(parent, 'rsi');
const legacy = claude ? target : path.resolve(process.env.CODEX_HOME || path.join(homedir(), '.codex'), 'skills', 'rsi');
const marker = '.rsi-install.json';
const stat = file => fs.lstatSync(file, { throwIfNoEntry: false });

function fingerprint(dir) {
  const hash = createHash('sha256');
  function walk(sub) {
    for (const name of fs.readdirSync(sub).sort()) {
      if (dir === sub && name === marker) continue;
      const file = path.join(sub, name);
      const info = fs.lstatSync(file);
      if (!info.isDirectory() && !info.isFile()) throw Error('安装目录含链接或特殊文件，已保留原目录。');
      hash.update(JSON.stringify([path.relative(dir, file), info.mode, info.isFile() ? info.size : null]));
      if (info.isDirectory()) walk(file);
      else hash.update(fs.readFileSync(file));
    }
  }
  walk(dir);
  return hash.digest('hex');
}

function inspect() {
  const dir = stat(target);
  if (!dir) return null;
  const file = path.join(target, marker);
  if (!dir.isDirectory() || !stat(file)?.isFile()) {
    throw Error('已存在其他安装，未修改 ' + target);
  }
  const saved = JSON.parse(fs.readFileSync(file, 'utf8'));
  if (saved.name !== pkg.name || saved.digest !== fingerprint(target)) {
    throw Error('检测到本地改动，请先核对。未修改 ' + target);
  }
  return saved;
}

function checkRuntime() {
  if (!['linux', 'darwin'].includes(process.platform)) throw Error('当前仅支持 Linux 和 macOS。');
  if (spawnSync('python3', ['-IB', '-c', 'import sys; sys.exit(sys.version_info < (3,9))']).status !== 0) {
    throw Error('需要 Python 3.9 或更高版本。');
  }
  if (!spawnSync('make', ['--version'], { encoding: 'utf8' }).stdout?.includes('GNU Make')) {
    throw Error('请先安装 GNU Make。');
  }
  if (spawnSync('git', ['--version']).status !== 0) throw Error('请先安装 Git。');
}

function main(args) {
  const [action] = args;
  if (args.length === 0 || action === '--help') {
    console.log(pkg.name + ' ' + pkg.version + '   install | update | status | uninstall  [--claude]\n' + target);
    return;
  }
  if (args.length !== 1 || !['install', 'update', 'status', 'uninstall'].includes(action)) {
    throw Error('请指定 install、update、status 或 uninstall。');
  }
  const old = inspect();
  if (action === 'status') {
    console.log(old ? '已安装 RSI ' + old.version + '  ' + target : '未在 ' + target + ' 安装 RSI');
    if (legacy !== target && stat(legacy)) console.log('另有安装路径 ' + legacy);
    return;
  }
  if (action === 'uninstall') {
    if (old) fs.rmSync(target, { recursive: true });
    console.log(old ? '已卸载 RSI，保留研究记录。' : '未找到本安装器管理的 RSI。');
    return;
  }
  if (legacy !== target && stat(legacy) && !old) {
    throw Error('已存在 ' + legacy + '，保留原安装，避免重复加载。');
  }
  checkRuntime();
  if (old?.version === pkg.version) {
    console.log('已安装 RSI ' + old.version + '  ' + target);
    return;
  }
  if (old && action !== 'update') throw Error('已安装 RSI ' + old.version + '，请用 update 更新。');
  if (!old && action === 'update') throw Error('请先执行 install。');

  // npx 的缓存可能被清理。只复制运行所需文件，完整写入后再切换目录。
  fs.mkdirSync(parent, { recursive: true });
  const tmp = fs.mkdtempSync(path.join(parent, '.rsi-'));
  const next = path.join(tmp, 'next');
  const backup = path.join(tmp, 'previous');
  try {
    for (const name of pkg.files) {
      const dst = path.join(next, name);
      fs.mkdirSync(path.dirname(dst), { recursive: true });
      fs.copyFileSync(path.join(source, name), dst);
    }
    const record = { name: pkg.name, version: pkg.version, digest: fingerprint(next) };
    fs.writeFileSync(path.join(next, marker), JSON.stringify(record) + '\n');
    if (old) fs.renameSync(target, backup);
    try {
      fs.renameSync(next, target);
    } catch (error) {
      if (old) fs.renameSync(backup, target);
      throw error;
    }
    if (old) fs.rmSync(backup, { recursive: true });
  } finally {
    if (!stat(backup)) fs.rmSync(tmp, { recursive: true });
  }
  const entry = claude ? 'Claude Code 中输入 /rsi' : 'Codex 中输入 $rsi';
  console.log('已安装 RSI ' + pkg.version + '  ' + target + '\n在目标项目的 ' + entry + ' 和研究目标。');
}

try {
  main(args);
} catch (error) {
  console.error('RSI · ' + error.message);
  process.exitCode = 1;
}
