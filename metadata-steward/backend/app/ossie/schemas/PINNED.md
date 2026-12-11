# Vendored Apache Ossie JSON Schemas

Pinned copies of the official schemas, used to validate everything MetaLens exports.

- Source: https://github.com/apache/ossie (`main`)
- Commit: `f13900ad3edd6f141eb9030dabd16609236c74db` (2026-12-11)
- Spec version: `0.3.0.dev0` (draft, unreleased)

| File | Upstream path |
|---|---|
| `ossie-schema.json` | `core-spec/ossie-schema.json` |
| `ontology.json` | `ontology/ontology.json` |
| `mapping.json` | `ontology/mapping.json` |

To upgrade: download the new files, update this note and `SPEC_VERSION` in
`app/ossie/adapter.py`, then run `python -m pytest tests/test_ossie.py`.
