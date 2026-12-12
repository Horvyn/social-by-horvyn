# Maintaining this package

This page is for the people who change the package. Customers only need the [README](README.md). The plugin itself does not read this page.

## What this repository is

The Social by Horvyn plugin for Claude. Whatever is on `main` reaches every customer who turned on
**Sync automatically**, so `main` is the product. This repository is **public**: anything committed
here can be read by anyone, forever, even after it is deleted.

## Set up a computer once

From the top of this folder:

```sh
git config core.hooksPath .githooks
git config user.name "Horvyn"
git config user.email "<id>+<account>@users.noreply.github.com"
```

The last line is the GitHub account's private no-reply address (GitHub, Settings, Emails). Then create
the file `.leak-names` at the top of the folder with the private first names to block, one per line.
Git ignores that file, so it never leaves the computer.

## The leak check

`scripts/leak-check.mjs` refuses keys, internet addresses, private hosts and app addresses, the
database's master role name, local computer paths, real e-mail addresses and the private names. It
runs by itself:

- before every commit (`.githooks/pre-commit`): the files being committed, the author name and e-mail;
- before every push (`.githooks/pre-push`): only `main` may be pushed, and every commit being pushed is
  read from git (files, message, names);
- on GitHub for every push (`.github/workflows/leak-check.yml`), with the names from the repository
  secret `LEAK_PRIVATE_NAMES`.

Without a name list (the file or the secret) it refuses everything. Never skip it with `--no-verify`.
If a key ever reaches this repository, it counts as burned: switch it off and make a new one.

## The reel programs

`skills/reel/programs/` is a COPY, never edited here. Its source is the private repository
`horvyn-reels`, branch `customers`. To update it: run that repository's tests on Windows
(`py -3 -m unittest discover -s tests`), then

```sh
node scripts/copy-reel-programs.mjs <path to horvyn-reels on branch customers>
```

The copy takes exactly the files listed in `skills/reel/programs/CONTENTS.txt` and removes any other;
a package test checks the folder against the list, and the leak check reads every file.

## Before every push

```sh
node --test "tests/*.test.mjs"
claude plugin validate .
```

The validator runs on the laptop only: GitHub's machines do not have Claude Code.

## Undo a bad change

Revert the commit on `main` and push. Customers with Sync automatically get the fix at once, the
others at their next Check for updates. A revert does not take back what was already public.
