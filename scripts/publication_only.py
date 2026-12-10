"""Publish only the independently approved original preparation; never build taxonomy."""
from __future__ import annotations
import argparse, json, os, re, shutil, stat, urllib.request, zipfile
from pathlib import Path
import pipeline as p
from github_backend import GitHubBackend, SafeRedirect

APPROVAL = p.ROOT / 'approved-publication.json'
EXPECTED_FILES = {'result.json', 'first/pack.json', 'first/pack.descriptor.json',
                  'first/provenance.json', 'second/pack.json', 'second/pack.descriptor.json'}

def verify_run(run, approval):
    p.check(run['id'] == approval['runId'] and run['run_attempt'] == approval['runAttempt'], 'Unapproved run/attempt')
    p.check(run['repository']['full_name'] == approval['repository'] and
            run['head_repository']['full_name'] == approval['repository'], 'Wrong run repository')
    p.check(run['status'] == 'completed' and run['conclusion'] == 'success', 'Preparation did not succeed')
    p.check(run['head_branch'] == 'main' and run['head_sha'] == approval['headSha'], 'Unapproved source commit')
    p.check(run['workflow_id'] == approval['workflowId'] and run['path'] == '.github/workflows/taxonomy.yml'
            and run['event'] == 'workflow_dispatch', 'Unexpected preparation workflow')

def verify_artifact(metadata, name, expected, approval):
    p.check(metadata['name'] == name and metadata['id'] == expected['id'] and not metadata['expired'], 'Wrong/expired artifact')
    p.check(metadata['size_in_bytes'] == expected['bytes'] and metadata['digest'] == 'sha256:' + expected['sha256'], 'Artifact digest/size changed')
    r = metadata['workflow_run']
    p.check(r['id'] == approval['runId'] and r['head_sha'] == approval['headSha'] and r['head_branch'] == 'main', 'Artifact run mismatch')

def unpack(path, destination, expected_names):
    # Never extractall: only exact, bounded regular files into a newly owned directory.
    with zipfile.ZipFile(path) as z:
        entries = z.infolist()
        p.check(len(entries) == len(expected_names) and {e.filename for e in entries} == expected_names, 'Unexpected artifact inventory')
        for e in entries:
            p.check(not stat.S_ISLNK(e.external_attr >> 16) and not e.is_dir() and not e.flag_bits & 1,
                    'Unsafe artifact member')
            p.check(0 <= e.file_size <= 100 * 1024**2, 'Artifact member too large')
            target = destination / e.filename
            p.check(target.resolve().is_relative_to(destination.resolve()), 'Unsafe artifact path')
            target.parent.mkdir(parents=True, exist_ok=True)
            with z.open(e) as source, target.open('xb') as out:
                shutil.copyfileobj(source, out, p.CHUNK)

def verify_prepared(work, approval):
    plan = p.read(work / 'result.json'); provenance = p.read(work / 'first/provenance.json')
    p.check(plan['schema'] == 1 and plan['changed'] is True and plan['tag'] == approval['tag'], 'Unapproved candidate')
    p.check(plan['nextState']['packVersion'] == 2 and plan['nextState']['releaseTag'] == approval['tag'], 'Wrong version/tag')
    p.check(plan['nextState']['source']['sha256'] == provenance['source']['sha256'] == approval['sourceSha256'], 'Source hash mismatch')
    c = p.config()
    p.check(provenance['builderRepository'] == c['builderRepository'] and provenance['builderCommit'] == c['builderCommit']
            and provenance['recipe'] == c['recipe'] and provenance['traceConsumerValidation'] == 'passed', 'Invalid validation provenance')
    p.check(provenance['python'] == c['python'] and provenance['node'] == c['node'], 'Runtime pin mismatch')
    p.check(len(plan['assets']) == len(approval['assets']) and {a['name'] for a in plan['assets']} == set(approval['assets']), 'Wrong assets')
    for asset in plan['assets']:
        expected = approval['assets'][asset['name']]; path = work / 'first' / asset['name']
        p.check(asset['length'] == expected['length'] == path.stat().st_size and
                asset['sha256'] == expected['sha256'] == p.digest(path), 'Approved asset changed')
    a, d = p.verify_artifact(work / 'first/pack.json', work / 'first/pack.descriptor.json', c['recipe'], 2)
    p.check(len(a['taxa']) == provenance['taxonCount'] == d['taxonCount'] == approval['taxonCount'], 'Wrong taxon count')
    for name in ['pack.json', 'pack.descriptor.json']:
        p.check((work / 'first' / name).read_bytes() == (work / 'second' / name).read_bytes(), 'Reproducibility evidence differs')
    return plan

def download(backend, artifact_id, target, expected):
    request = urllib.request.Request(backend.base + f'/actions/artifacts/{artifact_id}/zip',
        headers={'Authorization': 'Bearer ' + backend.token, 'Accept': 'application/vnd.github+json'})
    with urllib.request.build_opener(SafeRedirect()).open(request, timeout=90) as response, target.open('xb') as out:
        total = 0
        while chunk := response.read(p.CHUNK):
            total += len(chunk); p.check(total <= expected['bytes'], 'Artifact exceeds approved size'); out.write(chunk)
    p.check(target.stat().st_size == expected['bytes'] and p.digest(target) == expected['sha256'], 'Downloaded artifact changed')

def verify_saved_run(approval):
    evidence = p.ROOT / 'evidence/preparation-run-48441764145.json'
    p.check(p.sha(p.canonical(p.read(evidence))) == approval['runEvidenceSha256'], 'Preserved run identity changed')
    verify_run(p.read(evidence), approval)

def download_retained(backend, commit, name, target, expected):
    # Fixed repository/path and an immutable Git commit, never a caller-supplied URL.
    request = urllib.request.Request(backend.base + f'/contents/retained-evidence/{name}.zip?ref={commit}',
        headers={'Authorization': 'Bearer ' + backend.token, 'Accept': 'application/vnd.github.raw+json'})
    with urllib.request.build_opener(SafeRedirect()).open(request, timeout=90) as response, target.open('xb') as out:
        total = 0
        while chunk := response.read(p.CHUNK):
            total += len(chunk); p.check(total <= expected['bytes'], 'Retained artifact exceeds approved size'); out.write(chunk)
    p.check(target.stat().st_size == expected['bytes'] and p.digest(target) == expected['sha256'], 'Retained artifact changed')

def acquire(backend, destination, approval, downloader=download, retained=None,
            retained_commit=None, retained_approved=False, retained_downloader=download_retained):
    p.check(not (retained is not None and retained_commit is not None), 'Choose one retained source')
    if retained_commit is not None:
        p.check(retained_approved is True and re.fullmatch('[0-9a-f]{40}', retained_commit), 'Explicit retained evidence approval and exact commit required')
    if retained is not None or retained_commit is not None:
        verify_saved_run(approval)
    else:
        verify_run(backend.request(f"/actions/runs/{approval['runId']}"), approval)
    destination.mkdir(parents=True, exist_ok=False)
    # Publication verifies the approved output, not a new build from upstream bytes.
    for name in ('validated-taxonomy',):
        expected = approval['artifacts'][name]
        target = destination / (name + '.zip')
        if retained_commit is not None:
            retained_downloader(backend, retained_commit, name, target, expected)
        elif retained is None:
            metadata = backend.request(f"/actions/artifacts/{expected['id']}")
            verify_artifact(metadata, name, expected, approval)
            downloader(backend, expected['id'], target, expected)
        else:
            original = Path(retained) / (name + '.zip')
            p.check(original.stat().st_size == expected['bytes'] and p.digest(original) == expected['sha256'], 'Retained original artifact changed')
            with original.open('rb') as source, target.open('xb') as out:
                shutil.copyfileobj(source, out, p.CHUNK)
        p.check(target.stat().st_size == expected['bytes'] and p.digest(target) == expected['sha256'], 'Artifact changed')
    work = destination / 'work'; work.mkdir()
    unpack(destination / 'validated-taxonomy.zip', work, EXPECTED_FILES)
    verify_prepared(work, approval)
    (destination / 'approval.json').write_bytes(p.canonical(approval))
    (destination / 'verification.json').write_bytes(p.canonical({
        'schema': 1, 'candidateIntegrity': 'verified_against_approved_hashes',
        'preparationIdentity': 'reviewed_pinned_record' if retained is not None or retained_commit is not None else 'live_github_run',
        'recordedSourceSha256': approval['sourceSha256'],
        'sourceBytes': 'not_reverified_during_publication',
    }))
    if 'runEvidenceSha256' in approval:
        shutil.copyfile(p.ROOT / 'evidence/preparation-run-48441764145.json', destination / 'preparation-run.json')
    return work

def policy_reader(env):
    token = env.get('TAXONOMY_POLICY_READ_TOKEN')
    p.check(bool(token), 'Read-only repository policy credential required')
    return GitHubBackend(p.REPOSITORY, token)

def verify_settings(backend, policy=None):
    p.check((policy or backend).request('/immutable-releases')['enabled'] is True, 'Release immutability must be enabled')
    env = backend.request('/environments/taxonomy-publication')
    p.check(any(r['type'] == 'required_reviewers' and r.get('reviewers') for r in env['protection_rules']), 'Manual environment approval required')
    policy = env['deployment_branch_policy']
    p.check(policy and policy['custom_branch_policies'] is True, 'Main-only environment policy required')
    branches = backend.request('/environments/taxonomy-publication/deployment-branch-policies')['branch_policies']
    p.check(len(branches) == 1 and branches[0]['name'] == 'main' and branches[0]['type'] == 'branch', 'Environment must allow only main')

def verify_public_release(backend, plan):
    release = backend.find(plan['tag'])
    p.check(release and not release['draft'] and release.get('immutable') is True, 'Immutable public release not confirmed')
    p.check(len(release['assets']) == len(plan['assets']), 'Wrong public asset inventory')
    for expected in plan['assets']:
        matches = [a for a in release['assets'] if a['name'] == expected['name']]
        p.check(len(matches) == 1, 'Missing/duplicate public asset')
        url = f"https://github.com/{p.REPOSITORY}/releases/download/{plan['tag']}/{expected['name']}"
        # Public readback deliberately has no Authorization header.
        with urllib.request.build_opener(SafeRedirect()).open(url, timeout=90) as response:
            data = response.read(expected['length'] + 1)
        p.check(len(data) == expected['length'] and p.sha(data) == expected['sha256'], 'Public asset verification failed')

class PublicationBackend(GitHubBackend):
    def __init__(self, token, plan):
        super().__init__(p.REPOSITORY, token); self.plan = plan
    def advance(self, expected, state, catalog):
        verify_public_release(self, self.plan)
        super().advance(expected, state, catalog)

def require_dispatch(env, run_id, approval):
    p.check(env.get('GITHUB_REPOSITORY') == approval['repository'] and env.get('GITHUB_REF') == 'refs/heads/main'
            and env.get('GITHUB_EVENT_NAME') == 'workflow_dispatch', 'Publication requires manual dispatch on main')
    p.check(str(run_id) == str(approval['runId']), 'Unapproved preparation run')

def main():
    parser = argparse.ArgumentParser(); parser.add_argument('command', choices=['validate', 'publish'])
    parser.add_argument('--run-id', required=True); parser.add_argument('--destination', required=True)
    parser.add_argument('--retained', help='Previously retained original artifact ZIPs; exact approved hashes still required')
    parser.add_argument('--retained-commit', default=os.environ.get('RETAINED_EVIDENCE_COMMIT') or None)
    parser.add_argument('--approve-retained', action='store_true', default=os.environ.get('APPROVE_RETAINED_EVIDENCE') == 'true')
    args = parser.parse_args(); approval = p.read(APPROVAL); require_dispatch(os.environ, args.run_id, approval)
    backend = GitHubBackend(p.REPOSITORY, os.environ['GITHUB_TOKEN'])
    if args.command == 'publish':
        p.check(os.environ.get('TAXONOMY_PUBLISH_ENABLED') == 'true', 'Publication repository opt-in required')
        verify_settings(backend, policy_reader(os.environ))
    work = acquire(backend, Path(args.destination), approval, retained=args.retained,
                   retained_commit=args.retained_commit, retained_approved=args.approve_retained)
    if args.command == 'publish':
        plan = verify_prepared(work, approval)
        print(p.publish(work, PublicationBackend(backend.token, plan)))
    else: print('Approved candidate integrity and preparation identity verified; original source hash recorded, source bytes NOT reverified; no builder or publication invoked')

if __name__ == '__main__': main()
