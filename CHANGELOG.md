# Changelog

All notable changes to sqliteduet are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the version
numbers follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html).
While the version is 0.x, any release may change commands, options or output.

## [Unreleased]

- `tests/demo.py` runs a short local example with synthetic data, in English
  or Korean. The offline tests check its command and output against both READMEs.

## 0.2.0 (2026-12-15)

- Add `--challenge`, a one-time request ID chosen by the receiver. It needs
  `--key-file`, and such receipts use `schema` 2.
- Add `--expect-application-id` and `--expect-user-version` to every command.
- `receive`, `verify` and `restore` accept `--max-age-seconds`. The age is
  checked again after a slow validation.
- Refuse output names reserved for SQLite sidecars and receipts.

## 0.1.0 (2026-12-15)

- `snapshot`, `receive`, `check`, `verify` and `restore` for a live SQLite
  database, with an optional HMAC-signed receipt.

Versions 0.1.0 and 0.2.0 were set in the source on these dates. Neither
has a Git tag. `sqliteduet --version` reports the version of a checkout.
