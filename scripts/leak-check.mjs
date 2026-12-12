#!/usr/bin/env node
// The leak check: refuses to let anything private into this PUBLIC repository.
//
// IN PLAIN ENGLISH:
//   Everything in this repository can be read by anyone in the world, forever (a file removed
//   later is still in the history). This script reads the files, or every commit about to be
//   published, and stops with the file name and the reason if it finds anything that must never
//   be public: a key, an internet address, a private part of horvyn.com, an app address other
//   than the customer one, the database's master role, a path from someone's computer, a real
//   e-mail address, or a private name. It runs on the laptop before every commit and every push
//   (.githooks/), and again on GitHub for every push (.github/workflows/leak-check.yml).
//
//   It never writes the private things it looks for: it blocks every internet address and every
//   hidden host (so the server's address is not named here), and the list of private names is
//   NOT in this repository at all. It is read from one of two private places:
//     - on the laptop: the file `.leak-names` at the top of this folder (one name per line),
//       which git is told to ignore, so it never leaves the laptop;
//     - on GitHub: the repository secret LEAK_PRIVATE_NAMES (names separated by commas or new
//       lines), which GitHub hides from everyone, logs included.
//   If neither is there, the check REFUSES everything rather than skip the names.
//
//   It reads text saved as UTF-8 or UTF-16. It REFUSES any other file that is not plain text
//   (a picture, a PDF, a file in an unknown format), because it cannot read what is inside.
//
// Usage:
//   node scripts/leak-check.mjs --files     every file git tracks or would add (and their names)
//   node scripts/leak-check.mjs --staged    the files about to be committed (the pre-commit hook)
//   node scripts/leak-check.mjs --author    the name and e-mail commits will carry
//   node scripts/leak-check.mjs --history [range]   every commit in the range (default: all):
//       its message, author, committer, and every file of its tree, read from git itself
import { readFileSync, existsSync, realpathSync } from 'node:fs'
import { execFileSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { join, dirname } from 'node:path'

// A word compared the same way whatever its case or accents: lower case, accents removed.
const fold = (w) => w.normalize('NFKC').normalize('NFD').replace(/\p{M}/gu, '').toLowerCase()

/**
 * The private names this package must never contain (plan CC49), read from the private places
 * above. Returns a set of folded words, or null when no list was found anywhere.
 */
export function loadPrivateNames({ env = process.env, file = join(dirname(fileURLToPath(import.meta.url)), '..', '.leak-names') } = {}) {
  let raw = env.LEAK_PRIVATE_NAMES
  if (!raw && existsSync(file)) raw = readFileSync(file, 'utf8')
  if (!raw) return null
  const names = raw.split(/[\s,]+/).map(fold).filter(Boolean)
  return names.length > 0 ? new Set(names) : null
}

// Text allowed even though it may contain a private word: a GitHub no-reply address, which every
// commit must carry and which holds the committing account's name.
const NO_REPLY_ADDRESS = /[A-Za-z0-9._%+-]+@users\.noreply\.github\.com/gi
// The only e-mail addresses allowed: GitHub's private no-reply ones, and Claude's commit trailer.
const isNoReply = (e) => /@users\.noreply\.github\.com$/i.test(e)
const allowedEmail = (e) => isNoReply(e) || /^noreply@anthropic\.com$/i.test(e)
// The only hosts under horvyn.com allowed: the public app and the website.
const ALLOWED_HOST_PREFIXES = new Set(['social.', 'www.'])
// The only app address allowed: the customer line.
const ALLOWED_API = new Set(['claude'])
// A number from 0 to 255 (one part of an IPv4 address).
const isOctet = (s) => Number(s) <= 255

// Each rule: a name, a pattern, and (optionally) a test that lets an allowed match through.
const RULES = [
  { rule: 'connector key', re: /[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\.[A-Za-z0-9_-]{32,}/g },
  { rule: 'JWT', re: /eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}/g },
  {
    rule: 'vendor key',
    re: new RegExp([
      '(?<![A-Za-z0-9])sk-ant-[A-Za-z0-9_-]{20,}', // Anthropic
      '(?<![A-Za-z0-9])sk-(?:proj-|svcacct-|admin-)?[A-Za-z0-9_-]{32,}', // OpenAI (old and new shapes)
      'T3Blb[k]FJ', // a marker found inside every OpenAI key ([k] so this line does not match itself)
      '(?:sk|rk|pk)_(?:live|test)_[A-Za-z0-9]{10,}', // Stripe
      'whsec_[A-Za-z0-9]{10,}', // Stripe webhook secret
      're_[A-Za-z0-9]{8,}_[A-Za-z0-9]{8,}', // Resend
      'AIza[0-9A-Za-z_-]{30,}', // Google (Gemini)
      'gh[pousr]_[A-Za-z0-9]{30,}', // GitHub tokens
      'github_pat_[A-Za-z0-9_]{20,}', // GitHub fine-grained tokens
      'sb_(?:secret|publishable)_[A-Za-z0-9_-]{20,}', // Supabase keys
      'hc-ping\\.com/[0-9a-fA-F-]{20,}', // healthchecks.io alarm addresses
      '-----BEGIN [A-Z ]*PRIVATE KEY(?: BLOCK)?-----', // private keys (PEM and PGP)
    ].join('|'), 'g'),
  },
  { rule: 'password in an address', re: /[a-z][a-z0-9+.-]*:\/\/[^\s:@/]+:[^\s@/]+@/gi },
  {
    rule: 'IP address',
    // Not glued to more numbers (a longer version string), but an address followed by ".md" in a file name is still an address.
    re: /(?<!\d|\d\.)(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})(?!\d|\.\d)/g,
    allow: (m) => ![m[1], m[2], m[3], m[4]].every(isOctet),
  },
  {
    rule: 'IP address',
    re: /(?<![0-9a-f:])(?:[0-9a-f]{1,4}:){1,6}:(?:[0-9a-f]{1,4}(?::[0-9a-f]{1,4})*)?(?![0-9a-f:])|(?<![0-9a-f:])(?:[0-9a-f]{1,4}:){7}[0-9a-f]{1,4}(?![0-9a-f:])/gi,
    // "::" alone, or a two-part code name joined by a double colon, is not an address: ask for
    // at least three parts.
    allow: (m) => m[0].split(':').filter(Boolean).length < 3,
  },
  {
    rule: 'private host',
    re: /\b((?:[a-z0-9-]+\.)+)horvyn\.com\b/gi,
    allow: (m) => ALLOWED_HOST_PREFIXES.has(m[1].toLowerCase()),
  },
  {
    rule: 'private API path',
    re: /(?:^|[^A-Za-z0-9_.-])api[\\/]+([A-Za-z0-9_-]+)/gim,
    allow: (m) => ALLOWED_API.has(m[1].toLowerCase()),
  },
  { rule: 'database role', re: /service[\s_-]?role/gi },
  {
    rule: 'local path',
    // ("w[s]l" so this line does not match itself.)
    re: /[\\/](?:users|home|root|opt)[\\/][^\s\\/]+|\b[a-z]:[\\/]|\\\\w[s]l|~[\\/]projects/gi,
  },
  { rule: 'e-mail address', re: /[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}/g, allow: (m) => allowedEmail(m[0]) },
]

// Characters that hide inside a word without showing (zero-width spaces and joiners).
const INVISIBLE = /[​-‍⁠﻿­]/g

/**
 * Scans one piece of text and returns what it found: [{ file, rule, line }].
 * `options.names` is the set of private names (folded words); without it, as when the command
 * has loaded its list, the list loaded by the command is used. The tests pass their own.
 */
export function scanText(file, text, options = {}) {
  const names = options.names ?? commandNames ?? new Set()
  const findings = []
  // Same letters, same meaning: fold look-alike forms (full-width letters, ligatures) first.
  const folded = text.normalize('NFKC').replace(INVISIBLE, '')
  // The line number of a position in the folded text, for a readable message.
  const lineOf = (index) => folded.slice(0, index).split('\n').length

  // JSON writes "/" as "\/" and web addresses as "%2F": read both as "/" so an escaped address
  // is still recognised. (Both replacements keep each line on its line.)
  const plain = folded.replace(/\\\//g, '/').replace(/%2f/gi, '/')
  for (const { rule, re, allow } of RULES) {
    for (const m of plain.matchAll(re)) {
      if (allow && allow(m)) continue
      findings.push({ file, rule, line: plain.slice(0, m.index).split('\n').length })
    }
  }

  // Private names: each word (and each part of a glued word like "AnnaMarie"), without accents
  // and in lower case, compared with the private list.
  const words = folded.replace(NO_REPLY_ADDRESS, (s) => ' '.repeat(s.length))
  for (const m of words.matchAll(/[\p{L}\p{M}]+/gu)) {
    const parts = m[0].split(/(?<=\p{Ll})(?=\p{Lu})/u)
    for (const part of [m[0], ...parts]) {
      if (names.has(fold(part))) {
        findings.push({ file, rule: 'private name', line: lineOf(m.index) })
        break
      }
    }
  }
  return findings
}

/**
 * Turns a file's bytes into text, or returns null when it is not text this check can read.
 * UTF-16 (what Windows PowerShell writes by default) is decoded; anything else holding a
 * zero byte is treated as unreadable, so the caller refuses it.
 */
export function decodeBytes(bytes) {
  const b = Buffer.from(bytes)
  if (b.length >= 2 && b[0] === 0xff && b[1] === 0xfe) return new TextDecoder('utf-16le').decode(b.subarray(2))
  if (b.length >= 2 && b[0] === 0xfe && b[1] === 0xff) return new TextDecoder('utf-16be').decode(b.subarray(2))
  if (b.includes(0)) {
    // UTF-16 with no byte-order mark: zero bytes at every other place.
    const evenZeros = b.filter((x, i) => i % 2 === 1 && x === 0).length
    const oddZeros = b.filter((x, i) => i % 2 === 0 && x === 0).length
    if (evenZeros >= b.length / 4 && oddZeros === 0) return new TextDecoder('utf-16le').decode(b)
    if (oddZeros >= b.length / 4 && evenZeros === 0) return new TextDecoder('utf-16be').decode(b)
    return null
  }
  return b.toString('utf8')
}

/** Scans one file (its name and its bytes). An unreadable file is itself a finding. */
export function scanFile(name, bytes, options) {
  const findings = scanText(`the name of ${name}`, name, options).map((f) => ({ ...f, file: name }))
  const text = decodeBytes(bytes)
  if (text === null) return [...findings, { file: name, rule: 'not plain text (cannot be checked)', line: 0 }]
  return [...findings, ...scanText(name, text, options)]
}

// Runs git in this repository: text by default, raw bytes with { bytes: true }.
const git = (args, { bytes = false } = {}) =>
  execFileSync('git', ['-c', 'core.quotePath=false', ...args], {
    encoding: bytes ? 'buffer' : 'utf8',
    maxBuffer: 256 * 1024 * 1024,
  })

// --files: every file git tracks or would add, read from disk.
function scanWorkingFiles() {
  const files = git(['ls-files', '--cached', '--others', '--exclude-standard', '-z'])
    .split('\0').filter((f) => f && existsSync(f))
  const findings = files.flatMap((f) => scanFile(f, readFileSync(f)))
  return { findings, count: files.length }
}

// --staged: exactly what the commit will hold (the index), not what is on disk.
function scanStaged() {
  const files = git(['diff', '--cached', '--name-only', '--diff-filter=ACMRT', '-z']).split('\0').filter(Boolean)
  const findings = files.flatMap((f) => scanFile(f, git(['show', `:${f}`], { bytes: true })))
  return { findings, count: files.length }
}

// --history: for every commit in the range, its message, names and e-mails, and every file of
// its tree, each file read once from git's own store. Reading the trees (not a diff) also covers
// merge commits and files git would show as "binary".
function scanHistory(range) {
  const revs = range === '--all' ? ['--all'] : [range]
  const commits = git(['rev-list', ...revs]).split('\n').filter(Boolean)
  const findings = []
  const seenBlobs = new Set()
  for (const sha of commits) {
    const meta = git(['show', '-s', '--format=Author: %an <%ae>%nCommitter: %cn <%ce>%n%n%B', sha])
    findings.push(...scanText(`commit ${sha.slice(0, 7)} (message or names)`, meta))
    for (const entry of git(['ls-tree', '-r', '-z', sha]).split('\0').filter(Boolean)) {
      const [info, path] = entry.split('\t')
      const [, type, blob] = info.split(' ')
      if (type !== 'blob' || seenBlobs.has(`${blob} ${path}`)) continue
      seenBlobs.add(`${blob} ${path}`)
      const where = `${path} (commit ${sha.slice(0, 7)})`
      findings.push(...scanFile(where, git(['cat-file', 'blob', blob], { bytes: true })).map((f) => ({ ...f, file: where })))
    }
  }
  return { findings, count: commits.length }
}

// Prints the findings and returns the exit code (0 clean, 1 leak found).
function report({ findings, count }, what) {
  for (const f of findings) console.log(`LEAK (${f.rule}) in ${f.file}, line ${f.line}: remove it before it is public.`)
  if (findings.length === 0) {
    console.log(`OK: nothing private in ${what} (${count} checked).`)
    return 0
  }
  console.log('If a key was involved, it counts as burned: switch it off and make a new one.')
  return 1
}

// The private names the command loaded (null until main() runs, and in the tests).
let commandNames = null

function main(argv) {
  const mode = argv[0] ?? '--files'
  commandNames = loadPrivateNames()
  if (commandNames === null) {
    console.log('REFUSED: the private-name list is missing, so nothing can be checked.')
    console.log('On the laptop: put the names, one per line, in the file .leak-names at the top of this folder.')
    console.log('On GitHub: set the repository secret LEAK_PRIVATE_NAMES.')
    return 1
  }
  if (mode === '--author') {
    const email = git(['config', 'user.email']).trim()
    const name = git(['config', 'user.name']).trim()
    let code = 0
    if (!isNoReply(email)) {
      console.log('REFUSED: commits here must carry GitHub\'s private no-reply address, never a real e-mail.')
      console.log('Set it once in this folder: git config user.email "<id>+<account>@users.noreply.github.com"')
      code = 1
    }
    if (scanText('user.name', name).length > 0) {
      console.log('REFUSED: the author name set for this folder is private. Use the GitHub account name.')
      code = 1
    }
    if (code === 0) console.log('OK: commits carry the GitHub no-reply address and a public name.')
    return code
  }
  if (mode === '--history') {
    const range = argv[1] ?? '--all'
    return report(scanHistory(range), `the history (${range})`)
  }
  if (mode === '--files') return report(scanWorkingFiles(), 'the files')
  if (mode === '--staged') return report(scanStaged(), 'the files about to be committed')
  console.log(`Unknown option ${mode}`)
  return 2
}

// Run only when called as a command, not when the tests import scanText. Both paths are
// resolved, so a run through a linked folder still runs the check.
const calledAsCommand = (() => {
  try {
    return process.argv[1] && realpathSync(process.argv[1]) === realpathSync(fileURLToPath(import.meta.url))
  } catch {
    return false
  }
})()
if (calledAsCommand) process.exit(main(process.argv.slice(2)))
