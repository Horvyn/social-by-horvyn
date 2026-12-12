// Tests for the leak check's reading rules (scripts/leak-check.mjs).
//
// IN PLAIN ENGLISH: this repository is public. The leak check is what stops a key, a private
// address or a private name from ever being published. These tests plant each kind of leak in a
// piece of text and prove the check catches it, and prove that clean text passes.
//
// Every planted value is FAKE and is built while the test runs, so this file itself contains no
// key, no real address and no private name (the leak check scans this file too).
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { scanText, scanFile, decodeBytes, loadPrivateNames } from '../scripts/leak-check.mjs'

// A fake value of the given length, made of one repeated character.
const fill = (ch, n) => ch.repeat(n)
// The names of the rules that fired on a piece of text.
const rulesFor = (text, options) => scanText('sample.md', text, options).map((f) => f.rule)

test('clean package text passes', () => {
  const clean = [
    'Type /horvyn:post in the Code tab.',
    'Connector: https://social.horvyn.com/api/claude',
    'Marketplace: horvyn/social-by-horvyn',
    'Commits: 1+someone@users.noreply.github.com',
    'Claude Desktop 7.37095.0 or later.',
    'A risk-management-and-compliance-checklist-for-everyone is not a key.',
    'Philosophie, téléphone, the time 12:30:45, std::string.',
  ].join('\n')
  assert.deepEqual(rulesFor(clean), [])
})

test('a connector key shape is caught', () => {
  const key = '12345678-1234-1234-1234-123456789abc' + '.' + fill('a', 40)
  assert.ok(rulesFor(`key: ${key}`).includes('connector key'))
})

test('a JWT is caught', () => {
  const jwt = 'ey' + 'J' + fill('a', 20) + '.ey' + 'J' + fill('b', 20) + '.' + fill('c', 20)
  assert.ok(rulesFor(jwt).includes('JWT'))
})

test('each vendor key shape is caught, including ones with - and _ inside', () => {
  const mixed = 'Ab3_dEf9-GhIjKlMnOpQrStUvWxYz0123456789'
  const samples = {
    anthropic: 'sk' + '-ant-' + 'api03-' + mixed,
    openaiLegacy: 'sk' + '-' + fill('x', 48),
    openaiProject: 'sk' + '-proj-' + mixed,
    openaiService: 'sk' + '-svcacct-' + mixed,
    openaiAdmin: 'sk' + '-admin-' + mixed,
    openaiMarker: 'abc' + 'T3Blbk' + 'FJ' + 'xyz',
    stripeSecret: 'sk' + '_live_' + fill('x', 20),
    stripeRestricted: 'rk' + '_live_' + fill('x', 20),
    stripePublishable: 'pk' + '_test_' + fill('x', 20),
    stripeWebhook: 'whsec' + '_' + fill('x', 20),
    resend: 're' + '_' + fill('x', 8) + '_' + fill('y', 12),
    google: 'AI' + 'za' + fill('x', 35),
    github: 'gh' + 'p_' + fill('x', 36),
    githubPat: 'github' + '_pat_' + fill('x', 30),
    supabase: 'sb' + '_secret_' + mixed,
    alarm: 'https://hc-' + 'ping.com/' + '12345678-1234-1234-1234-123456789abc',
    pem: '-----BEGIN ' + 'PRIVATE KEY-----',
    pgp: '-----BEGIN PGP ' + 'PRIVATE KEY BLOCK-----',
  }
  for (const [name, s] of Object.entries(samples)) assert.ok(rulesFor(s).includes('vendor key'), name)
})

test('a password inside an address is caught', () => {
  assert.ok(rulesFor('postgres://' + 'user:' + 'S3cret' + '@' + 'localhost:5432/db').includes('password in an address'))
})

test('any IP address is caught, in its usual and less usual forms (documentation ranges)', () => {
  const v4 = ['203', '0', '113', '7'].join('.')
  for (const s of [`server ${v4}`, `HOST_${v4}`, `ip${v4}:22`, ['203', '000', '113', '007'].join('.')]) {
    assert.ok(rulesFor(s).includes('IP address'), s)
  }
  assert.ok(rulesFor('server 2001' + ':db8:28:1234::1').includes('IP address'))
  assert.deepEqual(rulesFor('version 1.2.3.999'), [])
})

test('a horvyn.com host other than the public app is caught', () => {
  assert.ok(rulesFor('https://' + 'api' + '.social.horvyn.com/rest').includes('private host'))
  assert.ok(rulesFor('https://' + 'STUDIO' + '.Horvyn.com').includes('private host'))
})

test('an app address other than /api/claude is caught, however it is written', () => {
  const other = 'conn' + 'ector'
  for (const s of [
    'https://social.horvyn.com/api/' + other,
    'see api/' + other + '/route.ts',
    'app\\api\\' + other + '\\route.ts',
    '/API/' + other,
    '%2Fapi%2F' + other,
    'https:\\/\\/social.horvyn.com\\/api\\/' + other,
  ]) {
    assert.ok(rulesFor(s).includes('private API path'), s)
  }
})

test('the database master role name is caught, however it is written', () => {
  for (const s of ['service' + '_role', 'service' + '-role', 'service' + 'RoleKey', 'the service' + ' role']) {
    assert.ok(rulesFor(s).includes('database role'), s)
  }
})

test('local computer paths are caught', () => {
  for (const s of [
    '/Us' + 'ers/x/project', '/c/us' + 'ers/x', 'C' + ':\\Projects\\x', 'c' + ':/us' + 'ers/x',
    '/ho' + 'me/x/project', '/ro' + 'ot/.ssh/id', '/o' + 'pt/stack', '~/pro' + 'jects/x', '\\\\w' + 'sl$\\Ubuntu',
  ]) {
    assert.ok(rulesFor(s).includes('local path'), s)
  }
})

test('a real e-mail address is caught, a GitHub no-reply one is not', () => {
  assert.ok(rulesFor('write to someone' + '@' + 'example.com').includes('e-mail address'))
  assert.deepEqual(rulesFor('1+a' + '@' + 'users.noreply.github.com'), [])
})

test('private names are caught in every common disguise', () => {
  const options = { names: new Set(['testword']) }
  for (const s of ['Hello Testword', 'TESTWORD', 'Tèstword', 'Test​word', 'testword_line', 'TestwordLine', 'Téstword']) {
    assert.ok(rulesFor(s, options).includes('private name'), JSON.stringify(s))
  }
  assert.deepEqual(rulesFor('Hello world, testwords', options), [])
})

test('the private-name list is read from the secret, or else the laptop file, and is null when absent', () => {
  const none = { env: {}, file: 'no-such-file' }
  assert.equal(loadPrivateNames(none), null)
  assert.equal(loadPrivateNames({ env: { LEAK_PRIVATE_NAMES: ' , ' }, file: 'no-such-file' }), null)
  assert.deepEqual(loadPrivateNames({ env: { LEAK_PRIVATE_NAMES: 'Anna, Bérénice\nCLARA' }, file: 'no-such-file' }), new Set(['anna', 'berenice', 'clara']))
})

test('the real list (laptop file or GitHub secret) is present and catches each name', () => {
  const names = loadPrivateNames()
  assert.ok(names, 'the private-name list is missing: .leak-names on the laptop, LEAK_PRIVATE_NAMES on GitHub')
  assert.equal(names.size, 2)
  // Each name is taken from the private list itself, so no name is spelled in this file.
  for (const name of names) {
    const capital = name[0].toUpperCase() + name.slice(1)
    for (const s of [`${capital} wrote this`, `${name}-spec`, `${capital}Smith`]) {
      assert.ok(rulesFor(s, { names }).includes('private name'), 'a name in: ' + s.replace(name, '…').replace(capital, '…'))
    }
  }
})

test('a GitHub no-reply address is allowed even when it holds a private word, nothing else is', () => {
  const names = new Set(['testword'])
  assert.deepEqual(rulesFor('Author: Horvyn <1+testword-x' + '@' + 'users.noreply.github.com>', { names }), [])
  assert.ok(rulesFor('https://github.com/testword-x', { names }).includes('private name'))
})

test('UTF-16 text is decoded and checked, with or without a byte-order mark', () => {
  const text = 'server ' + ['203', '0', '113', '7'].join('.')
  const le = Buffer.concat([Buffer.from([0xff, 0xfe]), Buffer.from(text, 'utf16le')])
  const leNoMark = Buffer.from(text, 'utf16le')
  const be = Buffer.from(le).swap16()
  for (const bytes of [le, leNoMark, be]) {
    assert.equal(decodeBytes(bytes), text)
    assert.ok(scanFile('notes.txt', bytes).some((f) => f.rule === 'IP address'))
  }
})

test('a file that is not plain text is refused, not skipped', () => {
  const picture = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 0x00, 0x00, 0x00, 0x0d, 0x49, 0x48])
  assert.ok(scanFile('shot.png', picture).some((f) => f.rule.startsWith('not plain text')))
})

test('a private thing in a file NAME is caught', () => {
  const name = 'notes-' + ['203', '0', '113', '7'].join('.') + '.md'
  assert.ok(scanFile(name, Buffer.from('clean')).some((f) => f.rule === 'IP address'))
})
