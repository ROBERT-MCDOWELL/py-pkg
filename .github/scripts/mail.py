#!/usr/bin/env python3
# The daily build workflows' mail, on a run that builds (an update): one when it starts, one with each job's result.
#   mail.py start    $PROJECT $VERSION: the $MATRIX targets about to build, each on its runner
#   mail.py end      each job of this run: its result, its time, the link to a failed one. Also a check that failed
# SMTP: repository variables SMTP_HOST, SMTP_PORT (465: SSL, else STARTTLS; default 465), secrets SMTP_USER,
# SMTP_PASSWORD, MAIL_TO (comma separated), MAIL_FROM (default SMTP_USER). Without SMTP_HOST or MAIL_TO nothing is
# sent; a mail that cannot be sent is a warning, never a failed run.
# env: GH_TOKEN (gh, end), PROJECT, VERSION, MATRIX (JSON list of {target, runner}), GITHUB_* (the run)
import json
import os
import re
import smtplib
import ssl
import subprocess
import sys
from datetime import datetime
from email.message import EmailMessage
from typing import Optional

REPO = os.environ.get('GITHUB_REPOSITORY', 'ROBERT-MCDOWELL/py-pkg')
RUN = f"{os.environ.get('GITHUB_SERVER_URL', 'https://github.com')}/{REPO}/actions/runs/{os.environ.get('GITHUB_RUN_ID', '')}"
FAILED = ('failure', 'timed_out', 'startup_failure', 'action_required')

def send(subject:str, body:str)->None:
    host = os.environ.get('SMTP_HOST', '').strip()
    port = int(os.environ.get('SMTP_PORT') or 465)
    user = os.environ.get('SMTP_USER', '').strip()
    sender = os.environ.get('MAIL_FROM', '').strip() or user
    to = [a.strip() for a in os.environ.get('MAIL_TO', '').split(',') if a.strip()]
    if not host or not to or not sender:
        print(f"::notice::no SMTP_HOST, MAIL_TO or MAIL_FROM / SMTP_USER set, mail not sent: {subject}")
        return
    msg = EmailMessage()
    msg['Subject'] = subject
    msg['From'] = sender
    msg['To'] = ', '.join(to)
    msg.set_content(body)
    ctx = ssl.create_default_context()
    try:
        # never a password in clear: SSL on 465, STARTTLS (refused by the server: not sent) on any other port
        with smtplib.SMTP_SSL(host, port, timeout=60, context=ctx) if port == 465 else smtplib.SMTP(host, port, timeout=60) as s:
            if port != 465:
                s.starttls(context=ctx)
            if user:
                s.login(user, os.environ.get('SMTP_PASSWORD', ''))
            s.send_message(msg)
        print(f"mail sent: {subject}")
    except (smtplib.SMTPException, OSError) as e:
        print(f"::warning::mail not sent ({subject}): {type(e).__name__}: {e}")

def title()->str:
    # zonos3's version is a full commit: its first 7 characters in the subject
    version = os.environ.get('VERSION', '').strip()
    short = version[:7] if re.fullmatch(r'[0-9a-f]{40}', version) else version
    return f"{os.environ['PROJECT']} {short}".strip()

def targets()->list[dict]:
    return json.loads(os.environ.get('MATRIX') or '[]')

def start()->None:
    matrix = targets()
    body = f"{os.environ['PROJECT']} {os.environ.get('VERSION', '')}: {len(matrix)} target(s) to build\n\n"
    body += ''.join(f"- {t['target']} on {t['runner']}\n" for t in matrix)
    send(f"[py-pkg] {title()}: build of {len(matrix)} target(s) started", body + f"\n{RUN}\n")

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
        send(f"[py-pkg] {title()}: run ended, results not read", f"{RUN}\n")
        return
    # a called workflow's jobs are named "<caller job> / <job>"
    for j in found:
        j['name'] = j['name'].split(' / ', 1)[-1]
    names = {f"{t['target']} ({t['runner']})" for t in targets()}
    builds = [j for j in found if j['name'] in names]
    built = sum(j['conclusion'] == 'success' for j in builds)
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
        what = f"{built} of {len(names)} target(s) built"
    body = f"{title()}: {state}, {what}\n\n"
    for j in found:
        link = f"  {j['html_url']}" if j['conclusion'] in FAILED else ''
        body += f"- {j['name']}: {j['conclusion']}, {took(j)}{link}\n"
    send(f"[py-pkg] {title()}: {state}, {what}", body + f"\n{RUN}\n")

if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) == 2 else ''
    if cmd == 'start':
        start()
    elif cmd == 'end':
        end()
    else:
        sys.exit(f"usage: {sys.argv[0]} start | end")
