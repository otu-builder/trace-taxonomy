import base64, sys, unittest, urllib.request
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from github_backend import GitHubBackend, SafeRedirect

class BackendTests(unittest.TestCase):
    def test_asset_redirect_does_not_leak_authorization(self):
        request=urllib.request.Request('https://api.github.com/asset', headers={'Authorization':'Bearer synthetic-only'})
        redirected=SafeRedirect().redirect_request(request,None,302,'redirect',{},'https://release-assets.githubusercontent.com/fixture')
        self.assertIsNone(redirected.get_header('Authorization'))
        with self.assertRaises(ValueError):SafeRedirect().redirect_request(request,None,302,'redirect',{},'http://invalid.example/file')
    def test_rejects_other_repository(self):
        with self.assertRaises(ValueError):GitHubBackend('other/repo','synthetic-only')
    def test_state_is_read_at_exact_head_and_atomic_commit_is_not_forced(self):
        b=GitHubBackend('otu-builder/trace-taxonomy','synthetic-only');calls=[]
        def request(path, method='GET', value=None, **kw):
            calls.append((path,method,value))
            if path=='/git/ref/heads/main':return {'object':{'sha':'head'}}
            if path=='/contents/state/current.json?ref=head':return {'content':base64.b64encode(b'{}').decode()}
            if path=='/git/commits/head':return {'tree':{'sha':'tree'}}
            if path=='/git/trees':return {'sha':'new-tree'}
            if path=='/git/commits':return {'sha':'new-commit'}
            if path=='/git/refs/heads/main':return {}
            self.fail('Unexpected request')
        b.request=request;b.advance('head',b'{"state":1}',b'{"catalog":1}')
        tree=next(v for path,method,v in calls if path=='/git/trees')
        self.assertEqual({i['path'] for i in tree['tree']},{'state/current.json','catalog.json'})
        self.assertEqual(calls[-1][2],{'sha':'new-commit','force':False})
        self.assertFalse(any(method=='DELETE' for _,method,_ in calls))
    def test_stale_head_prevents_any_git_mutation(self):
        b=GitHubBackend('otu-builder/trace-taxonomy','synthetic-only');calls=[]
        def request(path,method='GET',value=None,**kw):
            calls.append(method)
            return {'object':{'sha':'new-head'}} if 'ref/heads' in path else {'content':base64.b64encode(b'{}').decode()}
        b.request=request
        with self.assertRaises(ValueError):b.advance('old-head',b'{}',b'{}')
        self.assertTrue(all(x=='GET' for x in calls))
if __name__=='__main__':unittest.main()
