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

approved-publication.json pins both original artifact IDs, compressed archive sizes
and SHA-256 values, plus each release asset length/hash. The original full pack is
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
repository, both archive hashes, source ZIP integrity/hash, exact artifact inventory,
asset hashes, provenance, count, descriptor/schema, and recorded double-build equality.
It does not regenerate taxonomy or rerun the iOS installer; its prior successful
validation is bound by the pinned original provenance/archive hashes.

Validation retains original ZIPs and extracted evidence as a 90-day Actions artifact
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
are still mandatory, and the original successful run identity is checked online.
The CLI supports --retained <folder> as an explicit recovery source. Its publish
command still requires manual-main dispatch context, repository opt-in and settings.
Using this option in a future workflow requires a reviewed retained-artifact handoff;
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
