# Phase 1B: publish the approved preparation only

This adds no builder invocation, npm installation, schedule, or automatic publication.
The existing preparation workflow and its disabled publishing job are unchanged.

## Approved input

- Repository: otu-builder/trace-taxonomy
- Run: 48441764145, attempt 1, workflow ID 447722155
- Preparation main commit: 50006d9ec8a9ae38e53270f474bc95df89882e6d
- Candidate: fungi-genus-v2-d45f19173a38cf35, version 2, 7,658 taxa
- Source SHA-256: e7901520bc36329dc3f8f24fb9175b729b832252576e8e619ce4cd28271b2961
- Builder remains pinned to b0c1f2b79687c2167eab53137d1a56fa23f38694.

approved-publication.json pins original artifact IDs, compressed archive sizes
and SHA-256 values, plus each release asset length/hash. Publication consumes only
the unchanged validated-taxonomy ZIP; the upstream-source pin is historical
reproducibility metadata, not a required publication download. The original full pack is
not committed. Any future candidate requires another reviewed approval change.

## Separate repository configuration and approval

Before publication, separately authorize and configure:

1. Enable GitHub release immutability BEFORE creating/publishing version 2.
2. Create taxonomy-publication environment with at least one required reviewer.
   Restrict deployment to exactly one custom branch policy: main (branch, not tag).
   Prevent approval bypass where available; prevent self-review if the team's
   reviewer arrangements support it. The script checks reviewer and branch policies.
3. Establish the permitted non-force catalog commit to main. Review branch/ruleset
   protection and token capabilities; do not weaken protection automatically.
4. Configure environment secret TAXONOMY_POLICY_READ_TOKEN as a fine-grained
   credential limited to this repository, Administration: read and Metadata: read.
   GitHub's immutability-settings endpoint requires Administration: read, which the
   normal GITHUB_TOKEN cannot request. This credential is used only for that GET;
   it has no write permissions. Environment/branch checks use GITHUB_TOKEN with
   Actions: read. Do not reuse the private-builder token or grant administration write.
5. Set TAXONOMY_PUBLISH_ENABLED=true only after separate publication approval.
6. Review and merge this workflow to main. Dispatch is manual and main-only.

No settings or credentials are configured by this implementation. Failure to read
or satisfy a required setting fails before any release write. Only publish has
contents:write; validation has contents:read/actions:read. No private-builder token
is used. The publisher uses its normal token for environment policy and the separate
read-only policy credential for immutability settings; if GitHub denies that access, stop and arrange narrowly scoped access
rather than bypassing these checks.

## Workflow and readback

Publish approved taxonomy preparation accepts only preparation_run_id=48441764145.
Validation verifies the successful original main run/attempt, expected workflow and
repository, the approved candidate ZIP hash, exact artifact inventory, recorded source hash,
asset hashes, provenance, count, descriptor/schema, and recorded double-build equality.
It does not regenerate taxonomy or rerun the iOS installer; its prior successful
validation is bound by the pinned original provenance/archive hashes.

Validation retains the original candidate ZIP and extracted evidence as a 90-day Actions artifact
(subject to repository retention limits). Publication waits for environment approval,
checks settings, and independently downloads/revalidates the original artifacts.
It calls the existing publisher: recover/create draft, upload missing assets only,
authenticated readback, then publish. Before the final existing atomic non-force
state/catalog commit, the wrapper requires immutable public release status and
unauthenticated download/readback of every exact asset. Transient public delivery
failure leaves a valid unadvertised release and old pointers; never overwrite assets.
Version 1 is not modified. Current Trace's pinned descriptor is not changed.

## Preservation and recovery

The original artifacts expire January 9, 2027 around 00:42 UTC. A verified offline
copy has also been retained outside this temporary Git checkout at:

    C:\Users\Graham\Documents\Trace Taxonomy Evidence\preparation-48441764145

It contains validated-taxonomy.zip, pinned-upstream-source.zip, approval.json and
preservation.json. These are public taxonomy inputs, not credentials. They are
ignored/not committed and require normal independent backup of this local folder.
The 90-day Actions copy extends retention only after an authorized workflow runs;
no workflow has been dispatched during implementation.

To validate retained originals without publication, import publication_only.acquire
with retained=<folder> and a read-only GitHubBackend. Exact original archive hashes
are still mandatory, and a hash-pinned, reviewed preparation-run identity record is checked locally.
The CLI supports --retained <folder> as an explicit recovery source. Its publish
command still requires manual-main dispatch context, repository opt-in and settings.
The workflow now supplies the equivalent commit-pinned retained handoff described below;
never substitute regenerated or re-zipped artifacts.

If upload fails, reuse identical work. If release publication succeeds but public
readback or pointer update fails, preserve the release and retry identical approved
work only after inspection. An already committed state causes stale-plan rejection:
verify public assets and both pointers, then treat the operation as complete.
Conflicting hashes, concurrent state changes, expired original evidence without
retained originals, or unreadable approval settings block publication.

No live release, Actions dispatch, schedule activation, iOS change, or EAS build is
part of this local checkpoint. Keep the daily schedule disabled until an explicitly
approved first publication and public readback have been verified.

Permission reference: https://docs.github.com/en/rest/repos/repos#check-if-immutable-releases-are-enabled-for-a-repository

## Retained-evidence handoff after original GitHub retention

The runner cannot access a Windows folder. No evidence is uploaded by this PR.
After separate approval, use a local staging directory/checkout on a dedicated
`evidence/approved-preparation-48441764145` branch in this SAME repository. Copy the
original validated-taxonomy ZIP, byte-for-byte, to:

    retained-evidence/validated-taxonomy.zip

Verify its approved length/hash before committing and pushing that evidence
branch. Do not merge it to main, add workflows, regenerate, re-zip, or create a
release. Publishing that evidence branch requires separate authorization. These
are public taxonomy inputs; no secrets or scientific observations belong there.
This introduces about 228 KB of compressed candidate evidence plus Git overhead;
retain the evidence branch/commit so Git garbage collection cannot remove it. The
candidate is below GitHub's per-file limit. Git LFS pointer files are not accepted as evidence.

Record and review the full 40-character commit SHA. In a later explicitly approved
manual publication dispatch, supply `retained_evidence_commit=<exact SHA>` and
`approve_retained_evidence=true`. Both validation and publication jobs receive these
inputs. The existing environment reviewer must inspect the selected evidence SHA
as well as the publication request. Blank commit retains the original Actions path;
there is no silent fallback when that path is unavailable.

The retained path uses GITHUB_TOKEN Contents: read to fetch only that fixed candidate path
via GitHub's raw Contents API at the exact commit in this repository. It never
checks out or executes code from the evidence branch, accepts no arbitrary URL,
uses bounded downloads, and enforces the SAME approved candidate ZIP hash before parsing.
Wrong commits/files or changed content fail closed. Environment, policy-read token,
opt-in, main-only checks, immutable release verification and atomic pointer update
are unchanged. No new credential is needed for the handoff.

`evidence/preparation-run-48441764145.json` preserves the sanitized successful run
identity observed via authenticated GitHub API while available. Its canonical-JSON
SHA-256 is pinned in approved-publication.json. Trust comes from that verification
and review of this source commit; it is not a GitHub-signed attestation. Do not use
identity data supplied by an evidence branch. The retained path checks this record
without calling the original run/artifact metadata endpoints, so removal of that
metadata does not prevent recovery. Original-artifact mode still checks live metadata.
The original ZIP digest pins bind the saved identity to the reviewed candidate.

Keep the saved identity record and updated approval manifest with the independent
local evidence backup. The unchanged ZIPs remain authoritative; do not replace the
old originals. Live raw-Contents delivery of the candidate ZIP remains a deployment
check; local tests mock HTTP and verify path, size/hash bounds and failure behavior.

## Candidate verification versus private source reproducibility

Publication no longer downloads, unpacks, CRC-checks, or rehashes the original
Darwin Core bytes, in either original-artifact or retained mode. Previously acquire()
required the upstream ZIP only for a redundant source integrity recheck; the existing
publisher never consumed it. Its recovery decisions use the approved output assets,
prior state hash and remote release readback, so the raw source is not required to
recover a partial publication or a published-but-unadvertised candidate.

The unchanged validated-taxonomy.zip includes the exact pack, descriptor, provenance,
publication plan and second-build equality evidence. Its already-approved archive
SHA-256, asset lengths/hashes, pinned preparation identity and recorded source SHA-256
remain mandatory. All publication approval, immutable release, v1 preservation and
atomic state/catalog safeguards are unchanged. This verifies the previously validated
candidate; it is NOT a fresh reproduction or independent scientific revalidation.
verification.json explicitly reports sourceBytes=not_reverified_during_publication.

Public evidence must contain only the unchanged candidate ZIP and optional concise
attribution/approved identity records. Do not upload pinned-upstream-source.zip to the
evidence branch. Keep its original unchanged ZIP privately archived with source hash,
retrieval metadata and builder/runtime pins for reproducibility. The existing local
Documents evidence folder is not uploaded; independent private backup is recommended.
No private-storage integration or new credential is needed for publication.

Derived-pack redistribution is a separate assessment from mirroring the full source.
The candidate contains taxon IDs, scientific/common names, rank and parent relationships;
it excludes the full vernacular contributor/locality tables and original upstream EML.
Keep attribution to iNaturalist and contributors, official source URL/date/hash and
source rights context in the evidence notice/release notes. Do not label the pack CC0,
MIT or otherwise relicense upstream material without an established basis. The embedded
upstream statement about taxonomic facts is not an explicit worldwide licence; any
remaining derived-pack rights decision should be documented separately. Removing raw
source from public evidence avoids the full-archive redistribution issue; it does not
itself resolve every derived-data licensing question. Do not change or re-zip the
validated candidate to add a notice: use a separate notice/release description.
