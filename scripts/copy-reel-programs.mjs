#!/usr/bin/env node
// Copies the reel programs into this package, one way, from a horvyn-reels checkout (S4-F6, CC117).
//
// IN PLAIN ENGLISH:
//   /horvyn:reel runs a few small programs on the customer's computer. Their source lives in the
//   private repository horvyn-reels (branch customers), with its own tests. This script copies
//   EXACTLY the files named in skills/reel/programs/CONTENTS.txt into skills/reel/programs/, and
//   removes any other file found there, so the public copy can never drift from the list or carry
//   something private by accident. Nothing in that folder is ever edited by hand.
//
// Usage:   node scripts/copy-reel-programs.mjs <path to horvyn-reels, on branch customers>
// Then:    node --test "tests/*.test.mjs"   (the package test checks the folder against the list)
import { readFileSync, readdirSync, copyFileSync, rmSync, existsSync, writeFileSync } from 'node:fs'
import { createHash } from 'node:crypto'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..')
const PROGRAMS = join(ROOT, 'skills', 'reel', 'programs')
const LIST = 'CONTENTS.txt'
const SUMS = 'CONTENTS.sha256'
// Files at the top of horvyn-reels; every other one is in its scripts/ folder.
const AT_TOP = ['requirements.txt', 'requirements.lock']

/** A file's SHA-256 fingerprint, as text, with Windows line ends made Unix ones (git stores them so). */
export function fingerprint(bytes) {
  const text = Buffer.from(bytes).toString('latin1').replace(/\r\n/g, '\n')
  return createHash('sha256').update(Buffer.from(text, 'latin1')).digest('hex')
}

/** The file names in the list: one per line, comments (#) and blank lines skipped. */
export function listed(text) {
  return text
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter((line) => line && !line.startsWith('#'))
}

function main(argv) {
  const source = argv[0]
  if (!source || !existsSync(join(source, 'scripts', 'reel_common.py'))) {
    console.error('Usage: node scripts/copy-reel-programs.mjs <path to a horvyn-reels checkout>')
    process.exitCode = 2
    return
  }
  const names = listed(readFileSync(join(PROGRAMS, LIST), 'utf8'))
  for (const name of names) {
    const from = AT_TOP.includes(name) ? join(source, name) : join(source, 'scripts', name)
    if (!existsSync(from)) {
      console.error(`Missing in horvyn-reels: ${from}`)
      process.exitCode = 1
      return
    }
    copyFileSync(from, join(PROGRAMS, name))
  }
  for (const name of readdirSync(PROGRAMS)) {
    if (name !== LIST && name !== SUMS && !names.includes(name)) rmSync(join(PROGRAMS, name), { recursive: true, force: true })
  }
  writeFileSync(join(PROGRAMS, SUMS), names.map((n) => `${fingerprint(readFileSync(join(PROGRAMS, n)))}  ${n}\n`).join(''))
  console.log(`Copied ${names.length} files into skills/reel/programs/.`)
}

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) main(process.argv.slice(2))
