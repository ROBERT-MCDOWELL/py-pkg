#!/usr/bin/env python3
# The weekly build workflows: what each target needs, judged on the release assets themselves.
#   latest.py check audiocpp|zonos2|zonos3|torch    the $TARGETS whose asset is not upstream's newest version
#                                                    (none while an older run of the workflow is not finished)
#   latest.py record PROJECT VERSION FILE...         after an upload: each FILE's version and sha256 in the notes
#   latest.py published PROJECT                      after the build jobs uploaded (server.yml): the $MATRIX targets
#                                                    uploaded since $SINCE (check's output), the notes from NOTICEs
#   latest.py prune                                  torch: each $TARGETS wheel's older versions, the +vulkan torch ones built without Vulkan, and every RETIRED file, deleted unless e2a uses them
#   latest.py e2a audiocpp|zonos2|zonos3|torch      e2a's versions of what is published here, moved to it and pushed to
#                                                    $E2A_REPO ($E2A_TOKEN; without it only told)
# A server package's version is the first line of its NOTICE (audio.cpp v0.9.8, zonos2.cpp v0.5.2, ZONOS3-Mini
# <commit>), read once per sha256 and kept in its release's notes as a table; a wheel's version is in its name.
# env: GH_TOKEN (gh), REPO (default $GITHUB_REPOSITORY), TARGETS (JSON list of {target, runner[, plat, suffix]}),
#      VERSION (servers: a tag, zonos3 a full commit, instead of upstream's newest), TORCH / AUDIO / CODEC (torch),
#      PYS (torch, default 3.12), FORCE=true (every target), E2A_TOKEN / E2A_REPO / E2A_BRANCH (e2a)
import ast
import base64
import hashlib
import http.client
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from typing import Optional

REPO = os.environ.get('REPO') or os.environ.get('GITHUB_REPOSITORY') or 'ROBERT-MCDOWELL/py-pkg'
FORCE = os.environ.get('FORCE', 'false') == 'true'
PROJECTS = {
    "audiocpp": dict(script="audio.cpp/build-audiocpp.sh", upstream="0xShug0/audio.cpp", flag="--tag", notice=r'^audio\.cpp (v\S+) '),
    "zonos2": dict(script="zonos2/build-zonos2.sh", upstream="Zyphra/zonos2.cpp", flag="--tag", notice=r'^zonos2\.cpp (v\S+) '),
    "zonos3": dict(script="zonos3/build-zonos3.sh", upstream="Zyphra/ZONOS3-Mini", flag="--commit", notice=r'ZONOS3-Mini ([0-9a-f]{40})\b'),
}
# what zonos3-server is built from: a ZONOS3-Mini commit that changes none of these is no new zonos3.cpp
ZONOS3_PATHS = ['servers/ggml', 'third_party/zyphra-textnorm', 'model/src/zonos3/registries', 'servers/api/openapi.json']
TORCH_PKGS = ['torch', 'torchaudio', 'torchcodec']
# ebook2audiobook installs its torch / torchaudio / torchcodec of some local tags (+vulkan, +jetson7 ...) from these releases
E2A = 'DrewThomasson/ebook2audiobook'
# where e2a's versions are written, never E2A itself: the fork its pull requests come from, on its default branch ('')
E2A_REPO = os.environ.get('E2A_REPO') or 'ROBERT-MCDOWELL/ebook2audiobook'
E2A_BRANCH = os.environ.get('E2A_BRANCH', '')
E2A_CONF = 'lib/conf.py'
E2A_MODELS = 'lib/conf_models.py'
# the torch_matrix rows whose torch and torchaudio e2a installs from these releases; every other row has an index of its own
E2A_ROW = re.compile(r'vulkan|jetson\d+')
# a wheel named in e2a's files: torchaudio-2.3.1+jetson5, torch-2.14.1%2Bvulkan-...
E2A_WHEEL = re.compile(r'\b(?P<pkg>torch|torchaudio|torchcodec)-(?P<ver>\d[\w.]*?)(?:\+|%2B)(?P<tag>[a-z][a-z0-9.]*[a-z0-9])')
# files of these releases for a platform no longer built: prune() deletes each one once e2a no longer installs it
RETIRED = re.compile(r'win_arm64|windows-arm64|^ffmpeg-8\.1-arm64-runtime')
RETIRED_IN = [*TORCH_PKGS, *PROJECTS, 'ffmpeg']
HEADER = "Version of each asset, kept up to date by the weekly build workflows (.github/workflows):\n\n| Asset | Version | sha256 |\n|---|---|---|\n"
# a NOTICE the network kept us from reading: the target waits for the next check, a rebuild for a reset is hours
UNREAD = 'unread'
NETWORK = (urllib.error.URLError, http.client.HTTPException, ConnectionError, TimeoutError)
ROW = re.compile(r'^\| (\S+) \| (\S+) \| ([0-9a-f]{64}) \|$')
WHEEL = re.compile(r'^(?P<pkg>[a-z_]+)-(?P<ver>[^+-]+)\+(?P<suffix>[^-]+)-(?P<tags>.+)-(?P<plat>[^-]+)\.whl$')

def gh(*args:str, check:bool=True, stdin:Optional[str]=None)->Optional[str]:
    r = subprocess.run(['gh', *args], capture_output=True, text=True, input=stdin)
    if r.returncode != 0:
        if check:
            sys.exit(f"gh {' '.join(args)}: {r.stderr.strip()}")
        return None
    return r.stdout

def api(path:str, check:bool=True)->Optional[dict]:
    r = gh('api', path, check=check)
    return json.loads(r) if r else None

def out(key:str, value:str)->None:
    line = f"{key}={value}\n"
    if os.environ.get('GITHUB_OUTPUT'):
        with open(os.environ['GITHUB_OUTPUT'], 'a') as f:
            f.write(line)
    else:
        print(line, end='')

def summary(text:str)->None:
    print(text)
    if os.environ.get('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'], 'a') as f:
            f.write(text + '\n')

def vkey(v:str)->tuple:
    return tuple(int(x) for x in re.findall(r'\d+', v))

def latest_tag(repo:str)->str:
    return api(f"repos/{repo}/releases/latest")['tag_name']

def release(tag:str)->Optional[dict]:
    return api(f"repos/{REPO}/releases/tags/{tag}", check=False)

def digest(asset:dict)->str:
    return (asset.get('digest') or '').removeprefix('sha256:')

def table(body:Optional[str])->dict:
    rows = {}
    for line in (body or '').splitlines():
        m = ROW.match(line.strip())
        if m:
            rows[m[1]] = (m[2], m[3])
    return rows

def write_table(tag:str, rows:dict)->None:
    body = HEADER + ''.join(f"| {n} | {v} | {s} |\n" for n, (v, s) in sorted(rows.items()))
    gh('release', 'edit', tag, '--repo', REPO, '--notes-file', '-', stdin=body)

class RangeFile(io.RawIOBase):
    # a remote file read through HTTP ranges, for zipfile: it reads the central directory at the end and one member
    def __init__(self, url:str):
        with urllib.request.urlopen(urllib.request.Request(url, headers={'Range': 'bytes=0-0'}), timeout=60) as r:
            self.url = r.geturl()
            self.size = int(r.headers['Content-Range'].rsplit('/', 1)[-1])
        self.pos = 0
    def readable(self)->bool:
        return True
    def seekable(self)->bool:
        return True
    def tell(self)->int:
        return self.pos
    def seek(self, offset:int, whence:int=0)->int:
        self.pos = [offset, self.pos + offset, self.size + offset][whence]
        return self.pos
    def read(self, n:int=-1)->bytes:
        end = self.size if n is None or n < 0 else min(self.size, self.pos + n)
        if end <= self.pos:
            return b''
        with urllib.request.urlopen(urllib.request.Request(self.url, headers={'Range': f"bytes={self.pos}-{end - 1}"}), timeout=60) as r:
            data = r.read()
        self.pos += len(data)
        return data
    def readinto(self, b)->int:
        data = self.read(len(b))
        b[:len(data)] = data
        return len(data)

def busy()->bool:
    # an older run of this workflow not finished yet (building, queued or waiting for a runner): this one builds nothing
    # and ends. Older by start, then id: of two runs started together, only one goes on. Outside Actions: never
    run_id = os.environ.get('GITHUB_RUN_ID')
    if not run_id:
        return False
    me = api(f"repos/{REPO}/actions/runs/{run_id}")
    runs = api(f"repos/{REPO}/actions/workflows/{me['workflow_id']}/runs?per_page=100")['workflow_runs']
    older = [r for r in runs if r['id'] != me['id'] and r['status'] != 'completed' and (r['run_started_at'], r['id']) < (me['run_started_at'], me['id'])]
    if not older:
        return False
    print(f"::notice::nothing built: run {older[-1]['id']} of {me['name']} is not finished")
    summary(f"### {me['name']}: nothing built, an older run is not finished\n" + ''.join(f"- [{r['id']}]({r['html_url']}): {r['status']}\n" for r in older))
    out('build', 'false')
    out('busy', 'true')
    return True

def is_notice(name:str)->bool:
    # <package>/NOTICE (or NOTICE at the top), with / or \ (zips made on Windows)
    parts = name.replace('\\', '/').strip('/').split('/')
    return parts[-1] == 'NOTICE' and len(parts) <= 2

def notice_line(url:str, zipped:bool)->Optional[str]:
    # the first line of the package's NOTICE. A .tar.gz is streamed up to it (anywhere in the archive: sometimes the
    # whole download), a .zip read through ranges (a few KB)
    if zipped:
        with zipfile.ZipFile(RangeFile(url)) as z:
            name = next((n for n in z.namelist() if is_notice(n)), None)
            return z.read(name).decode(errors='replace').splitlines()[0] if name else None
    with urllib.request.urlopen(url, timeout=120) as r, tarfile.open(fileobj=r, mode='r|gz') as t:
        for m in t:
            if m.isfile() and is_notice(m.name):
                return t.extractfile(m).readline().decode(errors='replace')
    return None

def notice_version(project:str, asset:dict)->str:
    # the asset's version, '?' (no NOTICE, not that project's, a broken archive: rebuilt) or UNREAD (network)
    line = None
    for attempt in range(3):
        try:
            line = notice_line(asset['browser_download_url'], asset['name'].endswith('.zip'))
            break
        except Exception as e:
            print(f"{asset['name']}: NOTICE not read ({attempt + 1}/3): {type(e).__name__}: {e}")
            if attempt == 2:
                return UNREAD if isinstance(e, NETWORK) else '?'
            time.sleep(30 * (attempt + 1))
    m = re.search(PROJECTS[project]['notice'], line or '')
    return m[1] if m else '?'

def asset_versions(project:str, rel:Optional[dict])->dict:
    # name -> version of every asset of the release: from the notes' table where its sha256 is still the asset's,
    # else from its NOTICE, then the table written back
    if not rel:
        return {}
    rows = table(rel.get('body'))
    found = {}
    todo = []
    for a in rel['assets']:
        row = rows.get(a['name'])
        if row and row[1] == digest(a) and row[0] != '?':
            found[a['name']] = row
        else:
            todo.append(a)
    unread = []
    def read(a:dict)->tuple:
        return a['name'], (notice_version(project, a), digest(a))
    with ThreadPoolExecutor(4) as ex:
        for name, row in ex.map(read, todo):
            print(f"read from its NOTICE: {name} {row[0]}")
            if row[0] == UNREAD:
                unread.append(name)
            else:
                found[name] = row
    if found != rows and all(len(s) == 64 for _, s in found.values()):
        write_table(rel['tag_name'], found)
    return {n: v for n, (v, _) in found.items()} | {n: UNREAD for n in unread}

def asset_name(project:str, target:str)->str:
    return f"{project}-server-{target}.{'zip' if target.startswith('windows-') else 'tar.gz'}"

def zonos3_latest()->str:
    newest = []
    for p in ZONOS3_PATHS:
        c = api(f"repos/{PROJECTS['zonos3']['upstream']}/commits?path={p}&per_page=1")
        if c:
            newest.append((c[0]['commit']['committer']['date'], c[0]['sha']))
    if not newest:
        sys.exit("no commit found in ZONOS3-Mini")
    return max(newest)[1]

def outdated(project:str, have:Optional[str], version:str, explicit:bool, compared:dict)->bool:
    if have == UNREAD:
        return False
    if not have or have == '?':
        return True
    if have == version:
        return False
    if explicit:
        return True
    if project == 'zonos3':
        # the asset's commit behind upstream's (or upstream rewritten: diverged, or the commit gone), not ahead of it
        if have not in compared:
            c = api(f"repos/{PROJECTS['zonos3']['upstream']}/compare/{have}...{version}", check=False)
            compared[have] = c['status'] if c else 'unknown'
        return compared[have] in ('ahead', 'diverged', 'unknown')
    return vkey(version) > vkey(have)

PER_TARGET = ('ubuntu-24.04-arm',)

def check_server(project:str)->None:
    cfg = PROJECTS[project]
    want = os.environ.get('VERSION', '').strip()
    latest = zonos3_latest() if project == 'zonos3' else latest_tag(cfg['upstream'])
    if project == 'zonos3':
        version = want or latest
        if not re.fullmatch(r'[0-9a-f]{40}', version):
            sys.exit(f"zonos3 builds a full 40 character commit, not {version}")
    else:
        version = f"v{want.removeprefix('v')}" if want else latest
    versions = asset_versions(project, release(project))
    matrix = []
    compared = {}
    summary(f"### {project}: upstream's newest {latest}, building {version} where an asset is older\n\n| Target | Runner | Asset | Now | |\n|---|---|---|---|---|")
    for t in json.loads(os.environ['TARGETS']):
        name = asset_name(project, t['target'])
        have = versions.get(name)
        build = FORCE or outdated(project, have, version, bool(want), compared)
        if build:
            matrix.append(t)
        state = 'build' if build else 'NOTICE unread (network), next check' if have == UNREAD else 'up to date'
        summary(f"| {t['target']} | {t['runner']} | {name} | {have or 'not uploaded'} | {state} |")
    out('script', cfg['script'])
    out('flag', cfg['flag'])
    out('version', version)
    out('dir', version[:7] if project == 'zonos3' else version)
    out('release', project)
    # the build jobs upload their packages themselves: an asset updated since then is one of this run's
    out('since', time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()))
    out('matrix', json.dumps(matrix))
    # a build job per runner: its script builds all of that runner's targets in one run (source, patches, tools set up once).
    # On PER_TARGET, a job per target: GitHub stops a job at 6 hours, and each one gets a machine and a disk of its own
    runners = {}
    for t in matrix:
        name = f"{t['runner']}: {t['target']}" if t['runner'] in PER_TARGET else t['runner']
        runners.setdefault((name, t['runner']), []).append(t['target'])
    out('runners', json.dumps([dict(name=n, runner=r, targets=' '.join(ts)) for (n, r), ts in runners.items()]))
    out('build', 'true' if matrix else 'false')

def has_vulkan(ver:str)->bool:
    # torch ver has the CMake file of its Vulkan backend. Only a 404 says no, prune() deletes on it: no answer or a refused
    # one ends the run instead
    r = subprocess.run(['gh', 'api', f"repos/pytorch/pytorch/contents/cmake/VulkanCodegen.cmake?ref=v{ver}", '--silent'], capture_output=True, text=True)
    if r.returncode != 0 and 'HTTP 404' not in r.stderr:
        sys.exit(f"torch {ver}: cmake/VulkanCodegen.cmake not read: {r.stderr.strip()}")
    return r.returncode == 0

def torch_vulkan()->str:
    # the newest torch release that still builds the Vulkan backend (build-torch-vulkan.sh stops on one without it):
    # torch 2.16 dropped it from its CMake (USE_VULKAN, cmake/VulkanCodegen.cmake), aten/src/ATen/native/vulkan stays
    # unbuilt. Not cut short at the newest +vulkan torch published here: that one may be such a wheel without Vulkan
    rels = api("repos/pytorch/pytorch/releases?per_page=30")
    tags = sorted((r['tag_name'][1:] for r in rels if not r['draft'] and not r['prerelease'] and re.fullmatch(r'v\d+\.\d+\.\d+', r['tag_name'])), key=vkey, reverse=True)
    for t in tags:
        if has_vulkan(t):
            return t
        print(f"::warning::torch {t} no longer builds the Vulkan backend (no cmake/VulkanCodegen.cmake): not built")
    sys.exit("no torch release with the Vulkan backend found")

def check_torch()->None:
    pys = os.environ.get('PYS', '3.12').split()
    assets = {p: [a['name'] for a in (release(p) or {}).get('assets', [])] for p in TORCH_PKGS}
    published = max((m['ver'] for m in map(WHEEL.match, assets['torch']) if m and m['suffix'] == 'vulkan'), key=vkey, default='')
    vers = {
        "torch": (os.environ.get('TORCH') or torch_vulkan()).removeprefix('v'),
        "torchaudio": (os.environ.get('AUDIO') or latest_tag('pytorch/audio')).removeprefix('v'),
        "torchcodec": (os.environ.get('CODEC') or latest_tag('meta-pytorch/torchcodec')).removeprefix('v'),
    }
    matrix = []
    summary(f"### torch {vers['torch']}, torchaudio {vers['torchaudio']}, torchcodec {vers['torchcodec']} (newest +vulkan torch published: {published or 'none'}), python {' '.join(pys)}\n\n| Target | Runner | Not published | |\n|---|---|---|---|")
    for t in json.loads(os.environ['TARGETS']):
        suffix = t.get('suffix', 'vulkan')
        have = set()
        miss = []
        for p in TORCH_PKGS:
            for py in pys:
                tag = 'cp' + py.replace('.', '')
                # cpXY-cpXY, or py3-none (one wheel for every Python: torchaudio from 2.11.1, torchcodec from 1.0)
                rx = re.compile(rf"^{p}-{re.escape(vers[p])}\+{re.escape(suffix)}-({tag}-{tag}|py3-none)-{re.escape(t['plat'])}\.whl$")
                names = [n for n in assets[p] if rx.match(n)]
                have.update(names)
                if not names:
                    miss.append(f"{p} {tag}")
        build = FORCE or bool(miss)
        if build:
            matrix.append(t | dict(suffix=suffix, have=' '.join(sorted(have))))
        summary(f"| {t['target']} | {t['runner']} | {', '.join(miss) or '-'} | {'build' if build else 'up to date'} |")
    out('torch', vers['torch'])
    out('audio', vers['torchaudio'])
    out('codec', vers['torchcodec'])
    out('matrix', json.dumps(matrix))
    out('build', 'true' if matrix else 'false')

def sha256(path:str)->str:
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()

def record(project:str, version:str, files:list[str])->None:
    # the table of the release as it is now (its assets, their digests), the uploaded files at their version
    rel = release(project)
    rows = table(rel.get('body'))
    found = {}
    for a in rel['assets']:
        row = rows.get(a['name'])
        found[a['name']] = row if row and row[1] == digest(a) else ('?', digest(a))
    for f in files:
        found[os.path.basename(f)] = (version, sha256(f))
    write_table(project, found)

def published(project:str)->None:
    # after the build jobs: the $MATRIX targets whose asset was uploaded since $SINCE (the report's BUILT), then the
    # notes' table brought up to date from the NOTICE of each asset that changed
    since = os.environ['SINCE']
    rel = release(project)
    new = {a['name'] for a in rel['assets'] if a['updated_at'] >= since}
    built = [t['target'] for t in json.loads(os.environ['MATRIX']) if asset_name(project, t['target']) in new]
    summary(f"### {rel['tag_name']}: uploaded since {since}\n" + ''.join(f"- {asset_name(project, t)}\n" for t in built))
    out('built', ' '.join(built))
    asset_versions(project, rel)

def const(node:Optional[ast.AST])->Optional[str]:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None

def e2a_parse(root:str)->tuple:
    # the e2a checkout at root, parsed, never run: its torch_matrix rows ({tag: {'last': .., 'audio': .., 'codec': ..}}),
    # its torchaudio_max values and every (pkg, version, local tag) wheel its files name (torchaudio-2.3.1+jetson5)
    named = set()
    matrix = {}
    audio_max = set()
    for top, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d != '.git']
        for f in files:
            path = os.path.join(top, f)
            if not os.path.isfile(path) or os.path.getsize(path) > 4 << 20:
                continue
            with open(path, 'rb') as fh:
                text = fh.read().decode(errors='ignore')
            named.update((m['pkg'], m['ver'], m['tag']) for m in E2A_WHEEL.finditer(text))
            if not f.endswith('.py'):
                continue
            try:
                nodes = ast.walk(ast.parse(text))
            except (SyntaxError, ValueError):
                continue
            for n in nodes:
                if isinstance(n, ast.Assign):
                    names, value = [t.id for t in n.targets if isinstance(t, ast.Name)], n.value
                elif isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name):
                    names, value = [n.target.id], n.value
                else:
                    continue
                if 'torchaudio_max' in names and const(value):
                    audio_max.add(const(value))
                if 'torch_matrix' in names and isinstance(value, ast.Dict):
                    for k, v in zip(value.keys, value.values):
                        if const(k) and isinstance(v, ast.Dict):
                            matrix[const(k)] = {const(a): const(b) for a, b in zip(v.keys, v.values) if const(a) and const(b)}
    return matrix, audio_max, named

def e2a_audio(torch_ver:str, audio_max:set)->set:
    # the torchaudio e2a pairs with this torch (DeviceInstaller.torchaudio_version): the torch version, clamped to
    # torchaudio_max
    return {m if vkey(torch_ver)[:3] > vkey(m)[:3] else torch_ver for m in audio_max or {torch_ver}}

def e2a_tree(root:str)->set:
    # (pkg, version, local tag) of every py-pkg wheel the e2a checkout at root installs: per torch_matrix row, torch
    # 'last', torchaudio its 'audio' or e2a_audio('last'), torchcodec 'codec'; and every wheel its files name. Empty: no
    # torch_matrix found
    matrix, audio_max, used = e2a_parse(root)
    if not matrix:
        return set()
    for tag, row in matrix.items():
        last = row.get('last')
        if last:
            used.add(('torch', last, tag))
            used.update(('torchaudio', a, tag) for a in e2a_audio(last, audio_max))
        if row.get('audio'):
            used.add(('torchaudio', row['audio'], tag))
        if row.get('codec'):
            used.add(('torchcodec', row['codec'], tag))
    return used

def e2a_files(root:str)->set:
    # the names of the files of these releases (server packages) that the e2a checkout at root downloads by their URL
    r = subprocess.run(['git', '-C', root, 'grep', '-hoIiE', r'/py-pkg/releases/download/[a-z0-9_-]+/[a-z0-9_.%+-]+'], capture_output=True, text=True)
    return {line.rsplit('/', 1)[-1] for line in r.stdout.splitlines()}

def e2a_clone(ref:str, d:str, repo:str=E2A)->str:
    # e2a at ref ('': its default branch) into d; the error, '' when cloned
    r = subprocess.run(['git', 'clone', '-q', '--depth', '1', *(['--branch', ref] if ref else []), f"https://github.com/{repo}", d], capture_output=True, text=True)
    return ' '.join(r.stderr.split()) or 'git clone failed' if r.returncode else ''

def e2a_used()->Optional[tuple]:
    # the wheels e2a installs from its default branch or its latest release, and the files it downloads. None: one of
    # them not read, then nothing can be known unused
    rel = api(f"repos/{E2A}/releases/latest", check=False)
    if not rel or not rel.get('tag_name'):
        print(f"::warning::{E2A}: latest release not found, nothing deleted")
        return None
    used = set()
    files = set()
    for ref in ('', rel['tag_name']):
        with tempfile.TemporaryDirectory() as d:
            err = e2a_clone(ref, d)
            found = set() if err else e2a_tree(d)
            named = set() if err else e2a_files(d)
        if not found or not named:
            print(f"::warning::{E2A} {ref or 'default branch'}: {err or ('no py-pkg file found' if found else 'no torch_matrix found')}, nothing deleted")
            return None
        print(f"{E2A} {ref or 'default branch'}: {len(found)} wheels and {len(named)} files in use")
        used |= found
        files |= named
    return used, files

def prune()->None:
    # per $TARGETS local tag and platform, each package's versions older than its newest published one, and the +vulkan
    # torch ones built without the backend: deleted unless e2a (default branch or latest release) installs them. So is
    # every RETIRED file. Other local tags (+jetson5 ...) and platforms stay
    found = e2a_used()
    if found is None:
        return
    used, files = found
    lanes = {(t.get('suffix', 'vulkan'), t['plat']) for t in json.loads(os.environ['TARGETS'])}
    # a +vulkan torch past it has no Vulkan in it (2.16.0): never the newest one, or the good ones would go, and deleted
    # itself once a good one is published for its platform
    last = torch_vulkan()
    for p in TORCH_PKGS:
        wheels = [(a['name'], m) for a in (release(p) or {}).get('assets', []) if (m := WHEEL.match(a['name'])) and m['pkg'] == p]
        for suffix, plat in sorted(lanes):
            lane = [(n, m) for n, m in wheels if m['suffix'] == suffix and m['plat'] == plat]
            newest = max((m['ver'] for _, m in lane if (p, suffix) != ('torch', 'vulkan') or vkey(m['ver']) <= vkey(last)), key=vkey, default=None)
            for name, m in lane:
                if not newest or vkey(m['ver']) == vkey(newest):
                    continue
                if (p, m['ver'], suffix) in used:
                    print(f"- {p}: {name} kept, e2a installs {m['ver']}+{suffix}")
                    continue
                why = f"no Vulkan in torch {m['ver']}, {last} is the last with it" if vkey(m['ver']) > vkey(newest) else f"{newest}+{suffix} published and e2a does not use {m['ver']}"
                print(f"- {p}: {name} deleted, {why}")
                gh('release', 'delete-asset', p, name, '--repo', REPO, '--yes')
    # e2a runs on a retired platform as long as it names a server package for it: past that, a wheel in use is in use on
    # its other platforms only
    runs = any(RETIRED.search(f) for f in files)
    for p in RETIRED_IN:
        for name in sorted(a['name'] for a in (release(p) or {}).get('assets', []) if RETIRED.search(a['name'])):
            # a wheel of another tag than E2A_ROW's (+cpu, +cu134): e2a has its own index for it
            m = WHEEL.match(name)
            if runs and E2A_ROW.fullmatch(m['suffix']) and (m['pkg'], m['ver'], m['suffix']) in used if m else name in files:
                print(f"- {p}: {name} kept, its platform is no longer built but e2a still installs it")
                continue
            print(f"- {p}: {name} deleted, its platform is no longer built and e2a does not use it")
            gh('release', 'delete-asset', p, name, '--repo', REPO, '--yes')

def e2a_set(text:str, rx:str, value:str, what:str)->str:
    # the one value between rx's two groups, the rest of the file as it is
    text, n = re.subn(rx, lambda m: m[1] + value + m[2], text, flags=re.M)
    if n != 1:
        sys.exit(f"{E2A_REPO}: {what} found {n} times, e2a not written")
    return text

def e2a_get(text:str, rx:str, what:str)->str:
    m = re.search(rx, text, flags=re.M)
    if not m:
        sys.exit(f"{E2A_REPO}: {what} not found, e2a not written")
    return text[m.end(1):m.start(2)]

def e2a_packages(project:str, models:str)->tuple:
    # the version of the packages e2a downloads from this project's release, when every one of them holds the same: a
    # target that failed is behind the others, and e2a has one version for all. Else '' and why
    rel = release(project) or {}
    rows = table(rel.get('body'))
    have = {a['name']: rows[a['name']][0] for a in rel.get('assets', []) if a['name'] in rows and rows[a['name']][1] == digest(a)}
    names = sorted(set(re.findall(rf"/releases/download/{project}/({project}-server-[\w.-]+)", models)))
    vers = {}
    for n in names:
        vers.setdefault(have.get(n, '?'), []).append(n)
    if len(vers) == 1 and '?' not in vers:
        return next(iter(vers)), ''
    return '', '; '.join(f"{v}: {len(ns)} package(s){' ' + ', '.join(ns) if len(ns) < 4 else ''}" for v, ns in sorted(vers.items())) or 'e2a names no package of it'

def e2a_official(models:str)->tuple:
    # audio.cpp's newest plain release (vX.Y.Z: its side releases, v0.9.8-mr3-acemusic, carry no such names) and the
    # packages e2a takes from it that this release does not have
    rels = [r for r in api(f"repos/{PROJECTS['audiocpp']['upstream']}/releases?per_page=30") if not r['draft'] and not r['prerelease'] and re.fullmatch(r'v\d+(\.\d+)+', r['tag_name'])]
    rel = max(rels, key=lambda r: vkey(r['tag_name']))
    ver = rel['tag_name'].removeprefix('v')
    assets = {a['name'] for a in rel['assets']}
    return ver, sorted(n for x in set(re.findall(r'\{audiocpp_release\}([\w.-]+)', models)) if (n := f"audio-v{ver}{x}") not in assets)

def e2a_weights(root:str, models:str)->list[str]:
    # the GGUFs e2a's zonos3 engine loads that are not the same at the revision it pins and at the newest one:
    # zonos3-server refuses those of another schema, which only a run can tell
    repo = PROJECTS['zonos3']['upstream']
    pinned = e2a_get(models, r'^( {8}"revision": ")[0-9a-f]{40}(",)$', 'zonos3 revision')
    with open(os.path.join(root, 'lib/classes/tts_engines/presets/zonos3_presets.py'), encoding='utf-8') as f:
        files = set(re.findall(r'"(gguf/[\w./-]+\.gguf)"', models + f.read()))
    def tree(rev:str)->dict:
        with urllib.request.urlopen(f"https://huggingface.co/api/models/{repo}/tree/{rev}/gguf", timeout=60) as r:
            return {f['path']: (f.get('lfs') or f)['oid'] for f in json.load(r)}
    old, new = tree(pinned), tree('main')
    return sorted(f for f in files if f not in old or old[f] != new.get(f))

def e2a_servers(project:str, root:str)->tuple:
    # conf_models.py with the versions of the packages published here: (its text, [(value, old, new)], [left as it is, why])
    with open(os.path.join(root, E2A_MODELS), encoding='utf-8', newline='') as f:
        text = f.read()
    models = text
    done = []
    left = []
    def move(what:str, rx:str, new:str, up:bool=False)->None:
        nonlocal text
        old = e2a_get(text, rx, what)
        if old != new and (not up or vkey(new) > vkey(old)):
            text = e2a_set(text, rx, new, what)
            done.append((what, old, new))
    ver, why = e2a_packages(project, models)
    if not ver:
        left.append(f"{project}: the packages published are not of one version ({why})")
    elif project == 'audiocpp':
        move('audiocpp_own_version', r"^(audiocpp_own_version = ')[^'\n]+(')$", ver.removeprefix('v'))
    elif project == 'zonos2':
        move('zonos2 version', r"""^( {4}TTS_ENGINES\['ZONOS2'\]: \{\r?\n {8}"version": ")[^"\n]+(",)$""", ver.removeprefix('v'))
    elif changed := e2a_weights(root, models):
        left.append(f"zonos3 commit {ver}: Zyphra changed {', '.join(changed)} since the revision e2a pins, move both by hand")
        print(f"::warning::e2a zonos3: {', '.join(changed)} changed since the revision it pins, commit and revision to move by hand")
    else:
        move('zonos3 commit', r'^( {8}"commit": ")[0-9a-f]{40}(",)$', ver)
    if project == 'audiocpp':
        ver, missing = e2a_official(models)
        if missing:
            left.append(f"audiocpp_version: audio.cpp {ver} has no {', '.join(missing)}")
        else:
            move('audiocpp_version', r"^(audiocpp_version = ')[^'\n]+(')$", ver, up=True)
    return text, done, left

def e2a_torch(root:str)->tuple:
    # conf.py with each E2A_ROW at the newest torch published here for it: a wheel on every platform and Python its
    # torch of now has one for, and on every $TARGETS platform of its tag for $PYS; the torchaudio e2a pairs with it
    # (e2a_audio) next to each; where e2a takes torchcodec from here too (macOS, Jetson), one on all of
    # them, the row's or a newer one. Same return as e2a_servers
    with open(os.path.join(root, E2A_CONF), encoding='utf-8', newline='') as f:
        text = f.read()
    matrix, audio_max, _ = e2a_parse(root)
    pys = ['cp' + py.replace('.', '') for py in os.environ.get('PYS', '3.12').split()]
    targets = json.loads(os.environ['TARGETS'])
    # not those of a platform no longer built: the row would wait for a newer one for ever
    wheels = [m for p in TORCH_PKGS for a in (release(p) or {}).get('assets', []) if (m := WHEEL.match(a['name'])) and m['pkg'] == p and not RETIRED.search(a['name'])]
    done = []
    left = []
    for tag, row in matrix.items():
        if not E2A_ROW.fullmatch(tag) or not row.get('last'):
            continue
        lane = [m for m in wheels if m['suffix'] == tag]
        need = {(m['plat'], m['tags']) for m in lane if m['pkg'] == 'torch' and m['ver'] == row['last']}
        need |= {(t['plat'], f"{py}-{py}") for t in targets if t.get('suffix', 'vulkan') == tag for py in pys}
        def lacks(pkg:str, ver:str, where:set)->list[str]:
            # a wheel for that Python, or py3-none for all of them
            return [f"{pkg} {ver} {plat} {tags.split('-')[0]}" for plat, tags in sorted(where) if not any(m['pkg'] == pkg and m['ver'] == ver and m['plat'] == plat and m['tags'] in (tags, 'py3-none') for m in lane)]
        news = {m['ver'] for m in lane if m['pkg'] == 'torch' and vkey(m['ver']) > vkey(row['last'])}
        if news and tag == 'vulkan':
            # past it, a +vulkan torch was built without the backend (2.16.0)
            last = torch_vulkan()
            news = {v for v in news if vkey(v) <= vkey(last)}
        own = {(plat, tags) for plat, tags in need if tag != 'vulkan' or plat.startswith('macosx')} if row.get('codec') else set()
        codecs = sorted({m['ver'] for m in lane if m['pkg'] == 'torchcodec' and vkey(m['ver']) >= vkey(row.get('codec') or '0')}, key=vkey, reverse=True)
        codec = next((c for c in codecs if not lacks('torchcodec', c, own)), None) if own else row.get('codec', '')
        for ver in sorted(news, key=vkey, reverse=True):
            missing = lacks('torch', ver, need) + [x for a in sorted(e2a_audio(ver, audio_max), key=vkey) for x in lacks('torchaudio', a, need)]
            if codec is None:
                missing.append('one torchcodec on every platform that takes it from here')
            if missing:
                left.append(f"{tag} torch {ver}: missing {', '.join(missing)}")
                continue
            rx = rf'^( {{4}}"{tag}":[^\n]*?"%s": ")[^"\n]*("[^\n]*)$'
            text = e2a_set(text, rx % 'last', ver, f"torch_matrix {tag} last")
            done.append((f"torch_matrix {tag} last", row['last'], ver))
            if codec != row.get('codec', ''):
                text = e2a_set(text, rx % 'codec', codec, f"torch_matrix {tag} codec")
                done.append((f"torch_matrix {tag} codec", row['codec'], codec))
            break
    return text, done, left

def e2a_push(root:str, path:str, text:str, message:str)->str:
    # one commit on the branch cloned at root; the error, '' when pushed
    ast.parse(text)
    with open(os.path.join(root, path), 'w', encoding='utf-8', newline='') as f:
        f.write(text)
    # the token in git's environment, out of the command line, the clone's config and every message
    auth = base64.b64encode(f"x-access-token:{os.environ['E2A_TOKEN']}".encode()).decode()
    env = os.environ | dict(GIT_CONFIG_COUNT='1', GIT_CONFIG_KEY_0='http.https://github.com/.extraheader', GIT_CONFIG_VALUE_0=f"AUTHORIZATION: basic {auth}")
    who = ['-c', 'user.name=github-actions[bot]', '-c', 'user.email=41898282+github-actions[bot]@users.noreply.github.com']
    for args in ([*who, 'commit', '-q', '-m', message, '--', path], ['push', '-q', 'origin', 'HEAD']):
        r = subprocess.run(['git', '-C', root, *args], capture_output=True, text=True, env=env)
        if r.returncode != 0:
            return ' '.join((r.stderr or r.stdout).split()) or f"git {args[-1]} failed"
    return ''

def e2a_bump(project:str)->None:
    # the four workflows start together and may push together, and so may a person: cloned and judged again on each try
    err = ''
    for attempt in range(5):
        if attempt:
            time.sleep(20 * attempt)
        with tempfile.TemporaryDirectory() as d:
            err = e2a_clone(E2A_BRANCH, d, E2A_REPO)
            if err:
                continue
            text, done, left = e2a_torch(d) if project == 'torch' else e2a_servers(project, d)
            if done and os.environ.get('E2A_TOKEN'):
                err = e2a_push(d, E2A_CONF if project == 'torch' else E2A_MODELS, text, f"py-pkg {project}: " + ', '.join(f"{what} {new}" for what, _, new in done))
                if err:
                    continue
        state = ('waiting' if left else 'up to date') if not done else 'written' if os.environ.get('E2A_TOKEN') else 'to write, no E2A_TOKEN secret'
        summary(f"### e2a ({E2A_REPO}): {state}\n" + ('\n| Value | Was | Now |\n|---|---|---|\n' + ''.join(f"| {what} | {old} | {new} |\n" for what, old, new in done) if done else '') + ''.join(f"\n- left as it is, {x}" for x in left))
        if done and not os.environ.get('E2A_TOKEN'):
            print(f"::warning::e2a not written, no E2A_TOKEN secret: {', '.join(f'{what} {new}' for what, _, new in done)}")
        return
    sys.exit(f"{E2A_REPO} not written: {err}")

if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else ''
    if cmd == 'check' and len(sys.argv) == 3 and sys.argv[2] == 'torch':
        busy() or check_torch()
    elif cmd == 'check' and len(sys.argv) == 3 and sys.argv[2] in PROJECTS:
        busy() or check_server(sys.argv[2])
    elif cmd == 'record' and len(sys.argv) > 4 and sys.argv[2] in PROJECTS:
        record(sys.argv[2], sys.argv[3], sys.argv[4:])
    elif cmd == 'published' and len(sys.argv) == 3 and sys.argv[2] in PROJECTS:
        published(sys.argv[2])
    elif cmd == 'prune' and len(sys.argv) == 2:
        prune()
    elif cmd == 'e2a' and len(sys.argv) == 3 and sys.argv[2] in (*PROJECTS, 'torch'):
        e2a_bump(sys.argv[2])
    else:
        sys.exit(f"usage: {sys.argv[0]} check audiocpp|zonos2|zonos3|torch | record PROJECT VERSION FILE... | published PROJECT | prune | e2a audiocpp|zonos2|zonos3|torch")
