import copy, io, json, os, sys, tempfile, unittest, zipfile
from pathlib import Path
from unittest.mock import patch, Mock
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import publication_only as q

class PublicationOnlyTests(unittest.TestCase):
    def setUp(self):
        self.a = q.p.read(q.APPROVAL)
        self.run = {'id':self.a['runId'], 'run_attempt':1, 'repository':{'full_name':self.a['repository']},
            'head_repository':{'full_name':self.a['repository']}, 'status':'completed', 'conclusion':'success',
            'head_branch':'main', 'head_sha':self.a['headSha'], 'workflow_id':self.a['workflowId'],
            'path':'.github/workflows/taxonomy.yml', 'event':'workflow_dispatch'}
        self.temp = tempfile.TemporaryDirectory(); self.root = Path(self.temp.name)
    def tearDown(self): self.temp.cleanup()
    def test_exact_run(self): q.verify_run(self.run, self.a)
    def test_unapproved_runs(self):
        for key, value in [('id',1),('run_attempt',2),('status','in_progress'),('conclusion','failure'),
            ('head_branch','other'),('head_sha','0'*40),('workflow_id',0),('event','pull_request'),('path','other.yml')]:
            with self.subTest(key=key):
                run = {**self.run,key:value}
                with self.assertRaises(q.p.PipelineError): q.verify_run(run,self.a)
        for key in ['repository','head_repository']:
            with self.subTest(key=key), self.assertRaises(q.p.PipelineError):
                q.verify_run({**self.run,key:{'full_name':'untrusted/repo'}},self.a)
    def metadata(self):
        e=self.a['artifacts']['validated-taxonomy']
        return {'id':e['id'],'name':'validated-taxonomy','expired':False,'size_in_bytes':e['bytes'],
            'digest':'sha256:'+e['sha256'],'workflow_run':{'id':self.a['runId'],'head_sha':self.a['headSha'],'head_branch':'main'}}
    def test_artifact_identity(self):
        q.verify_artifact(self.metadata(),'validated-taxonomy',self.a['artifacts']['validated-taxonomy'],self.a)
    def test_wrong_expired_or_changed_artifact(self):
        for key,v in [('id',1),('name','other'),('expired',True),('size_in_bytes',1),('digest','sha256:'+'0'*64)]:
            with self.subTest(key=key), self.assertRaises(q.p.PipelineError):
                q.verify_artifact({**self.metadata(),key:v},'validated-taxonomy',self.a['artifacts']['validated-taxonomy'],self.a)
    def archive(self, names):
        path=self.root/'input.zip'
        with zipfile.ZipFile(path,'w') as z:
            for n in names: z.writestr(n,b'synthetic')
        return path
    def test_strict_extraction(self):
        q.unpack(self.archive(['first/a']),self.root/'out',{'first/a'})
        self.assertEqual((self.root/'out/first/a').read_bytes(),b'synthetic')
    def test_duplicate_undeclared_and_unsafe_members(self):
        for names, expected in [(['a','a'],{'a'}),(['a','b'],{'a'}),(['../a'],{'../a'}),(['/a'],{'/a'})]:
            with self.subTest(names=names), self.assertRaises(q.p.PipelineError):
                q.unpack(self.archive(names),self.root/'out',expected)
    def test_symlink_rejected(self):
        path=self.root/'sym.zip'
        with zipfile.ZipFile(path,'w') as z:
            e=zipfile.ZipInfo('a');e.external_attr=0o120777<<16;z.writestr(e,'target')
        with self.assertRaises(q.p.PipelineError):q.unpack(path,self.root/'out',{'a'})
    def settings(self):
        return {'/immutable-releases':{'enabled':True}, '/environments/taxonomy-publication':{
            'protection_rules':[{'type':'required_reviewers','reviewers':[{'id':1}],'prevent_self_review':True}],
            'deployment_branch_policy':{'custom_branch_policies':True}},
            '/environments/taxonomy-publication/deployment-branch-policies':{'branch_policies':[{'name':'main','type':'branch'}]}}
    def test_approved_settings(self):
        b=Mock();b.request.side_effect=self.settings().__getitem__;q.verify_settings(b)
    def test_missing_settings_fail_closed(self):
        for key, replacement in [('/immutable-releases',{'enabled':False}),
            ('/environments/taxonomy-publication',{'protection_rules':[]}),
            ('/environments/taxonomy-publication/deployment-branch-policies',{'branch_policies':[{'name':'*','type':'branch'}]})]:
            with self.subTest(key=key),self.assertRaises(q.p.PipelineError):
                values=self.settings();values[key]=replacement;b=Mock();b.request.side_effect=values.__getitem__;q.verify_settings(b)
    def test_policy_reader_requires_separate_read_only_credential(self):
        with self.assertRaises(q.p.PipelineError):q.policy_reader({'GITHUB_TOKEN':'synthetic-write-token'})
        self.assertEqual(q.policy_reader({'TAXONOMY_POLICY_READ_TOKEN':'synthetic-policy-only'}).token,'synthetic-policy-only')
    def test_policy_credential_is_not_used_for_release_access(self):
        backend=Mock();policy=Mock();values=self.settings()
        backend.request.side_effect=values.__getitem__;policy.request.return_value={'enabled':True}
        q.verify_settings(backend,policy)
        policy.request.assert_called_once_with('/immutable-releases')
        self.assertFalse(any(c.args[0]=='/immutable-releases' for c in backend.request.call_args_list))
    def test_dispatch_main_and_exact_run_only(self):
        env={'GITHUB_REPOSITORY':self.a['repository'],'GITHUB_REF':'refs/heads/main','GITHUB_EVENT_NAME':'workflow_dispatch'}
        q.require_dispatch(env,self.a['runId'],self.a)
        for key,v in [('GITHUB_REPOSITORY','other/repo'),('GITHUB_REF','refs/heads/other'),('GITHUB_EVENT_NAME','schedule')]:
            with self.subTest(key=key),self.assertRaises(q.p.PipelineError):q.require_dispatch({**env,key:v},self.a['runId'],self.a)
        with self.assertRaises(q.p.PipelineError):q.require_dispatch(env,1,self.a)
    def test_public_readback_before_atomic_advance(self):
        b=q.PublicationBackend('synthetic-only',{'tag':'synthetic'})
        events=[]
        with patch.object(q,'verify_public_release',side_effect=lambda *a:events.append('public')), patch.object(q.GitHubBackend,'advance',side_effect=lambda *a:events.append('advance')):
            b.advance('head',b'{}',b'{}')
        self.assertEqual(events,['public','advance'])
    def test_public_readback_failure_never_advances(self):
        b=q.PublicationBackend('synthetic-only',{'tag':'synthetic'})
        with patch.object(q,'verify_public_release',side_effect=q.p.PipelineError('unavailable')), patch.object(q.GitHubBackend,'advance') as advance:
            with self.assertRaises(q.p.PipelineError):b.advance('head',b'{}',b'{}')
            advance.assert_not_called()
    def test_public_readback_is_unauthenticated_and_exact(self):
        data=b'synthetic';plan={'tag':'synthetic','assets':[{'name':'pack.json','length':len(data),'sha256':q.p.sha(data)}]}
        b=Mock();b.find.return_value={'draft':False,'immutable':True,'assets':[{'name':'pack.json'}]}
        response=Mock();response.__enter__=Mock(return_value=io.BytesIO(data));response.__exit__=Mock(return_value=False)
        opener=Mock();opener.open.return_value=response
        with patch.object(q.urllib.request,'build_opener',return_value=opener):q.verify_public_release(b,plan)
        self.assertIsInstance(opener.open.call_args.args[0],str)
    def test_mutable_or_missing_public_release_blocks(self):
        for release in [None,{'draft':True},{'draft':False,'immutable':False}]:
            b=Mock();b.find.return_value=release
            with self.subTest(release=release),self.assertRaises(q.p.PipelineError):q.verify_public_release(b,{'tag':'synthetic'})
    def test_public_wrong_bytes_block(self):
        plan={'tag':'synthetic','assets':[{'name':'pack.json','length':1,'sha256':q.p.sha(b'a')}]}
        b=Mock();b.find.return_value={'draft':False,'immutable':True,'assets':[{'name':'pack.json'}]}
        response=Mock();response.__enter__=Mock(return_value=io.BytesIO(b'b'));response.__exit__=Mock(return_value=False)
        opener=Mock();opener.open.return_value=response
        with patch.object(q.urllib.request,'build_opener',return_value=opener),self.assertRaises(q.p.PipelineError):q.verify_public_release(b,plan)
    def test_no_builder_or_dependency_installation_in_workflow(self):
        text=(q.p.ROOT/'.github/workflows/publish-approved.yml').read_text()
        self.assertIn('workflow_dispatch:',text);self.assertNotIn('schedule:',text)
        self.assertNotIn('npm ',text);self.assertNotIn('pipeline.py prepare',text);self.assertNotIn('TRACE_BUILDER_READ_TOKEN',text)
        self.assertIn('environment: taxonomy-publication',text);self.assertIn('contents: write',text)
        self.assertIn('actions: read',text);self.assertIn('retention-days: 90',text)
        self.assertEqual(text.count("github.ref == 'refs/heads/main'"),2)
        self.assertIn('group: trace-taxonomy-publication',text)
    def test_acquire_failure_never_publishes(self):
        b=Mock();b.request.return_value={**self.run,'conclusion':'failure'}
        with patch.object(q.p,'publish') as publish,self.assertRaises(q.p.PipelineError):q.acquire(b,self.root/'out',self.a)
        publish.assert_not_called();self.assertFalse((self.root/'out').exists())
    def test_retained_corruption_rejected(self):
        retained=self.root/'retained';retained.mkdir();(retained/'validated-taxonomy.zip').write_bytes(b'bad')
        b=Mock();b.request.return_value=self.run
        with self.assertRaises(q.p.PipelineError):q.acquire(b,self.root/'out',self.a,retained=retained)
    def test_interrupted_download_cannot_publish(self):
        b=Mock();b.request.side_effect=[self.run,self.metadata()]
        with self.assertRaises(OSError):q.acquire(b,self.root/'out',self.a,downloader=Mock(side_effect=OSError('interrupted')))
        self.assertFalse((self.root/'out/work').exists())

    def fixture(self):
        c=q.p.config();a=copy.deepcopy(self.a)
        source_buffer=io.BytesIO()
        with zipfile.ZipFile(source_buffer,'w') as z:z.writestr('taxa.csv','id,scientificName\n47170,Fungi\n')
        source=source_buffer.getvalue();a['sourceSha256']=q.p.sha(source);a['taxonCount']=2
        coverage=[{'rootTaxonId':47170,'rootTaxonName':'Fungi','detailLevel':'genus'}]
        pack={'id':c['recipe']['id'],'version':2,'schemaVersion':1,'coverage':coverage,'taxonomySnapshot':'synthetic',
            'taxa':[{'taxonId':47170,'parentTaxonId':None,'rank':'kingdom'}, {'taxonId':100,'parentTaxonId':47170,'rank':'genus'}]}
        pack_bytes=q.p.canonical(pack)
        descriptor={**{k:pack[k] for k in ['id','version','schemaVersion','coverage','taxonomySnapshot']},
            'manifestVersion':1,'taxonCount':2,'artifactSha256':q.p.sha(pack_bytes),'artifactBytes':len(pack_bytes)}
        provenance={'builderRepository':c['builderRepository'],'builderCommit':c['builderCommit'],'recipe':c['recipe'],
            'python':c['python'],'node':c['node'],'source':{'sha256':a['sourceSha256']},'taxonCount':2,'traceConsumerValidation':'passed'}
        files={'first/pack.json':pack_bytes,'first/pack.descriptor.json':q.p.canonical(descriptor),'first/provenance.json':q.p.canonical(provenance)}
        a['assets']={name:{'length':len(files['first/'+name]),'sha256':q.p.sha(files['first/'+name])} for name in a['assets']}
        plan={'schema':1,'changed':True,'tag':a['tag'],'nextState':{'packVersion':2,'releaseTag':a['tag'],'source':provenance['source']},
            'assets':[{'name':name,**value} for name,value in a['assets'].items()]}
        files['result.json']=q.p.canonical(plan)
        for name in ['pack.json','pack.descriptor.json']:files['second/'+name]=files['first/'+name]
        raw={}
        for name,entries in [('validated-taxonomy',files),('pinned-upstream-source',{'source.zip':source})]:
            buf=io.BytesIO()
            with zipfile.ZipFile(buf,'w') as z:
                for path,data in entries.items():z.writestr(path,data)
            raw[a['artifacts'][name]['id']]=buf.getvalue()
            a['artifacts'][name].update(bytes=len(buf.getvalue()),sha256=q.p.sha(buf.getvalue()))
        return a,raw
    def backend_fixture(self,a):
        b=Mock()
        def request(path):
            if path.startswith('/actions/runs/'):return self.run
            for name,e in a['artifacts'].items():
                if path=='/actions/artifacts/'+str(e['id']):return {'id':e['id'],'name':name,'expired':False,'size_in_bytes':e['bytes'],
                    'digest':'sha256:'+e['sha256'],'workflow_run':{'id':a['runId'],'head_sha':a['headSha'],'head_branch':'main'}}
            self.fail('Unexpected API operation: '+path)
        b.request.side_effect=request;return b
    def test_complete_synthetic_acquisition_without_builder(self):
        a,raw=self.fixture();b=self.backend_fixture(a)
        with patch.object(q.p,'build',side_effect=AssertionError('Builder forbidden')),patch.object(q.p,'prepare',side_effect=AssertionError('Preparation forbidden')):
            work=q.acquire(b,self.root/'full',a,downloader=lambda backend,id,target,e:target.write_bytes(raw[id]))
        self.assertEqual(q.verify_prepared(work,a)['tag'],a['tag'])
        self.assertEqual((work/'first/pack.json').read_bytes(),(work/'second/pack.json').read_bytes())
    def test_retained_originals_work_without_artifact_api(self):
        a,raw=self.fixture();retained=self.root/'retained';retained.mkdir()
        for name,e in a['artifacts'].items():(retained/(name+'.zip')).write_bytes(raw[e['id']])
        b=Mock();b.request.return_value=self.run
        work=q.acquire(b,self.root/'recovered',a,retained=retained)
        self.assertEqual(q.verify_prepared(work,a)['tag'],a['tag'])
        b.request.assert_not_called()
    def test_approved_assets_and_candidate_cannot_change(self):
        a,raw=self.fixture();work=q.acquire(self.backend_fixture(a),self.root/'full',a,downloader=lambda backend,id,target,e:target.write_bytes(raw[id]))
        plan=q.p.read(work/'result.json')
        for mutate in [lambda v:v.update(tag='other'),lambda v:v['nextState'].update(packVersion=3),
            lambda v:v['nextState']['source'].update(sha256='0'*64),lambda v:v['assets'][0].update(sha256='0'*64),
            lambda v:v['assets'].append(v['assets'][0])]:
            bad=copy.deepcopy(plan);mutate(bad);(work/'result.json').write_bytes(q.p.canonical(bad))
            with self.assertRaises(q.p.PipelineError):q.verify_prepared(work,a)
        (work/'result.json').write_bytes(q.p.canonical(plan));(work/'first/pack.json').write_bytes(b'changed')
        with self.assertRaises(q.p.PipelineError):q.verify_prepared(work,a)

    def test_preserved_run_identity_hash(self):
        q.verify_saved_run(self.a)
        bad={**self.a,'runEvidenceSha256':'0'*64}
        with self.assertRaises(q.p.PipelineError):q.verify_saved_run(bad)
    def test_remote_retained_when_original_run_and_artifacts_are_unavailable(self):
        a,raw=self.fixture();b=Mock();b.request.side_effect=AssertionError('Original metadata unavailable')
        def transfer(backend,commit,name,target,e):
            self.assertEqual(commit,'a'*40);target.write_bytes(raw[a['artifacts'][name]['id']])
        with patch.object(q.p,'build',side_effect=AssertionError('No regeneration')),patch.object(q.p,'prepare',side_effect=AssertionError('No preparation')):
            work=q.acquire(b,self.root/'remote',a,retained_commit='a'*40,retained_approved=True,retained_downloader=transfer)
        self.assertEqual(q.verify_prepared(work,a)['tag'],a['tag']);b.request.assert_not_called()
    def test_retained_commit_requires_separate_explicit_consent(self):
        for commit,consent in [('a'*40,False),('main',True),('../other',True),('A'*40,True)]:
            with self.subTest(commit=commit,consent=consent),self.assertRaises(q.p.PipelineError):
                q.acquire(Mock(),self.root/'rejected',self.a,retained_commit=commit,retained_approved=consent)
        self.assertFalse((self.root/'rejected').exists())
    def test_remote_retained_tampering_rejected(self):
        a,raw=self.fixture()
        with self.assertRaises(q.p.PipelineError):q.acquire(Mock(),self.root/'bad',a,retained_commit='a'*40,retained_approved=True,
            retained_downloader=lambda b,c,n,t,e:t.write_bytes(b'wrong'))
    def test_original_artifact_expiration_does_not_silently_fallback(self):
        b=Mock();m=self.metadata();m['expired']=True;b.request.side_effect=[self.run,m]
        with self.assertRaises(q.p.PipelineError):q.acquire(b,self.root/'expired',self.a)
    def test_original_missing_metadata_remains_closed(self):
        b=Mock();b.request.side_effect=OSError('unavailable')
        with self.assertRaises(OSError):q.acquire(b,self.root/'missing',self.a)
        self.assertFalse((self.root/'missing').exists())
    def test_remote_retained_transport_is_fixed_and_bounded(self):
        data=b'original-zip';response=Mock();response.__enter__=Mock(return_value=io.BytesIO(data));response.__exit__=Mock(return_value=False)
        opener=Mock();opener.open.return_value=response
        b=Mock();b.base='https://api.github.com/repos/otu-builder/trace-taxonomy';b.token='synthetic-only'
        with patch.object(q.urllib.request,'build_opener',return_value=opener):
            q.download_retained(b,'a'*40,'validated-taxonomy',self.root/'download.zip',{'bytes':len(data),'sha256':q.p.sha(data)})
        req=opener.open.call_args.args[0]
        self.assertEqual(req.full_url,b.base+'/contents/retained-evidence/validated-taxonomy.zip?ref='+'a'*40)
        self.assertEqual((self.root/'download.zip').read_bytes(),data)
    def test_both_workflow_jobs_receive_retained_scope(self):
        text=(q.p.ROOT/'.github/workflows/publish-approved.yml').read_text()
        self.assertEqual(text.count('RETAINED_EVIDENCE_COMMIT: ${{ inputs.retained_evidence_commit }}'),2)
        self.assertEqual(text.count('APPROVE_RETAINED_EVIDENCE: ${{ inputs.approve_retained_evidence }}'),2)

    def test_local_retained_candidate_only_without_raw_source(self):
        a,raw=self.fixture();retained=self.root/'candidate-only';retained.mkdir()
        (retained/'validated-taxonomy.zip').write_bytes(raw[a['artifacts']['validated-taxonomy']['id']])
        b=Mock();b.request.side_effect=AssertionError('Original source and metadata unavailable')
        with patch.object(q.p,'validate_zip',side_effect=AssertionError('No upstream processing')):
            work=q.acquire(b,self.root/'result',a,retained=retained)
        self.assertEqual(q.verify_prepared(work,a)['tag'],a['tag'])
        self.assertFalse((work.parent/'source').exists())
        self.assertFalse((work.parent/'pinned-upstream-source.zip').exists())
        result=q.p.read(work.parent/'verification.json')
        self.assertEqual(result['sourceBytes'],'not_reverified_during_publication')
        self.assertEqual(result['candidateIntegrity'],'verified_against_approved_hashes')
        self.assertEqual(result['recordedSourceSha256'],a['sourceSha256'])
    def test_remote_retained_never_requests_full_source(self):
        a,raw=self.fixture();b=Mock();b.request.side_effect=AssertionError('No live metadata')
        calls=[]
        def transfer(backend,commit,name,target,e):
            self.assertEqual(name,'validated-taxonomy');calls.append(name)
            target.write_bytes(raw[e['id']])
        q.acquire(b,self.root/'remote',a,retained_commit='a'*40,retained_approved=True,retained_downloader=transfer)
        self.assertEqual(calls,['validated-taxonomy'])
    def test_original_mode_never_requests_full_source(self):
        a,raw=self.fixture();b=self.backend_fixture(a);calls=[]
        def transfer(backend,id,target,e):
            self.assertEqual(id,a['artifacts']['validated-taxonomy']['id']);calls.append(id);target.write_bytes(raw[id])
        work=q.acquire(b,self.root/'original',a,downloader=transfer)
        self.assertEqual(len(calls),1)
        self.assertEqual(q.p.read(work.parent/'verification.json')['preparationIdentity'],'live_github_run')
        self.assertFalse(any('16350914917' in c.args[0] for c in b.request.call_args_list))

if __name__=='__main__':unittest.main()
