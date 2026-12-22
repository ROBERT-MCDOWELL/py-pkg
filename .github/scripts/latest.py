#!/usr/bin/env python3
# The weekly build workflows: what each target needs, judged on the release assets themselves.
#   latest.py check audiocpp|zonos2|zonos3|torch    the $TARGETS whose asset is not upstream's newest version
#                                                    (none while an older run of the workflow is not finished)
#   latest.py record PROJECT VERSION FILE...         after an upload: each FILE's version and sha256 in the notes
#   latest.py published PROJECT                      after the build jobs uploaded (server.yml): the $MATRIX targets
#                                                    uploaded since $SINCE (check's output), the notes from NOTICEs
#   latest.py prune                                  torch: each $TARGETS wheel's older versions deleted, unless e2a uses them
#   latest.py ready                                  torch: can e2a's vulkan row move to the newest +vulkan torch published
# A server package's version is the first line of its NOTICE (audio.cpp v0.9.8, zonos2.cpp v0.5.2, ZONOS3-Mini
# <commit>), read once per sha256 and kept in its release's notes as a table; a wheel's version is in its name.
# env: GH_TOKEN (gh), REPO (default $GITHUB_REPOSITORY), TARGETS (JSON list of {target, runner[, plat, suffix]}),
#      VERSION (servers: a tag, zonos3 a full commit, instead of upstream's newest), TORCH / AUDIO / CODEC (torch),
#      PYS (torch, default 3.12), FORCE=true (every target)
import ast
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
# a wheel named in e2a's files: torchaudio-2.3.1+jetson5, torch-2.14.1%2Bvulkan-...
E2A_WHEEL = re.compile(r'\b(?P<pkg>torch|torchaudio|torchcodec)-(?P<ver>\d[\w.]*?)(?:\+|%2B)(?P<tag>[a-z][a-z0-9.]*[a-z0-9])')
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

def torch_vulkan()->str:
    # the newest torch release that still builds the Vulkan backend (build-torch-vulkan.sh stops on one without it):
    # torch 2.16 dropped it from its CMake (USE_VULKAN, cmake/VulkanCodegen.cmake), aten/src/ATen/native/vulkan stays
    # unbuilt. Not cut short at the newest +vulkan torch published here: that one may be such a wheel without Vulkan
    rels = api("repos/pytorch/pytorch/releases?per_page=30")
    tags = sorted((r['tag_name'][1:] for r in rels if not r['draft'] and not r['prerelease'] and re.fullmatch(r'v\d+\.\d+\.\d+', r['tag_name'])), key=vkey, reverse=True)
    for t in tags:
        if gh('api', f"repos/pytorch/pytorch/contents/cmake/VulkanCodegen.cmake?ref=v{t}", '--silent', check=False) is not None:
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

def e2a_clone(ref:str, d:str)->str:
    # e2a at ref ('': its default branch) into d; the error, '' when cloned
    r = subprocess.run(['git', 'clone', '-q', '--depth', '1', *(['--branch', ref] if ref else []), f"https://github.com/{E2A}", d], capture_output=True, text=True)
    return ' '.join(r.stderr.split()) or 'git clone failed' if r.returncode else ''

def e2a_used()->Optional[set]:
    # the wheels e2a installs from its default branch or its latest release. None: one of them not read, then nothing
    # can be known unused
    rel = api(f"repos/{E2A}/releases/latest", check=False)
    if not rel or not rel.get('tag_name'):
        print(f"::warning::{E2A}: latest release not found, no wheel deleted")
        return None
    used = set()
    for ref in ('', rel['tag_name']):
        with tempfile.TemporaryDirectory() as d:
            err = e2a_clone(ref, d)
            found = set() if err else e2a_tree(d)
        if not found:
            print(f"::warning::{E2A} {ref or 'default branch'}: {err or 'no torch_matrix found'}, no wheel deleted")
            return None
        print(f"{E2A} {ref or 'default branch'}: {len(found)} wheels in use")
        used |= found
    return used

def prune()->None:
    # per $TARGETS local tag and platform, each package's versions older than its newest published one: deleted unless
    # e2a (default branch or latest release) installs them. Other local tags (+jetson5, +cpu ...) and platforms stay
    used = e2a_used()
    if used is None:
        return
    lanes = {(t.get('suffix', 'vulkan'), t['plat']) for t in json.loads(os.environ['TARGETS'])}
    for p in TORCH_PKGS:
        wheels = [(a['name'], m) for a in (release(p) or {}).get('assets', []) if (m := WHEEL.match(a['name'])) and m['pkg'] == p]
        for suffix, plat in sorted(lanes):
            lane = [(n, m) for n, m in wheels if m['suffix'] == suffix and m['plat'] == plat]
            newest = max((m['ver'] for _, m in lane), key=vkey, default=None)
            for name, m in lane:
                if vkey(m['ver']) >= vkey(newest):
                    continue
                if (p, m['ver'], suffix) in used:
                    print(f"- {p}: {name} kept, e2a installs {m['ver']}+{suffix}")
                    continue
                print(f"- {p}: {name} deleted, {newest}+{suffix} published and e2a does not use {m['ver']}")
                gh('release', 'delete-asset', p, name, '--repo', REPO, '--yes')

def ready()->None:
    # whether e2a's vulkan torch_matrix row (default branch) can move to the newest +vulkan torch published here: every
    # $TARGETS vulkan platform has its wheel for $PYS, and the torchaudio e2a pairs with it (e2a_audio); macOS, where e2a
    # takes torchcodec from here too, one torchcodec, the row's or a newer one, on every macOS platform. Reported only
    with tempfile.TemporaryDirectory() as d:
        err = e2a_clone('', d)
        matrix, audio_max, _ = ({}, set(), set()) if err else e2a_parse(d)
    row = matrix.get('vulkan') or {}
    if not row.get('last'):
        print(f"::warning::{E2A}: {err or 'no vulkan row in torch_matrix'}, bump not checked")
        return
    pys = ['cp' + py.replace('.', '') for py in os.environ.get('PYS', '3.12').split()]
    plats = sorted({t['plat'] for t in json.loads(os.environ['TARGETS']) if t.get('suffix', 'vulkan') == 'vulkan'})
    wheels = [m for p in TORCH_PKGS for a in (release(p) or {}).get('assets', []) if (m := WHEEL.match(a['name'])) and m['suffix'] == 'vulkan']
    def has(pkg:str, ver:str, plat:str)->bool:
        # a wheel for every Python of $PYS: cpXY-cpXY, or py3-none for all of them
        return all(any(m['pkg'] == pkg and m['ver'] == ver and m['plat'] == plat and m['tags'] in (f"{py}-{py}", 'py3-none') for m in wheels) for py in pys)
    newest = max((m['ver'] for m in wheels if m['pkg'] == 'torch'), key=vkey, default=None)
    summary(f"### e2a vulkan bump\n\ne2a's vulkan row: torch {row['last']}, torchcodec {row.get('codec') or '-'}; torchaudio_max {', '.join(sorted(audio_max)) or '-'}")
    if not newest or vkey(newest) <= vkey(row['last']):
        summary(f"\nUp to date: {newest or 'no'} +vulkan torch here is the newest.")
        return
    audios = sorted(e2a_audio(newest, audio_max), key=vkey)
    macs = [p for p in plats if p.startswith('macosx')]
    codecs = sorted({m['ver'] for m in wheels if m['pkg'] == 'torchcodec' and vkey(m['ver']) >= vkey(row.get('codec') or '0')}, key=vkey, reverse=True)
    codec = next((c for c in codecs if all(has('torchcodec', c, p) for p in macs)), None) if macs else row.get('codec')
    summary(f"\nTo torch {newest}, torchaudio {', '.join(audios)}, torchcodec {codec or 'none on every macOS platform'}:\n\n| Platform | torch {newest} | torchaudio {', '.join(audios)} | torchcodec |\n|---|---|---|---|")
    missing = []
    for plat in plats:
        t = has('torch', newest, plat)
        a = all(has('torchaudio', v, plat) for v in audios)
        c = ', '.join(v for v in codecs if has('torchcodec', v, plat)) or 'none' if plat in macs else 'PyPI'
        missing += [f"torch {newest} {plat}"] * (not t) + [f"torchaudio {plat}"] * (not a)
        summary(f"| {plat} | {'yes' if t else 'missing'} | {'yes' if a else 'missing'} | {c} |")
    if macs and not codec:
        missing.append('one torchcodec on every macOS platform')
    if missing:
        summary(f"\nNot ready, missing: {'; '.join(missing)}.")
    else:
        summary(f"\nReady: in lib/conf.py torch_matrix['vulkan'] \"last\": \"{newest}\", \"codec\": \"{codec}\".")
        print(f"::notice::e2a vulkan bump ready: torch {newest}, torchcodec {codec}")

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
    elif cmd == 'ready' and len(sys.argv) == 2:
        ready()
    else:
        sys.exit(f"usage: {sys.argv[0]} check audiocpp|zonos2|zonos3|torch | record PROJECT VERSION FILE... | published PROJECT | prune | ready")
