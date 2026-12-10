"""Local preparation + explicitly gated publication. Standard library only."""
from __future__ import annotations
import argparse, hashlib, json, os, platform, re, shutil, stat, subprocess, sys, urllib.error, urllib.request, zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parent.parent
REPOSITORY = 'otu-builder/trace-taxonomy'
CHUNK = 1024 * 1024
MAX_SOURCE = 2 * 1024**3
MAX_EXPANDED = 16 * 1024**3
MAX_ENTRIES = 4096

class PipelineError(ValueError): pass

def canonical(value): return (json.dumps(value, sort_keys=True, indent=2, ensure_ascii=False) + '\n').encode()
def sha(data): return hashlib.sha256(data).hexdigest()
def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for b in iter(lambda: f.read(CHUNK), b''): h.update(b)
    return h.hexdigest()
def input_fingerprint(c, source_hash):
    return sha(canonical({'builder':c['builderCommit'], 'recipe':c['recipe'], 'sourceSha256':source_hash,
                          'python':c['python'], 'node':c['node'], 'target':'ubuntu-24.04'}))

def check(value, message):
    if not value: raise PipelineError(message)
def read(path): return json.loads(Path(path).read_text(encoding='utf-8'))
def config():
    c = read(ROOT / 'pipeline.json')
    check(c['schema'] == 1 and c['recipe']['coverage'] == ['47170:genus'] and c['recipe']['id'] == 'inat-fungi-genus', 'Unsupported recipe')
    check(re.fullmatch('[0-9a-f]{40}', c['builderCommit']), 'Unpinned builder')
    check(c['sourceUrl'] == 'https://www.inaturalist.org/taxa/inaturalist-taxonomy.dwca.zip', 'Unexpected source')
    return c

def validate_zip(path):
    check(Path(path).stat().st_size <= MAX_SOURCE, 'Source too large')
    with zipfile.ZipFile(path) as z:
        entries = z.infolist(); names = [e.filename for e in entries]
        check(0 < len(entries) <= MAX_ENTRIES and len(names) == len(set(names)), 'Duplicate/invalid ZIP inventory')
        check(sum(e.file_size for e in entries) <= MAX_EXPANDED, 'Expanded source too large')
        for e in entries:
            p = PurePosixPath(e.filename)
            check(not p.is_absolute() and '..' not in p.parts and '\\' not in e.filename and ':' not in e.filename and not stat.S_ISLNK(e.external_attr >> 16), 'Unsafe ZIP member')
            check(not e.flag_bits & 1, 'Encrypted source unsupported')
        check(z.testzip() is None, 'Source CRC mismatch')
        check(sum(PurePosixPath(n).name.lower() == 'taxa.csv' for n in names) == 1, 'Missing/duplicate taxa.csv')

def retrieve(url, cache, previous, opener=urllib.request.urlopen):
    cache = Path(cache); cache.parent.mkdir(parents=True, exist_ok=True)
    valid_cache = bool(previous and previous.get('sha256') and cache.is_file() and digest(cache) == previous['sha256'])
    headers = {'User-Agent': 'Trace-taxonomy-monitor/1', 'Accept-Encoding': 'identity'}
    if valid_cache:
        if previous.get('etag'): headers['If-None-Match'] = previous['etag']
        if previous.get('lastModified'): headers['If-Modified-Since'] = previous['lastModified']
    part = cache.with_suffix('.part')
    try:
        try: response = opener(urllib.request.Request(url, headers=headers), timeout=90)
        except urllib.error.HTTPError as e:
            if e.code != 304: raise
            check(valid_cache, '304 without verified cached archive')
            validate_zip(cache)
            return {**previous, 'retrievedAt': datetime.now(timezone.utc).isoformat(), 'httpStatus': 304, 'cacheReverified': True}
        with response:
            check(response.status == 200 and response.geturl().startswith('https://'), 'Unexpected source response')
            length = response.headers.get('Content-Length')
            planned = int(length) if length is not None else MAX_SOURCE
            check(0 <= planned <= MAX_SOURCE, 'Source exceeds download bound')
            check(shutil.disk_usage(cache.parent).free >= 3 * planned + 512 * 1024**2,
                  'Insufficient disk headroom for source/staging')
            total = 0
            with part.open('wb') as f:
                while b := response.read(CHUNK):
                    total += len(b); check(total <= MAX_SOURCE, 'Source exceeds bound'); f.write(b)
            expected = response.headers.get('Content-Length')
            check(expected is None or int(expected) == total, 'Truncated HTTP body')
            validate_zip(part)
            result = {'url': url, 'sha256': digest(part), 'bytes': total,
                      'etag': response.headers.get('ETag'), 'lastModified': response.headers.get('Last-Modified'),
                      'retrievedAt': datetime.now(timezone.utc).isoformat(), 'httpStatus': 200,
                      'finalUrl': response.geturl()}
        part.replace(cache)
        return result
    finally:
        part.unlink(missing_ok=True)

def verify_artifact(artifact, descriptor, recipe, version):
    check(Path(artifact).stat().st_size <= 64 * 1024**2, 'Pack exceeds phase-1 memory bound')
    a, d = read(artifact), read(descriptor)
    check(a['id'] == recipe['id'] == d['id'] and a['version'] == version == d['version'], 'Wrong family/version')
    check(a['schemaVersion'] == d['schemaVersion'] == 1 and d['manifestVersion'] == 1, 'Unsupported schema')
    check(a['coverage'] == d['coverage'] and len(a['coverage']) == 1 and a['coverage'][0]['rootTaxonId'] == 47170 and a['coverage'][0]['detailLevel'] == 'genus', 'Wrong coverage')
    taxa = a['taxa']; ids = {t['taxonId'] for t in taxa}
    check(len(ids) == len(taxa) == d['taxonCount'] and 47170 in ids, 'Invalid taxa count/root')
    for t in taxa:
        check(t['parentTaxonId'] is None or t['parentTaxonId'] in ids, 'Missing ancestor')
    check(d['artifactSha256'] == digest(artifact) and d['artifactBytes'] == Path(artifact).stat().st_size, 'Artifact integrity mismatch')
    check(any(t['rank'] == 'genus' for t in taxa), 'No genus records in genus pack')
    check(a['taxonomySnapshot'] == d['taxonomySnapshot'], 'Snapshot mismatch')
    return a, d

def build(builder, source, output, c, version, snapshot, created, url, runner=subprocess.run):
    output = Path(output); output.mkdir(parents=True, exist_ok=False)
    artifact = output / 'pack.json'
    args = [sys.executable, '-m', 'tools.taxon_pack_builder.cli', str(Path(source).resolve()), str(artifact.resolve()),
            '--pack-id', c['recipe']['id'], '--pack-version', str(version), '--schema-version', '1',
            '--taxonomy-snapshot', snapshot, '--name', c['recipe']['name'], '--created-at', created,
            '--source', c['sourceUrl'], '--coverage', '47170:genus', '--artifact-url', url]
    runner(args, cwd=builder, check=True, capture_output=True)
    return artifact, output / 'pack.descriptor.json'

def prepare(builder, work, state_path, cache, *, force=False, snapshot_file=None, expected_sha=None, created=None, fetcher=retrieve, builder_fn=build, consumer=None):
    c = config(); builder = Path(builder).resolve(); work = Path(work); work.mkdir(parents=True, exist_ok=False)
    revision = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=builder, text=True).strip()
    check(revision == c['builderCommit'], 'Builder checkout does not match pin')
    check(not subprocess.check_output(['git', 'status', '--porcelain', '--untracked-files=no'], cwd=builder).strip(), 'Builder has tracked modifications')
    state_bytes = Path(state_path).read_bytes(); state = json.loads(state_bytes)
    check(state['schema'] == 1 and type(state['packVersion']) is int and state['packVersion'] >= 1, 'Invalid state')
    if snapshot_file:
        check(expected_sha and digest(snapshot_file) == expected_sha, 'Pinned snapshot hash mismatch')
        validate_zip(snapshot_file); source_file = Path(snapshot_file)
        source = {'url': c['sourceUrl'], 'sha256': expected_sha, 'bytes': source_file.stat().st_size, 'retrievedAt': datetime.now(timezone.utc).isoformat(), 'httpStatus': 'local-pinned'}
    else:
        source = fetcher(c['sourceUrl'], cache, state.get('source')); source_file = Path(cache)
    fingerprint = input_fingerprint(c, source['sha256'])
    if state.get('inputFingerprint') == fingerprint and not force:
        result = {'schema': 1, 'changed': False, 'source': source}; (work / 'result.json').write_bytes(canonical(result)); return result
    version = state['packVersion'] + 1
    created = created or datetime.now(timezone.utc).isoformat()
    # Validate timestamp rather than accept unbounded/free-form release metadata.
    datetime.fromisoformat(created.replace('Z', '+00:00'))
    snapshot = 'inat-dwca-sha256:' + source['sha256']
    tag = f'fungi-genus-v{version}-{fingerprint[:16]}'
    url = f'https://github.com/{REPOSITORY}/releases/download/{tag}/pack.json'
    a, d = builder_fn(builder, source_file, work / 'first', c, version, snapshot, created, url)
    verify_artifact(a, d, c['recipe'], version)
    a2, d2 = builder_fn(builder, source_file, work / 'second', c, version, snapshot, created, url)
    check(a.read_bytes() == a2.read_bytes() and d.read_bytes() == d2.read_bytes(), 'Non-reproducible builder output')
    if consumer: consumer(builder, a, d)
    else: subprocess.run(['node', str(ROOT / 'scripts/verify_trace.cjs'), str(builder), str(a), str(d)], check=True)
    provenance = {'schema': 1, 'source': source, 'snapshot': snapshot, 'builderRepository': c['builderRepository'],
                  'builderCommit': revision, 'recipe': c['recipe'], 'python': c['python'], 'node': c['node'],
                  'createdAt': created, 'inputFingerprint': fingerprint, 'taxonCount': read(d)['taxonCount'],
                  'execution': {'platform': platform.platform(), 'python': platform.python_version(),
                                'node': subprocess.check_output(['node', '--version'], text=True).strip()},
                  'traceConsumerValidation': 'passed'}
    (work / 'first/provenance.json').write_bytes(canonical(provenance))
    catalog = {'schema': 1, 'packs': [{**{k: read(d)[k] for k in ['id', 'version', 'schemaVersion', 'taxonomySnapshot', 'coverage']},
                                    'sourceSha256': source['sha256'], 'descriptorUrl': url.replace('pack.json', 'pack.descriptor.json'), 'publishedAt': created}]}
    next_state = {'schema': 1, 'packVersion': version, 'releaseTag': tag, 'source': source, 'inputFingerprint': fingerprint}
    result = {'schema': 1, 'changed': True, 'expectedStateSha256': sha(state_bytes), 'tag': tag,
              'inputFingerprint': fingerprint, 'catalog': catalog, 'nextState': next_state,
              'assets': [{'name': p.name, 'length': p.stat().st_size, 'sha256': digest(p)} for p in [a, d, work / 'first/provenance.json']]}
    (work / 'result.json').write_bytes(canonical(result)); return result

def publish(work, backend):
    work = Path(work); plan = read(work / 'result.json')
    check(plan['schema'] == 1, 'Unsupported plan')
    if not plan['changed']: return 'unchanged'
    c = config(); version = plan['nextState']['packVersion']; tag = plan['tag']
    check(re.fullmatch(r'fungi-genus-v[2-9][0-9]*-[0-9a-f]{16}|fungi-genus-v1[0-9]+-[0-9a-f]{16}', tag), 'Unsafe release tag')
    check({a['name'] for a in plan['assets']} == {'pack.json', 'pack.descriptor.json', 'provenance.json'} and len(plan['assets']) == 3, 'Invalid asset inventory')
    for a in plan['assets']:
        p = work / 'first' / a['name']; check(p.stat().st_size == a['length'] and digest(p) == a['sha256'], 'Prepared asset changed')
    verify_artifact(work / 'first/pack.json', work / 'first/pack.descriptor.json', c['recipe'], version)
    provenance = read(work / 'first/provenance.json')
    descriptor = read(work / 'first/pack.descriptor.json')
    expected_url = f'https://github.com/{REPOSITORY}/releases/download/{tag}/pack.json'
    check(descriptor['artifactUrl'] == expected_url, 'Unexpected artifact URL')
    check(provenance['builderCommit'] == c['builderCommit'] and provenance['recipe'] == c['recipe'], 'Provenance pin mismatch')
    fingerprint = input_fingerprint(c, provenance['source']['sha256'])
    check(fingerprint == plan['inputFingerprint'] == plan['nextState']['inputFingerprint'] and tag == f'fungi-genus-v{version}-{fingerprint[:16]}', 'Input fingerprint mismatch')
    check(plan['nextState']['source'] == provenance['source'] and plan['nextState']['releaseTag'] == tag, 'State/provenance mismatch')
    expected_catalog = {'schema': 1, 'packs': [{**{k: descriptor[k] for k in ['id', 'version', 'schemaVersion', 'taxonomySnapshot', 'coverage']},
        'sourceSha256': provenance['source']['sha256'], 'descriptorUrl': expected_url.replace('pack.json', 'pack.descriptor.json'), 'publishedAt': provenance['createdAt']}]}
    check(plan['catalog'] == expected_catalog, 'Catalog differs from validated descriptor')
    head, state = backend.current()
    check(sha(state) == plan['expectedStateSha256'], 'Stale publication state')
    check(version == json.loads(state)['packVersion'] + 1, 'Non-monotonic pack version')
    release = backend.find(tag)
    if release is None: release = backend.create_draft(tag, head)
    existing = {a['name']: a for a in release['assets']}
    check(set(existing) <= {a['name'] for a in plan['assets']}, 'Unexpected existing release assets')
    for a in plan['assets']:
        if a['name'] in existing:
            check(sha(backend.download(existing[a['name']])) == a['sha256'], 'Existing immutable asset differs')
        else:
            check(release['draft'], 'Published release incomplete; never modify it')
            backend.upload(release, a['name'], (work / 'first' / a['name']).read_bytes())
    # Independent readback before exposing release or advancing either pointer.
    checked = backend.find(tag)
    check(len(checked['assets']) == 3, 'Incomplete release upload')
    for a in checked['assets']:
        expected = next((x for x in plan['assets'] if x['name'] == a['name']), None)
        check(expected and sha(backend.download(a)) == expected['sha256'], 'Remote asset readback failed')
    check(backend.current()[0] == head, 'Concurrent publication detected')
    if checked['draft']: backend.make_public(checked)
    visible = backend.find(tag)
    check(visible and not visible['draft'], 'Release publication not confirmed')
    # One CAS commit updates state+catalog together; a failed CAS leaves an orphan valid release, never a bad pointer.
    backend.advance(head, canonical(plan['nextState']), canonical(plan['catalog']))
    return 'published'

def main():
    p = argparse.ArgumentParser(); p.add_argument('command', choices=['prepare', 'publish']); p.add_argument('--builder'); p.add_argument('--work', required=True)
    p.add_argument('--state', default=str(ROOT / 'state/current.json')); p.add_argument('--cache', default=str(ROOT / '.cache/source.zip'))
    p.add_argument('--force', action='store_true'); p.add_argument('--snapshot'); p.add_argument('--sha256'); p.add_argument('--created-at')
    args = p.parse_args()
    if args.command == 'prepare':
        result = prepare(args.builder, args.work, args.state, args.cache, force=args.force, snapshot_file=args.snapshot, expected_sha=args.sha256, created=args.created_at)
        print(json.dumps({'changed': result['changed']}))
        if os.environ.get('GITHUB_OUTPUT'):
            with open(os.environ['GITHUB_OUTPUT'], 'a') as f: f.write('changed=' + str(result['changed']).lower() + '\n')
    else:
        check(os.environ.get('TAXONOMY_PUBLISH_ENABLED') == 'true' and os.environ.get('GITHUB_EVENT_NAME') in {'workflow_dispatch', 'schedule'}, 'Live publication disabled')
        from github_backend import GitHubBackend
        print(publish(args.work, GitHubBackend(REPOSITORY, os.environ['GITHUB_TOKEN'])))
if __name__ == '__main__': main()
