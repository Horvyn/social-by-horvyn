// Tests for the package files and for the checks that run before a commit and before a push.
//
// IN PLAIN ENGLISH: these check that the files a customer's Claude reads are correct (no version
// number, so every change reaches customers, CC48; one connector to the public customer address
// only, CC46), that Claude Code's own validator accepts the package, and that the laptop checks
// really refuse a leak BEFORE it is public (CC49): in a file, in a file saved as UTF-16, in a
// commit message, in a merge, on a branch other than main. Each check is tried in a throwaway
// copy of the package in the computer's temp folder, with a throwaway "GitHub" on the same disk.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, mkdtempSync, writeFileSync, cpSync, mkdirSync } from 'node:fs'
import { spawnSync } from 'node:child_process'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { scanText, loadPrivateNames } from '../scripts/leak-check.mjs'

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..')
const readJson = (p) => JSON.parse(readFileSync(join(ROOT, p), 'utf8'))
const NOREPLY = '1+test@users.noreply.github.com'
// A fake connector key and a documentation-range IP address, built at run time.
const FAKE_KEY = '12345678-1234-1234-1234-123456789abc' + '.' + 'a'.repeat(40)
const FAKE_IP = ['203', '0', '113', '7'].join('.')
// The sandboxes get their own private-name list: a fake word, so no real name is needed here.
const SANDBOX_NAMES = 'testword'

// A throwaway copy of the package's checks in a new git folder, hooks on, plus a bare "remote".
function sandbox({ names = SANDBOX_NAMES } = {}) {
  const dir = mkdtempSync(join(tmpdir(), 'leak-sandbox-'))
  const remote = mkdtempSync(join(tmpdir(), 'leak-remote-'))
  const env = { ...process.env, LEAK_PRIVATE_NAMES: names }
  const run = (cwd, cmd, args) => spawnSync(cmd, args, { cwd, encoding: 'utf8', env })
  const git = (...args) => run(dir, 'git', args)
  run(remote, 'git', ['init', '-q', '--bare', '-b', 'main'])
  git('init', '-q', '-b', 'main')
  git('config', 'user.name', 'test')
  git('config', 'user.email', NOREPLY)
  git('config', 'core.autocrlf', 'false')
  git('remote', 'add', 'origin', remote)
  mkdirSync(join(dir, 'scripts'))
  cpSync(join(ROOT, 'scripts/leak-check.mjs'), join(dir, 'scripts/leak-check.mjs'))
  cpSync(join(ROOT, '.githooks'), join(dir, '.githooks'), { recursive: true })
  git('config', 'core.hooksPath', '.githooks')
  const write = (name, content) => writeFileSync(join(dir, name), content)
  const check = (...args) => run(dir, process.execPath, ['scripts/leak-check.mjs', ...args])
  const out = (r) => r.stdout + r.stderr
  // A first clean commit on main, so every test starts from the same place.
  write('clean.md', 'nothing to see\n')
  git('add', '-A')
  git('commit', '-q', '-m', 'clean start')
  return { dir, git, write, check, out }
}

test('plugin.json: named horvyn, and carries NO version (CC48)', () => {
  const plugin = readJson('.claude-plugin/plugin.json')
  assert.equal(plugin.name, 'horvyn')
  assert.equal('version' in plugin, false)
})

test('marketplace.json: one plugin, horvyn, from this repository, no version on it', () => {
  const market = readJson('.claude-plugin/marketplace.json')
  assert.equal(market.name, 'social-by-horvyn')
  assert.equal(market.plugins.length, 1)
  assert.equal(market.plugins[0].name, 'horvyn')
  assert.equal(market.plugins[0].source, './')
  assert.equal('version' in market.plugins[0], false)
})

test('.mcp.json: exactly one server, http, the public customer address (CC46)', () => {
  const mcp = readJson('.mcp.json')
  assert.deepEqual(Object.keys(mcp.mcpServers), ['social-by-horvyn'])
  assert.deepEqual(mcp.mcpServers['social-by-horvyn'], {
    type: 'http',
    url: 'https://social.horvyn.com/api/claude',
  })
})

test('the /post skill: the customer line\'s tools, no unfinished command, nothing private', () => {
  const skill = readFileSync(join(ROOT, 'skills/post/SKILL.md'), 'utf8')
  assert.match(skill, /^---\r?\nname: post\r?\n/)
  // The tools the app's customer line offers for posts (lib/connector/server.ts, customer audience).
  for (const tool of ['list_clients', 'post_brain', 'post_photos', 'ideas_brain', 'save_idea', 'save_post']) {
    assert.ok(skill.includes(tool), tool)
  }
  // CC43: no command that does not work yet for a customer is offered.
  assert.equal(/\/carrousel|\/reel|\/horvyn:carrousel|\/horvyn:reel/.test(skill), false)
  // "Written for anyone": nothing private, no private name.
  assert.deepEqual(scanText('SKILL.md', skill, { names: loadPrivateNames() ?? undefined }), [])
})

test('both hooks are stored as runnable files (or a Mac or Linux computer skips them)', () => {
  const r = spawnSync('git', ['ls-files', '-s', '.githooks'], { cwd: ROOT, encoding: 'utf8' })
  const lines = r.stdout.trim().split('\n')
  assert.equal(lines.length, 2)
  for (const line of lines) assert.match(line, /^100755 /)
})

test('the hooks are switched on in this folder', { skip: process.env.CI && 'a fresh GitHub checkout has no local settings' }, () => {
  const r = spawnSync('git', ['config', '--get', 'core.hooksPath'], { cwd: ROOT, encoding: 'utf8' })
  assert.equal(r.stdout.trim(), '.githooks', 'run once: git config core.hooksPath .githooks')
})

// Claude Code's own validator, without --strict (strict fails on the missing version, CC48).
// GitHub's machines do not have Claude Code, so this runs on the laptop only, before each push.
const claude = spawnSync('claude', ['--version'], { encoding: 'utf8', shell: process.platform === 'win32' })
test('claude plugin validate accepts the package', { skip: claude.status !== 0 && 'Claude Code is not installed here (laptop-only check)' }, () => {
  const run = spawnSync('claude', ['plugin', 'validate', '.'], {
    cwd: ROOT, encoding: 'utf8', shell: process.platform === 'win32',
  })
  assert.equal(run.status, 0, run.stdout + run.stderr)
})

test('commit hook: a key in a file is refused', () => {
  const s = sandbox()
  s.write('leak.md', `key: ${FAKE_KEY}\n`)
  s.git('add', '-A')
  const r = s.git('commit', '-q', '-m', 'leak')
  assert.notEqual(r.status, 0)
  assert.match(s.out(r), /connector key/)
})

test('commit hook: a file saved as UTF-16 (PowerShell\'s default) is read, and refused', () => {
  const s = sandbox()
  s.write('notes.txt', Buffer.concat([Buffer.from([0xff, 0xfe]), Buffer.from(`server ${FAKE_IP}\n`, 'utf16le')]))
  s.git('add', '-A')
  const r = s.git('commit', '-q', '-m', 'notes')
  assert.notEqual(r.status, 0)
  assert.match(s.out(r), /IP address/)
})

test('commit hook: what is STAGED is checked, not the clean file left on disk', () => {
  const s = sandbox()
  s.write('leak.md', `key: ${FAKE_KEY}\n`)
  s.git('add', '-A')
  s.write('leak.md', 'clean now\n')
  const r = s.git('commit', '-q', '-m', 'leak staged')
  assert.notEqual(r.status, 0)
})

test('commit hook: with no private-name list anywhere, every commit is refused', () => {
  const s = sandbox({ names: '' })
  s.write('more.md', 'fine\n')
  s.git('add', '-A')
  const r = s.git('commit', '-q', '-m', 'more')
  assert.notEqual(r.status, 0)
  assert.match(s.out(r), /private-name list is missing/)
})

test('commit hook: a real e-mail as the author is refused', () => {
  const s = sandbox()
  s.git('config', 'user.email', 'someone' + '@' + 'example.com')
  s.write('more.md', 'fine\n')
  s.git('add', '-A')
  const r = s.git('commit', '-q', '-m', 'more')
  assert.notEqual(r.status, 0)
  assert.match(s.out(r), /no-reply/)
})

test('commit hook: a private author name is refused', () => {
  const s = sandbox()
  s.git('config', 'user.name', 'Testword Test')
  s.write('more.md', 'fine\n')
  s.git('add', '-A')
  const r = s.git('commit', '-q', '-m', 'more')
  assert.notEqual(r.status, 0)
  assert.match(s.out(r), /author name/)
})

test('push hook: a clean main is pushed', () => {
  const s = sandbox()
  const r = s.git('push', '-q', 'origin', 'main')
  assert.equal(r.status, 0, s.out(r))
})

test('push hook: any branch other than main is refused', () => {
  const s = sandbox()
  s.git('switch', '-q', '-c', 'feature')
  const r = s.git('push', '-q', 'origin', 'feature')
  assert.notEqual(r.status, 0)
  assert.match(s.out(r), /REFUSED: only main/)
})

test('push hook: a leak in a commit MESSAGE is refused (commit hook skipped)', () => {
  const s = sandbox()
  s.write('more.md', 'fine\n')
  s.git('add', '-A')
  s.git('commit', '-q', '--no-verify', '-m', `deploy to ${FAKE_IP}`)
  const r = s.git('push', '-q', 'origin', 'main')
  assert.notEqual(r.status, 0)
  assert.match(s.out(r), /IP address/)
})

test('push hook: a leak written while finishing a MERGE is refused', () => {
  const s = sandbox()
  s.git('switch', '-q', '-c', 'side')
  s.write('side.md', 'side\n')
  s.git('add', '-A')
  s.git('commit', '-q', '-m', 'side')
  s.git('switch', '-q', 'main')
  s.write('main.md', 'main\n')
  s.git('add', '-A')
  s.git('commit', '-q', '-m', 'main')
  s.git('merge', '-q', '--no-commit', 'side')
  s.write('main.md', `host ${FAKE_IP}\n`)
  s.git('add', '-A')
  s.git('commit', '-q', '--no-verify', '-m', 'merge')
  const r = s.git('push', '-q', 'origin', 'main')
  assert.notEqual(r.status, 0)
  assert.match(s.out(r), /IP address/)
})

test('--history: a clean range passes, a message-only leak fails', () => {
  const s = sandbox()
  assert.equal(s.check('--history', 'HEAD').status, 0)
  s.write('more.md', 'fine\n')
  s.git('add', '-A')
  s.git('commit', '-q', '--no-verify', '-m', `key ${FAKE_KEY}`)
  const r = s.check('--history', 'HEAD~1..HEAD')
  assert.equal(r.status, 1)
  assert.match(s.out(r), /connector key/)
})

test('--files: an untracked file holding a leak fails, and files are really counted', () => {
  const s = sandbox()
  const clean = s.check('--files')
  assert.equal(clean.status, 0)
  assert.match(s.out(clean), /\((\d+) checked\)/)
  assert.ok(Number(s.out(clean).match(/\((\d+) checked\)/)[1]) >= 3)
  s.write('untracked.md', `key ${FAKE_KEY}\n`)
  assert.equal(s.check('--files').status, 1)
})

test('the whole package as it stands passes the leak check, files and history', () => {
  const files = spawnSync(process.execPath, ['scripts/leak-check.mjs', '--files'], { cwd: ROOT, encoding: 'utf8' })
  assert.equal(files.status, 0, files.stdout)
  const tracked = spawnSync('git', ['ls-files'], { cwd: ROOT, encoding: 'utf8' }).stdout.trim().split('\n').length
  assert.ok(Number(files.stdout.match(/\((\d+) checked\)/)[1]) >= tracked)
  const history = spawnSync(process.execPath, ['scripts/leak-check.mjs', '--history'], { cwd: ROOT, encoding: 'utf8' })
  assert.equal(history.status, 0, history.stdout)
})

// ── /horvyn:reel and its programs (S4-F6) ────────────────────────────────────────────────────────
import { readdirSync } from 'node:fs'
import { listed, fingerprint } from '../scripts/copy-reel-programs.mjs'

test('the /reel skill: the customer line\'s tools, the starters only, nothing private (S4-F6, CC114)', () => {
  const skill = readFileSync(join(ROOT, 'skills/reel/SKILL.md'), 'utf8')
  assert.match(skill, /^---\r?\nname: reel\r?\n/)
  for (const tool of ['list_clients', 'client_references']) assert.ok(skill.includes(tool), tool)
  // The commands it pre-approves are its own starters, and nothing else.
  const allowed = skill.match(/^allowed-tools: (.*)$/m)?.[1] ?? ''
  const rules = allowed.match(/(?:Bash|PowerShell)\([^)]*\)/g) ?? []
  assert.ok(rules.length >= 4, allowed)
  for (const rule of rules) {
    assert.match(rule, /\$\{CLAUDE_SKILL_DIR\}\/programs\/(reel|install)\.(ps1|sh)"/, rule)
  }
  // A program it names exists, in the program list.
  const programs = listed(readFileSync(join(ROOT, 'skills/reel/programs/CONTENTS.txt'), 'utf8'))
  for (const name of skill.matchAll(/REEL (\w+)/g)) assert.ok(programs.includes(`${name[1]}.py`), name[1])
  assert.deepEqual(scanText('SKILL.md', skill, { names: loadPrivateNames() ?? undefined }), [])
})

test('the /reel skill never applies one client\'s habits to another (S4-F6, CC119)', () => {
  const skill = readFileSync(join(ROOT, 'skills/reel/SKILL.md'), 'utf8')
  assert.match(skill, /its own\*\* past reels/)
  assert.match(skill, /\*\*On « ok » only\*\*/)
  assert.match(skill, /"punctuation": "keep" or "remove"/)
  assert.doesNotMatch(skill, /speed 1\.1 unless|no comma(s)? or full stop(s)? on screen\b(?! »)/i)
})

test('the reel programs folder holds exactly the listed files, copied from horvyn-reels (CC117)', () => {
  const folder = join(ROOT, 'skills/reel/programs')
  const names = listed(readFileSync(join(folder, 'CONTENTS.txt'), 'utf8'))
  assert.deepEqual(readdirSync(folder).sort(), [...names, 'CONTENTS.txt', 'CONTENTS.sha256'].sort())
  // Byte for byte what the copy script wrote: a hand edit, or a copy from another place, fails (review).
  const sums = Object.fromEntries(readFileSync(join(folder, 'CONTENTS.sha256'), 'utf8').trim().split('\n')
    .map((line) => line.split(/\s+/)).map(([sum, name]) => [name, sum]))
  assert.deepEqual(Object.keys(sums).sort(), [...names].sort())
  for (const name of names) assert.equal(fingerprint(readFileSync(join(folder, name))), sums[name], name)
  // The outside tool with no licence is never shipped (CC105).
  for (const name of names) {
    const text = readFileSync(join(folder, name), 'utf8')
    assert.doesNotMatch(text, /vendor[\\/]video-edit|import skillenv|from setup import/, name)
    assert.deepEqual(scanText(name, text, { names: loadPrivateNames() ?? undefined }), [], name)
  }
  // Plain ASCII for the Windows starters: PowerShell 5.1 misreads anything else.
  for (const name of names.filter((n) => n.endsWith('.ps1'))) {
    assert.ok(/^[\x00-\x7f]*$/.test(readFileSync(join(folder, name), 'utf8')), name)
  }
})

test('the /carrousel skill: the client\'s own rules, kept in the shared client folder (S4-F6 T7, CC119)', () => {
  const skill = readFileSync(join(ROOT, 'skills/carrousel/SKILL.md'), 'utf8')
  assert.match(skill, /## Step 2b: the client's carousel rules/)
  assert.match(skill, /Social by Horvyn\/clients\/<folder>\/rules\.json/)
  assert.match(skill, /\*\*Nothing is saved without their « ok »\.\*\*/)
  // The old blanket rule is gone: a full stop is removed only by the client's own rule.
  assert.doesNotMatch(skill, /\*\*No full stop at the end of a line\*\*/)
})

test('the /reel skill promises exactly the speeds and punctuation rules the render accepts (review)', () => {
  const skill = readFileSync(join(ROOT, 'skills/reel/SKILL.md'), 'utf8')
  const render = readFileSync(join(ROOT, 'skills/reel/programs/render_roughcut.py'), 'utf8')
  const speeds = render.match(/^SPEEDS = \(([^)]*)\)/m)[1].split(',').map((s) => s.trim()).filter(Boolean)
  const punctuation = render.match(/^PUNCTUATION = \(([^)]*)\)/m)[1].match(/'([a-z]+)'/g).map((s) => s.slice(1, -1))
  assert.deepEqual(speeds, ['1.0', '1.1', '1.25'])
  for (const line of skill.split('\n').filter((l) => /1\.0, 1\.1 or 1\.25/.test(l))) assert.match(line, /1\.0, 1\.1 or 1\.25/)
  assert.ok(skill.includes('1.0, 1.1 or 1.25'))
  assert.deepEqual(punctuation, ['keep', 'remove'])
  assert.ok(skill.includes('"punctuation": "keep" or "remove"'))
  // free text never on a command line (review): no starter call carries a quoted sentence or a path
  for (const call of skill.matchAll(/`REEL [^`]*`/g)) assert.doesNotMatch(call[0], /'<(reel folder|title|a spoken|video)/, call[0])
})
