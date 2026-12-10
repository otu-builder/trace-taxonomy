import io, json, os, sys, tempfile, unittest, urllib.error, zipfile
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import pipeline as p

BUILDER = Path(os.environ.get('TRACE_BUILDER_PATH', r'C:\Users\Graham\AppData\Local\Temp\trace-taxonomy-builder-pinned'))

def archive(path, name='Fixturegenus'):
    csv = ('id,scientificName,parentNameUsageID,taxonRank\n1,Life,,stateofmatter\n'
           '47170,Fungi,1,kingdom\n100,' + name + ',47170,genus\n101,Fixturegenus species,100,species\n')
    with zipfile.ZipFile(path, 'w') as z: z.writestr('taxa.csv', csv)

class FakeBackend:
    def __init__(self, state):
        self.state = state; self.head = 'initial'; self.events = []; self.releases = {}; self.fail_upload = False; self.fail_readback = False; self.race = False; self.fail_advance = False
    def current(self): return self.head, self.state
    def find(self, tag): return self.releases.get(tag)
    def create_draft(self, tag, head):
        self.events.append('draft'); r = {'tag': tag, 'draft': True, 'assets': []}; self.releases[tag] = r; return r
    def upload(self, r, name, data):
        self.events.append('upload')
        if self.fail_upload: raise OSError('Injected upload failure')
        r['assets'].append({'name': name, 'data': data})
    def download(self, a):
        if self.race: self.head = 'concurrent'
        return b'corrupt' if self.fail_readback else a['data']
    def make_public(self, r): self.events.append('public'); r['draft'] = False
    def advance(self, head, state, catalog):
        self.events.append('advance')
        if self.fail_advance or head != self.head: raise ValueError('CAS failed')
        self.state = state; self.catalog = catalog; self.head = 'updated'

class Response:
    status = 200
    def __init__(self, data, fail=False): self.data=io.BytesIO(data);self.headers={'ETag':'fixture-etag','Content-Length':str(len(data))};self.fail=fail
    def geturl(self): return p.config()['sourceUrl']
    def read(self, n):
        if self.fail: raise OSError('Injected transfer interruption')
        return self.data.read(n)
    def __enter__(self): return self
    def __exit__(self, *args): pass

class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.root = Path(self.temp.name)
        self.snapshot = self.root/'source.zip';archive(self.snapshot)
        self.state = self.root/'state.json'; self.state.write_bytes(p.canonical({'schema':1,'packVersion':1,'releaseTag':'taxonomy-2026-09-01','source':None}))
        self.old = self.state.read_bytes(); self.work = self.root/'work'
    def tearDown(self): self.temp.cleanup()
    def prepare(self, **kw):
        defaults = dict(snapshot_file=self.snapshot, expected_sha=p.digest(self.snapshot), created='2026-12-09T00:00:00Z',consumer=lambda *args: None)
        defaults.update(kw)
        return p.prepare(BUILDER,self.work,self.state,self.root/'cache.zip',**defaults)
    def test_pinned_roundtrip_and_real_trace_consumer(self):
        plan = self.prepare(consumer=None)
        self.assertTrue(plan['changed']); a=p.read(self.work/'first/pack.json')
        self.assertEqual(a['version'],2);self.assertEqual(len(a['taxa']),3)
        self.assertEqual({t['taxonId'] for t in a['taxa']},{1,47170,100})
        self.assertEqual((self.work/'first/pack.json').read_bytes(),(self.work/'second/pack.json').read_bytes())
        self.assertEqual(self.state.read_bytes(),self.old)
    def test_unchanged_source_does_not_build(self):
        c=p.config();fingerprint=p.input_fingerprint(c,p.digest(self.snapshot))
        value=json.loads(self.old);value['inputFingerprint']=fingerprint;self.state.write_bytes(p.canonical(value))
        result=self.prepare(builder_fn=lambda *a: self.fail('Builder should not run'))
        self.assertFalse(result['changed'])
    def test_changed_source_builds_new_version(self):
        value=json.loads(self.old);value['inputFingerprint']='0'*64;self.state.write_bytes(p.canonical(value))
        self.assertTrue(self.prepare()['changed'])
    def test_manual_force_uses_pinned_inputs_and_new_version(self):
        first=self.prepare(); self.state.write_bytes(p.canonical(first['nextState']));self.work=self.root/'manual'
        second=self.prepare(force=True)
        self.assertEqual(second['nextState']['packVersion'],3)
        self.assertEqual(first['inputFingerprint'],second['inputFingerprint'])
    def test_wrong_snapshot_pin_rejected(self):
        with self.assertRaises(p.PipelineError): self.prepare(expected_sha='0'*64)
        self.assertFalse((self.work/'result.json').exists())
    def test_invalid_archive_rejected(self):
        self.snapshot.write_bytes(b'invalid')
        with self.assertRaises(zipfile.BadZipFile): self.prepare()
    def test_missing_required_root_prevents_publication(self):
        with zipfile.ZipFile(self.snapshot,'w') as z:z.writestr('taxa.csv','id,scientificName,parentNameUsageID,taxonRank\n1,Life,,stateofmatter\n')
        with self.assertRaises(Exception): self.prepare()
        self.assertFalse((self.work/'result.json').exists());self.assertEqual(self.state.read_bytes(),self.old)
    def test_builder_failure_has_no_publishable_plan(self):
        def fail(*a): raise RuntimeError('builder failed')
        with self.assertRaises(RuntimeError):self.prepare(builder_fn=fail)
        self.assertFalse((self.work/'result.json').exists())
    def test_consumer_validation_failure_has_no_plan(self):
        def fail(*a):raise ValueError('consumer rejected')
        with self.assertRaises(ValueError):self.prepare(consumer=fail)
        self.assertFalse((self.work/'result.json').exists())
    def test_non_reproducible_output_rejected(self):
        calls=0
        def altered(*args):
            nonlocal calls
            a,d=p.build(*args);calls+=1
            if calls==2:a.write_bytes(a.read_bytes()+b' ')
            return a,d
        with self.assertRaises(p.PipelineError):self.prepare(builder_fn=altered)
    def test_publication_order_and_existing_release_preserved(self):
        self.prepare(); b=FakeBackend(self.old);b.releases['taxonomy-2026-09-01']={'draft':False,'assets':[{'name':'old','data':b'untouched'}]}
        self.assertEqual(p.publish(self.work,b),'published')
        self.assertEqual(b.events[-2:],['public','advance']);self.assertEqual(b.events.count('upload'),3)
        self.assertEqual(b.releases['taxonomy-2026-09-01']['assets'][0]['data'],b'untouched')
    def test_failed_upload_and_readback_keep_catalog(self):
        self.prepare()
        for failure in ['fail_upload','fail_readback']:
            b=FakeBackend(self.old);setattr(b,failure,True)
            with self.assertRaises(Exception):p.publish(self.work,b)
            self.assertEqual(b.state,self.old);self.assertNotIn('public',b.events);self.assertNotIn('advance',b.events)
    def test_concurrent_stale_publisher_cannot_advance(self):
        self.prepare();b=FakeBackend(self.old);b.race=True
        with self.assertRaises(p.PipelineError):p.publish(self.work,b)
        self.assertEqual(b.state,self.old);self.assertNotIn('advance',b.events)
    def test_unconfirmed_publication_never_advances_catalog(self):
        self.prepare();b=FakeBackend(self.old)
        b.make_public=lambda release: b.events.append('unconfirmed-publication')
        with self.assertRaises(p.PipelineError):p.publish(self.work,b)
        self.assertNotIn('advance',b.events);self.assertEqual(b.state,self.old)
    def test_cas_failure_after_publication_preserves_old_pointers(self):
        self.prepare();b=FakeBackend(self.old);b.fail_advance=True
        with self.assertRaises(ValueError):p.publish(self.work,b)
        self.assertEqual(b.state,self.old)
        b.fail_advance=False;self.assertEqual(p.publish(self.work,b),'published')
        self.assertEqual(b.events.count('upload'),3)
    def test_published_asset_conflict_never_overwritten(self):
        plan=self.prepare();b=FakeBackend(self.old);b.releases[plan['tag']]={'draft':False,'assets':[{'name':'pack.json','data':b'other'}]}
        with self.assertRaises(p.PipelineError):p.publish(self.work,b)
        self.assertNotIn('upload',b.events);self.assertEqual(b.state,self.old)
    def test_mutated_plan_and_assets_rejected(self):
        self.prepare(); b=FakeBackend(self.old)
        plan=p.read(self.work/'result.json');plan['catalog']['packs'][0]['descriptorUrl']='https://invalid.example/other'
        (self.work/'result.json').write_bytes(p.canonical(plan))
        with self.assertRaises(p.PipelineError):p.publish(self.work,b)
        self.assertEqual(b.events,[])
    def test_http_cache_conditional_and_304_rehash(self):
        cache=self.root/'cache.zip';seen=[]
        def get(req,**kw):seen.append(req);return Response(self.snapshot.read_bytes())
        first=p.retrieve(p.config()['sourceUrl'],cache,None,get)
        def unchanged(req,**kw):
            self.assertEqual(req.get_header('If-none-match'),'fixture-etag')
            raise urllib.error.HTTPError(req.full_url,304,'unchanged',{},None)
        self.assertEqual(p.retrieve(p.config()['sourceUrl'],cache,first,unchanged)['sha256'],p.digest(self.snapshot))
        cache.write_bytes(b'corrupted-cache')
        def replaced(req,**kw):
            self.assertIsNone(req.get_header('If-none-match'));return Response(self.snapshot.read_bytes())
        self.assertEqual(p.retrieve(p.config()['sourceUrl'],cache,first,replaced)['httpStatus'],200)
    def test_disk_preflight_prevents_partial_download(self):
        cache=self.root/'cache.zip'
        def get(*a,**kw):return Response(self.snapshot.read_bytes())
        class Space:free=0
        with patch.object(p.shutil,'disk_usage',return_value=Space()):
            with self.assertRaises(p.PipelineError):p.retrieve(p.config()['sourceUrl'],cache,None,get)
        self.assertFalse(cache.exists());self.assertFalse(cache.with_suffix('.part').exists())
    def test_unavailable_truncated_and_interrupted_http(self):
        cache=self.root/'cache.zip'
        def unavailable(*a,**kw):raise urllib.error.URLError('offline')
        with self.assertRaises(urllib.error.URLError):p.retrieve(p.config()['sourceUrl'],cache,None,unavailable)
        def interrupted(*a,**kw):return Response(self.snapshot.read_bytes(),True)
        with self.assertRaises(OSError):p.retrieve(p.config()['sourceUrl'],cache,None,interrupted)
        self.assertFalse(cache.with_suffix('.part').exists())
        def short(*a,**kw):
            r=Response(self.snapshot.read_bytes());r.headers['Content-Length']='100000';return r
        with self.assertRaises(p.PipelineError):p.retrieve(p.config()['sourceUrl'],cache,None,short)
    def test_actual_source_entry_count_fits_bounded_limit(self):
        with zipfile.ZipFile(self.snapshot,'w') as z:
            z.writestr('taxa.csv','fixture')
            for i in range(1219):z.writestr('names/'+str(i)+'.csv','fixture')
        p.validate_zip(self.snapshot)
        with patch.object(p,'MAX_ENTRIES',1219):
            with self.assertRaises(p.PipelineError):p.validate_zip(self.snapshot)
    def test_final_update_acknowledgment_lost_never_overwrites(self):
        self.prepare();b=FakeBackend(self.old);advance=b.advance
        def lost(*args):advance(*args);raise TimeoutError('Final acknowledgment lost')
        b.advance=lost
        with self.assertRaises(TimeoutError):p.publish(self.work,b)
        committed=b.state;events=list(b.events)
        with self.assertRaises(p.PipelineError):p.publish(self.work,b)
        self.assertEqual(b.state,committed);self.assertEqual(b.events,events)
    def test_zip_traversal_and_duplicate_entries(self):
        with zipfile.ZipFile(self.snapshot,'w') as z:z.writestr('../taxa.csv','x')
        with self.assertRaises(p.PipelineError):p.validate_zip(self.snapshot)
        with zipfile.ZipFile(self.snapshot,'w') as z:z.writestr('taxa.csv','x');z.writestr('taxa.csv','x')
        with self.assertRaises(p.PipelineError):p.validate_zip(self.snapshot)
    def test_workflow_schedule_and_publish_are_inactive(self):
        text=(p.ROOT/'.github/workflows/taxonomy.yml').read_text()
        self.assertNotIn('\n  schedule:',text);self.assertIn("#   - cron: '0 2 * * *'",text)
        self.assertIn('TAXONOMY_PUBLISH_ENABLED',text);self.assertIn('cancel-in-progress: false',text)
        self.assertEqual(text.count('contents: write'),1)
        self.assertIn('persist-credentials: false',text)
        self.assertIn('if: ${{ false }}',text)
        self.assertNotIn('TRACE_BUILDER_READ_TOKEN || github.token',text)
        self.assertNotIn('releases/assets',text)
    def test_live_adapter_is_gated(self):
        with patch.object(p.os,'environ',{'TAXONOMY_PUBLISH_ENABLED':'false'}),patch.object(sys,'argv',['pipeline','publish','--work',str(self.work)]):
            with self.assertRaises(p.PipelineError):p.main()
if __name__=='__main__':unittest.main()
