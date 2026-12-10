# Trace taxonomy phase 1 â€” LOCAL REVIEW, NOT DEPLOYED

This repository owns monitoring, orchestration, publication state and catalog.
The Taxon Pack builder remains in `otu-builder/field-survey-app/tools/taxon_pack_builder`.
No duplicate builder, new JSON schema or SQLite download format is introduced.

## Pins and safety defaults

`pipeline.json` pins builder commit b0c1f2b79687c2167eab53137d1a56fa23f38694,
Python 3.12.14, Node 24.20.0 and the existing Fungi 47170:genus recipe. The app
checkpoint ec433512a5a3e59927cd4a54938c6d8ec8524ccd changes documentation only;
the builder and consumer files match the published b0c1f2b checkpoint.
Actions are pinned to verified upstream commit SHAs. Ubuntu 24.04 is the CI target.
Record the actual runner image/run revision with the retained run logs; the hosted
runner image is maintained by GitHub, not an immutable container digest.

The workflow contains only workflow_dispatch. Its daily `0 2 * * *` UTC schedule
is COMMENTED OUT. The publication job is unconditionally disabled with `if: ${{ false }}` for
initial deployment. Future publication requires a separately reviewed workflow
change as well as dispatch input/repository variable and environment approval. None is activated by these local files.
Only the publish job has contents:write. Prepare has contents:read; checkout does
not persist credentials. Never run publication against real GitHub during tests.

The initial state/catalog describe the existing September v1 release. Its source
archive hash is unknown and deliberately null. First valid monitoring run therefore
builds a candidate v2; it cannot claim the old upstream bytes were unchanged.
No existing release is edited, deleted or replaced. Current Trace still has a
pinned descriptor URL: this new catalog alone does not update deployed iOS apps.

## Monitoring and reproducibility

Source: https://www.inaturalist.org/taxa/inaturalist-taxonomy.dwca.zip
The official developer guidance says monthly taxonomy updates, not a guaranteed
publication day: https://www.inaturalist.org/pages/developers
Check daily at 02:00 UTC after approval; GitHub schedules are best-effort.

A cached archive is SHA-256 checked against published state before ETag/Last-Modified
conditional requests are allowed. HTTP 304 requires that verified cache and a new
CRC check. Otherwise request full bytes, enforce Content-Length/size limits, ZIP
CRC/inventory safety, and hash the stream. Interrupted .part downloads are removed.
An unavailable or invalid candidate cannot change state/catalog. Unchanged input
(source hash + builder pin + recipe + runtime pins/target) exits without generating/publishing a pack.

Snapshot identity is `inat-dwca-sha256:<full hash>`. Provenance records URL, resolved
URL where available, hash, lengths, HTTP validators/result, retrieval time, builder
commit, recipe, runtime versions/platform, chosen createdAt and selected taxa count.
Pack metadata timestamps are fixed for both generation passes. Builds must match
byte-for-byte. Windows and Linux text newline behavior can differ in the existing
builder: reproducibility means the recorded pinned execution environment and
metadata, not an untested cross-platform byte-identity promise.

Retain the original validated source ZIP. The workflow keeps changed-source candidates and validated
payload run artifacts for 30 days; unchanged daily checks do not duplicate source artifacts; cache is ONLY an optimization, never permanent
snapshot retention. Approve longer-term storage/cost policy before relying on old
snapshot reproducibility. Local synthetic tests do not establish live archive size
or full-dataset performance. Source bound 2 GiB; expanded ZIP bound 16 GiB; <=4096
members; pack bound 64 MiB. Larger inputs fail closed and require reviewed limits.

## Local reproduction

Check out the exact builder commit separately. Install its lockfile with
`npm ci --ignore-scripts` (no native build); existing local dependencies can be reused.
Set TRACE_BUILDER_PATH to that checkout, then run:

    python -m unittest discover -s tests -v
    python -m unittest discover -s tools/taxon_pack_builder/tests

Run the second command from the builder checkout. No real remote writes are used.
Preparation against an independently retained snapshot:

    python scripts/pipeline.py prepare --builder <checkout> --work <new-directory> --snapshot <source.zip> --sha256 <full-hash> --created-at <recorded-UTC-time>

For exact pack replay, use the recorded prior state/version and timestamp via
--state and --created-at. --force allocates a NEW version; it never rewrites an old
version. To retry a failed publication, reuse the ORIGINAL validated run artifact
(result.json plus first/ assets); do not manufacture a new retrieval/provenance
record and overwrite an existing asset. Examples are instructions, not permission
to publish. CLI publication has a separate explicit environment/event gate.

The Node compatibility adapter invokes the exact pinned Trace descriptor parser
and artifact integrity validator, mocking only OS-backed SHA-256 with Node SHA-256.
It also extracts the pinned installer functions/schema into an in-memory Node SQLite
adapter: actual SQL, readback, duplicate install, older-version retention and injected
rollback are exercised. Maintenance admission and the Expo iOS bridge are not emulated.
No application, live database or migration changes are made.

## Candidate layout and publication ordering

    fungi-genus-v2-<input-fingerprint-prefix>/
      pack.json
      pack.descriptor.json
      provenance.json

work/result.json binds all three asset lengths/hashes, prior state hash, next state
and catalog. Next catalog schema 1 contains id/version/schemaVersion, taxonomySnapshot,
coverage, sourceSha256, descriptorUrl and publication metadata. The descriptor retains
current Trace manifestVersion 1/schemaVersion 1 and artifactBytes/artifactSha256.

Validate twice + Trace consumer -> create/recover draft -> upload missing assets ->
verify ALL remote asset bytes -> publish release -> confirm release is public -> commit state/current.json and
catalog.json TOGETHER using a non-force Git ref fast-forward. Workflow concurrency
serializes all monitor/publish runs. State/hash and head checks reject stale work;
the final non-force ref update rejects a concurrent branch advance. A crash after
release publication may leave a valid unadvertised release; replay identical work
to advance pointers. A conflicting published asset fails; there is no delete,
overwrite, upload --clobber or force push path. Previous valid releases stay usable.
Do not assume repository admins or third parties cannot modify GitHub assets:
restrict write access and enable GitHub release immutability where available.

## Before external deployment

1. Review this diff and synthetic results. No local files have been pushed.
2. The pinned builder repository is PRIVATE. Its exact commit was verified through
   authenticated read access. Configure a scoped contents:read TRACE_BUILDER_READ_TOKEN
   or GitHub App credential: the publishing repository currently has no such secret.
   Its GITHUB_TOKEN cannot read the other private repository. Preparation fails early
   with a clear message if the credential is missing; there is no token fallback.
3. Configure taxonomy-publication environment approval and branch restrictions.
   Protected main may require a reviewed publish bot exception or a different
   approved pointer-update process; do not weaken branch protections automatically.
4. Keep TAXONOMY_PUBLISH_ENABLED unset. With separate push/merge approval, deploy
   manual-only workflow and run a real preparation-only job. Measure memory, disk,
   runtime and dependency installation; inspect full-data output and provenance.
5. Review source/pack counts and size drift, retained snapshot policy and catalog
   semantics. A successful synthetic fixture is not a full-live-source validation.
6. Separately approve a first real publication; replace the hard-disabled job condition
   with the reviewed changed/input/variable condition, configure the repository
   variable and use the environment reviewer and manual publish input. Verify catalog readback.
7. Only after that approval/verification, uncomment daily 02:00 UTC schedule.
   Scheduled publication then uses the same repository/environment gates. Monitor
   failures and inactivity-disabled schedules; keep manual recovery available.

## Capacity review — December 9, 2026

The prior 20–30 GiB free-disk estimate is superseded by measurement. Public standard
ubuntu-24.04 runners provide 4 CPUs, 16 GB RAM and 14 GB SSD according to GitHub:
https://docs.github.com/en/actions/reference/runners/github-hosted-runners

The official archive retrieved for local measurement had Last-Modified
2026-12-01T23:35:02Z and SHA-256
`e7901520bc36329dc3f8f24fb9175b729b832252576e8e619ce4cd28271b2961`:

| Item | Measured size/result |
|---|---:|
| Compressed archive | 81,561,232 bytes (77.78 MiB) |
| Expanded ZIP inventory | 612,737,007 bytes (584.35 MiB), 1,220 entries |
| taxa.csv expanded | 416,779,591 bytes |
| Two output sets plus plan/provenance | 2,661,418 bytes |
| Existing installed dependency tree | 705,328,445 bytes |
| Pinned builder tracked checkout | 26,360,079 bytes (Git metadata extra) |
| Two complete builds + validation | 76.6 seconds on Windows, not a Linux timing claim |
| Builder child peak working set | 1,236,226,048 bytes |
| Sampled aggregate parent/child peak | 1,260,814,336 bytes (1.17 GiB) |
| Result | 7,658 taxa; byte-identical double build; Trace validators and in-memory SQLite installation/rollback passed |

The builder reads members directly from ZIP. Expanded size is NOT staged on disk.
Two builds run sequentially in separate child processes, so their taxonomy RAM is
not cumulative. Existing cache plus a replacement .part needs approximately 156 MiB
for this archive; outputs are about 2.54 MiB. Allow extra space for Git, npm download/
extraction cache, runtime setup and artifact/cache compression. No unrelated SDK or
runner directory cleanup is necessary. The workflow measures df/free, records Linux /usr/bin/time -v output, and requires
4 GiB free AFTER dependency installation. Download also checks dynamic headroom of
three incoming archive sizes plus 512 MiB; unknown-length responses use the 2 GiB
upper bound. Insufficient space fails before writing the new archive.

Standard public Linux runner capacity is justified for this measured recipe, with
substantial memory headroom. Actual Linux peak/time and runner free space still
need the first approved preparation-only execution; no compatibility guarantee is
made from Windows alone. If input grows or limits are exceeded, fail and review
rather than deleting runner/user files or weakening validation.

Changed-source and manual-regeneration artifacts can be large; approve retention/
storage limits. The actual archive exposed and corrected the original 1,000-entry
limit; 4,096 remains bounded and is regression tested. No source ZIP or generated
pack is committed. Local outputs remain ignored under .cache.

## Initial deployment and interrupted publication

Commit/push approval is separate. The current workflow can be merged to main with
NO schedule trigger, publication hard-disabled and only preparation runnable via
workflow_dispatch. A dispatch with publish=true still cannot allocate the publish
job. Initial source deployment introduces the explicit v1 baseline state/catalog;
a preparation execution never modifies either file or any release. Inspect the
result artifact before separately approving publication or enabling a schedule.

Publication recovery tests distinguish failures before publication, valid releases
left unadvertised after a failed catalog update, and a lost acknowledgment after
both pointers committed. Replaying original validated work can finish an update
when state/head still permit it. If pointers already committed, stale-plan rejection
prevents further mutation: inspect current state/catalog and remote asset hashes,
then consider the operation complete. Do not force an old pointer or rebuild with
new timestamps to overwrite an existing asset. A concurrent/unrelated state change
requires fresh review; no automatic retry or rollback to an older catalog.

Phase 1 excludes requested-pack queue/API, push notifications, direct SQLite assets,
iOS discovery UI and EAS builds. Those remain separate reviewed phases.

Machine-readable local measurements: `docs/capacity-2026-12-09.json`.

## Phase 1B publication-only preparation

See [publication-only safeguards and repository prerequisites](docs/publication-only.md).
The first Linux preparation passed; this new workflow reuses its exact approved
artifacts without generation. Publication settings, approval, push/merge and dispatch
remain separate authorized steps; daily scheduling stays disabled.
