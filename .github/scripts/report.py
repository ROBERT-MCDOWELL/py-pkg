#!/usr/bin/env python3
# The weekly build workflows' report, on a run that builds (an update), POSTed to build_reporter.lol, which mails it:
#   report.py start    $PROJECT $VERSION: the $MATRIX targets about to build, each on its runner
#   report.py end      each job of this run: its result, its time, the link to a failed one. Also a check that failed.
#                      The servers (a build job per runner, or per target): also each target, uploaded or not ($BUILT)
# Secrets REPORT_URL (build_reporter.lol's https URL) and REPORT_KEY (its BUILD_REPORT_KEY): the JSON body is signed,
# X-Build-Signature: sha1=<HMAC-SHA1 of the body, hex> (build_reporter.lol runs on PHP 4: no SHA-256 there). Without
# them nothing is sent; a report that cannot be sent is a warning, never a failed run.
# env: GH_TOKEN (gh, end), PROJECT, VERSION, MATRIX (JSON list of {target, runner}), BUILT (servers, end: the targets
#      the build jobs uploaded, space separated; unset for torch, whose build jobs are one per target), PARTS_BUILT
#      (torch, end: true once the target built in parts is published), GITHUB_* (the run)
import hashlib
import hmac
import http.client
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from typing import Optional

REPO = os.environ.get('GITHUB_REPOSITORY', 'ROBERT-MCDOWELL/py-pkg')
FAILED = ('failure', 'timed_out', 'startup_failure', 'action_required')

def post(report:dict)->None:
    url = os.environ.get('REPORT_URL', '').strip()
    key = os.environ.get('REPORT_KEY', '').strip()
    what = f"{report['project']} {report['version']}".strip() + f": {report['summary']}"
    if not url or not key:
        print(f"::notice::no REPORT_URL or REPORT_KEY secret, report not sent: {what}")
        return
    body = json.dumps(report).encode()
    sig = hmac.new(key.encode(), body, hashlib.sha1).hexdigest()
    # a User-Agent of our own: some hosts refuse Python-urllib's
    req = urllib.request.Request(url, data=body, method='POST', headers={'Content-Type': 'application/json', 'User-Agent': 'py-pkg-build-report', 'X-Build-Signature': f"sha1={sig}"})
    # the same body (its time) on every attempt: build_reporter.lol mails a run's report once
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                print(f"report sent ({r.status}): {what}")
                return
        except urllib.error.HTTPError as e:
            err = f"{e.code} {e.reason}"
            if e.code < 500:
                break
        except (urllib.error.URLError, http.client.HTTPException, OSError) as e:
            err = f"{type(e).__name__}: {e}"
        print(f"report not sent ({attempt + 1}/3): {err}")
        if attempt < 2:
            time.sleep(15 * (attempt + 1))
    print(f"::warning::report not sent ({what}): {err}")

def report(summary:str, jobs:list[dict])->dict:
    return dict(
        kind=sys.argv[1],
        repository=REPO,
        run_id=os.environ.get('GITHUB_RUN_ID', ''),
        run_attempt=os.environ.get('GITHUB_RUN_ATTEMPT', '1'),
        project=os.environ['PROJECT'],
        version=os.environ.get('VERSION', '').strip(),
        summary=summary,
        # a string: a JSON number may come out a float in PHP 4's json_decode (Compat.php)
        time=str(int(time.time())),
        jobs=jobs,
    )

def targets()->list[dict]:
    return json.loads(os.environ.get('MATRIX') or '[]')

def start()->None:
    matrix = targets()
    post(report(f"build of {len(matrix)} target(s) started", [dict(name=f"{t['target']} ({t['runner']})", result='to build') for t in matrix]))

def jobs()->Optional[list[dict]]:
    # the latest attempt of every job of this run, this one (still running) left out
    r = subprocess.run(['gh', 'api', f"repos/{REPO}/actions/runs/{os.environ.get('GITHUB_RUN_ID', '')}/jobs?filter=latest&per_page=100"], capture_output=True, text=True)
    if r.returncode != 0:
        print(f"::warning::jobs of the run not read: {r.stderr.strip()}")
        return None
    return [j for j in json.loads(r.stdout)['jobs'] if j['status'] == 'completed']

def took(job:dict)->str:
    if not job.get('started_at') or not job.get('completed_at'):
        return '-'
    s = int((datetime.fromisoformat(job['completed_at']) - datetime.fromisoformat(job['started_at'])).total_seconds())
    return f"{s // 3600}h {s // 60 % 60:02d}m" if s >= 3600 else f"{s // 60}m {s % 60:02d}s"

def end()->None:
    found = jobs()
    if found is None:
        post(report("run ended, results not read", []))
        return
    # a called workflow's jobs are named "<caller job> / <job>"
    for j in found:
        j['name'] = j['name'].split(' / ', 1)[-1]
    matrix = targets()
    names = {f"{t['target']} ({t['runner']})" for t in matrix}
    uploaded = os.environ.get('BUILT')
    rows = []
    if uploaded is None:
        # torch: a build job per target, named "<target> (<runner>)", one of them in parts, "<target> (<runner>), part N",
        # those not needed skipped as "part N"
        found = [j for j in found if not (j['conclusion'] == 'skipped' and re.fullmatch(r'part \d+', j['name']))]
        built = sum(j['name'] in names and j['conclusion'] == 'success' for j in found) + (os.environ.get('PARTS_BUILT') == 'true')
        word = 'built'
    else:
        # the servers: a build job per runner (or per target), the targets uploaded in BUILT; a row for each target
        done = set(uploaded.split())
        built = sum(t['target'] in done for t in matrix)
        word = 'uploaded'
        rows = [dict(name=f"{t['target']} ({t['runner']})", result='uploaded' if t['target'] in done else 'not uploaded', time='-', url='') for t in matrix]
    if any(j['conclusion'] in FAILED for j in found):
        state = 'FAILED'
    elif any(j['conclusion'] == 'cancelled' for j in found):
        state = 'cancelled'
    else:
        state = 'success'
    check = next((j for j in found if j['name'] == 'check'), None)
    if check and check['conclusion'] in FAILED:
        what = 'check failed, nothing built'
    else:
        what = f"{built} of {len(names)} target(s) {word}"
    post(report(f"{state}, {what}", [dict(name=j['name'], result=j['conclusion'], time=took(j), url=j['html_url'] if j['conclusion'] in FAILED else '') for j in found] + rows))

if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) == 2 else ''
    if cmd == 'start':
        start()
    elif cmd == 'end':
        end()
    else:
        sys.exit(f"usage: {sys.argv[0]} start | end")
