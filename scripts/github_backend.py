"""Narrow GitHub adapter. Never invoked by tests or preparation."""
import base64, json, urllib.error, urllib.parse, urllib.request

class SafeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urllib.parse.urlsplit(newurl).scheme != 'https': raise ValueError('HTTPS required')
        redirected = super().redirect_request(req, fp, code, msg, headers, newurl)
        if redirected and urllib.parse.urlsplit(newurl).netloc != urllib.parse.urlsplit(req.full_url).netloc:
            redirected.remove_header('Authorization')
        return redirected

class GitHubBackend:
    def __init__(self, repository, token):
        if repository != 'otu-builder/trace-taxonomy': raise ValueError('Unexpected publishing repository')
        self.base = 'https://api.github.com/repos/' + repository
        self.token = token
    def request(self, path, method='GET', value=None, raw=None, accept='application/vnd.github+json'):
        data = raw if raw is not None else (json.dumps(value).encode() if value is not None else None)
        url = path if path.startswith('https://uploads.github.com/') else self.base + path
        headers = {'Authorization': 'Bearer ' + self.token, 'Accept': accept,
                   'User-Agent': 'Trace-taxonomy-publisher/1', 'X-GitHub-Api-Version': '2022-11-28'}
        if data is not None: headers['Content-Type'] = 'application/octet-stream' if raw is not None else 'application/json'
        with urllib.request.build_opener(SafeRedirect()).open(urllib.request.Request(url, data=data, headers=headers, method=method), timeout=90) as response:
            body = response.read(64 * 1024**2 + 1)
            if len(body) > 64 * 1024**2: raise ValueError('GitHub response exceeds phase-1 bound')
            return body if accept == 'application/octet-stream' else json.loads(body)
    def current(self):
        head = self.request('/git/ref/heads/main')['object']['sha']
        value = self.request('/contents/state/current.json?ref=' + head)
        return head, base64.b64decode(value['content'])
    def find(self, tag):
        try: return self.request('/releases/tags/' + urllib.parse.quote(tag, safe=''))
        except urllib.error.HTTPError as e:
            if e.code != 404: raise
            # Drafts may not be returned by the tags endpoint. Page through all releases.
            page = 1
            while True:
                releases = self.request(f'/releases?per_page=100&page={page}')
                for release in releases:
                    if release['tag_name'] == tag: return release
                if len(releases) < 100: return None
                page += 1
    def create_draft(self, tag, head):
        return self.request('/releases', 'POST', {'tag_name': tag, 'target_commitish': head,
            'name': tag, 'draft': True, 'body': 'Validated Trace JSON pack; provenance and SHA-256 included.'})
    def download(self, asset):
        return self.request('/releases/assets/' + str(asset['id']), accept='application/octet-stream')
    def upload(self, release, name, data):
        url = release['upload_url'].split('{')[0] + '?name=' + urllib.parse.quote(name, safe='')
        return self.request(url, 'POST', raw=data)
    def make_public(self, release):
        self.request('/releases/' + str(release['id']), 'PATCH', {'draft': False})
    def advance(self, expected, state, catalog):
        if self.current()[0] != expected: raise ValueError('Concurrent catalog change')
        commit = self.request('/git/commits/' + expected)
        tree = self.request('/git/trees', 'POST', {'base_tree': commit['tree']['sha'], 'tree': [
            {'path': name, 'mode': '100644', 'type': 'blob', 'content': data.decode('utf-8')}
            for name, data in [('state/current.json', state), ('catalog.json', catalog)]]})
        new = self.request('/git/commits', 'POST', {'message': 'Publish validated taxonomy catalog',
            'tree': tree['sha'], 'parents': [expected]})
        # Non-force fast-forward update is the compare-and-swap barrier.
        self.request('/git/refs/heads/main', 'PATCH', {'sha': new['sha'], 'force': False})
