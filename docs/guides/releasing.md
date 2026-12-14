# Versions and releases

Every merge to `main` gets a version; only some are **released** (tagged, published on GitHub and
installed by `brew upgrade`). CI does both. Nobody pushes to `main` by hand.

## Version, after every merge

CI job `version`:

| The pull request... | Version after the merge |
|---|---|
| didn't change the version (the usual case) | next **patch**: 0.2.0 → 0.2.1 |
| chose its own with `scripts/bump-version.sh minor` (or `major`, or `X.Y.Z`) | that version, not bumped again |

The Unreleased changelog entries move into the new version's dated section; if the pull request listed
none, its title becomes the entry. The release bot commits this to `main` as `Version X.Y.Z [skip ci]`.

## Release, only when asked

CI jobs `release` and `released`. Either:

- add the **`release`** label to the pull request before merging it, or
- run the workflow by hand: Actions › CI › Run workflow, branch `main`, tick **release**. This releases
  the version currently on `main` (for example several patch versions' worth of merges at once).

A release tags `vX.Y.Z` and publishes the GitHub release, with the changelog sections of every version
since the last release as its notes (D-053). It points the Homebrew formula at the new tag (bot commit
`Formula: spike-log X.Y.Z [skip ci]`), then checks that `brew tap` + `brew install
huulam29/spike-log/spike-log` installs that version. Users get it with `brew update && brew upgrade
huulam29/spike-log/spike-log`. Versions that aren't released stay in the changelog; the next release
includes their code and their notes. Releasing a version that is already tagged does nothing.

To choose a minor or major version, on your branch, with the changes listed under Unreleased:

```bash
scripts/bump-version.sh minor
```

## One-time setup

Done once per repository, by an admin, so CI can write to `main` (D-039).

```bash
scripts/setup-release-bot.sh
```

It creates the deploy key "spike-log release bot (CI)" with write access, stores it as the Actions secret
`RELEASE_DEPLOY_KEY`, adds deploy keys to the ruleset's bypass list and creates the `release` label.
Until it has run, the `version` job fails with a message saying so; re-run it afterwards.

## Changelog

[CHANGELOG.md](../../CHANGELOG.md) lists every version, newest at the top, each with its date and what was
Added, Changed or Fixed. Every pull request records its changes under **Unreleased**; CI moves them into
the version's section after the merge.

## For agents

- Don't change the version in `pyproject.toml`, `uv.lock` or the changelog headings; CI does (P9).
  Only when the owner asks for a minor or major version: `scripts/bump-version.sh minor` (or `major`).
- Don't edit the formula's `tag:` line in `Formula/spike-log.rb`; the release job sets it.
- Add the `release` label only when the owner asks for a release. Never create tags or GitHub releases
  by hand.
- Leave the release bot alone: its commits (`Version X.Y.Z [skip ci]`, `Formula: spike-log X.Y.Z
  [skip ci]`, trailer `Release-Bot: yes`) mark where versions start. Don't touch the deploy key, the
  `RELEASE_DEPLOY_KEY` secret or the rulesets, and don't re-run `scripts/setup-release-bot.sh` unless the
  owner asks.

Why CI works this way: D-036 to D-039 in [DECISIONS.md](../DECISIONS.md).
