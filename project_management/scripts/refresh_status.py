"""Recompute derived roadmap counters only; never changes task/stage truth."""
import argparse, datetime, json, pathlib, re, sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
DB = ROOT / 'PROJECT_STATUS.json'
VALID = {'VERIFIED_COMPLETE','COMPLETE_WITH_LIMITATIONS','PARTIALLY_COMPLETE','IN_PROGRESS','NOT_STARTED','BLOCKED','NEEDS_REVIEW'}

def validate(d):
    errors=[]; tasks=d.get('tasks',[]); ids={t.get('task_id') for t in tasks}
    required={'task_id','stage_id','phase_id','subphase_id','task_name','description','priority','status','dependencies','acceptance_criteria','verification_method','evidence','estimated_effort','actual_effort','blockers','completion_date'}
    if len(ids)!=len(tasks): errors.append('duplicate task IDs')
    for t in tasks:
        missing=required-set(t)
        if missing: errors.append(f"{t.get('task_id')}: missing fields {sorted(missing)}")
        if t.get('status') not in VALID: errors.append(f"{t.get('task_id')}: invalid status")
        for dep in t.get('dependencies',[]):
            if dep not in ids: errors.append(f"{t.get('task_id')}: missing dependency {dep}")
        if t.get('status')=='VERIFIED_COMPLETE':
            if not t.get('evidence') or not t.get('acceptance_criteria_met') or not t.get('verified_by') or not t.get('verified_at'):
                errors.append(f"{t.get('task_id')}: verified status lacks evidence/acceptance/reviewer/date")
    if d.get('current_task') and d['current_task'].split(' — ')[0] not in ids:
        errors.append('current_task ID is not in task register')
    return errors

def dependency_gaps(d):
    by_id={t['task_id']:t for t in d.get('tasks',[])}
    return [{'task_id':t['task_id'],'dependency':dep,'dependency_status':by_id[dep]['status']}
            for t in d.get('tasks',[]) for dep in t.get('dependencies',[])
            if by_id[dep]['status']!='VERIFIED_COMPLETE']

def refresh(d, verified=False):
    ts=d['tasks']; done=sum(t['status']=='VERIFIED_COMPLETE' for t in ts)
    d['overall_progress']=round(100*done/len(ts),1) if ts else 0
    d['completed_tasks']=[t['task_id'] for t in ts if t['status']=='VERIFIED_COMPLETE']
    d['remaining_tasks']=[t['task_id'] for t in ts if t['status']!='VERIFIED_COMPLETE']
    d['blocked_tasks']=[t['task_id'] for t in ts if t['status']=='BLOCKED']
    for s in d['stages']:
        group=[t for t in ts if t['stage_id']==s['stage_id']]
        n=sum(t['status']=='VERIFIED_COMPLETE' for t in group)
        s.update(task_total=len(group),verified_complete_tasks=n,progress=round(100*n/len(group),1) if group else 0)
    now=datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat().replace('+00:00','Z')
    d['last_status_refresh']=now
    if verified: d['last_verified_update']=now
    else:
        dates=[t.get('verified_at') for t in ts if t['status']=='VERIFIED_COMPLETE' and t.get('verified_at')]
        if dates: d['last_verified_update']=max(dates)
    gaps=dependency_gaps(d)
    d['dependency_gaps']=gaps
    d['blocked_tasks']=sorted(set(d['blocked_tasks']+[g['task_id'] for g in gaps]))
    return d

def render_dashboard(d):
    path=ROOT/'PROJECT_DASHBOARD.md'
    text=path.read_text(encoding='utf-8')
    task_id=d['current_task'].split(' — ')[0]
    text=re.sub(r'^> \*\*YOU ARE HERE\*\*.*$',
        f"> **YOU ARE HERE** · Stage **{d['current_stage']}** / Phase **{d['current_phase']}** / Task **{d['current_task']}** (`{next(t['status'] for t in d['tasks'] if t['task_id']==task_id)}`)",
        text,flags=re.M)
    text=re.sub(r'^> Last verified update:.*$',
        f"> Last verified update: **{d['last_verified_update'][:10]}** · Overall status: **{d['overall_status']}** · **{d['overall_progress']}% strictly verified**",
        text,flags=re.M)
    counts={}
    for t in d['tasks']: counts[t['status']]=counts.get(t['status'],0)+1
    count_line=(f"| Task counts | {len(d['tasks'])} mapped; {counts.get('VERIFIED_COMPLETE',0)} verified; "
        f"{counts.get('COMPLETE_WITH_LIMITATIONS',0)} limitation-only; {counts.get('NEEDS_REVIEW',0)} review; "
        f"{counts.get('PARTIALLY_COMPLETE',0)} partial; {counts.get('BLOCKED',0)} blocked; "
        f"{counts.get('NOT_STARTED',0)} not started |")
    text=re.sub(r'^\| Task counts \|.*$',count_line,text,flags=re.M)
    text=re.sub(r'^\| Task counts \|.*$',count_line[:-2]+f"; {len(d.get('dependency_gaps',[]))} dependency gaps |",text,flags=re.M)
    n=len(d['tasks']); done=len(d['completed_tasks']); pct=d['overall_progress']; blocks=round(pct/5)
    progress=f"{done}/{n} verified · **{pct}%** · {'█'*blocks}{'░'*(20-blocks)}"
    text=re.sub(r'^\d+/\d+ verified · .*$',progress,text,flags=re.M)
    start='| Stage | Strict verified tasks | State |'
    a=text.find(start)
    b=text.find('\n## What is established',a)
    if a>=0 and b>a:
        rows=[start,'|---|---:|---|']
        for s in d['stages']:
            q=s['verified_complete_tasks']; rows.append(f"| {s['stage_id']} · {s['name']} | {'█'*q}{'░'*(s['task_total']-q)} {q}/{s['task_total']} | `{s['status']}` |")
        text=text[:a]+'\n'.join(rows)+text[b:]
    path.write_text(text,encoding='utf-8')

def render_kanban(d):
    lanes=[('Verified complete',{'VERIFIED_COMPLETE'}),('In progress',{'IN_PROGRESS'}),
           ('Needs review / partial',{'NEEDS_REVIEW','PARTIALLY_COMPLETE','COMPLETE_WITH_LIMITATIONS'}),
           ('Blocked',{'BLOCKED'}),('Not started',{'NOT_STARTED'})]
    out=['# Task Kanban board','',f"Refreshed from PROJECT_STATUS.json on {d.get('last_status_refresh',d['last_verified_update'])}. Stage approval remains a separate manual gate.",'', '| Verified complete | In progress | Needs review / partial | Blocked | Not started |','|---|---|---|---|---|']
    cells=[]
    for name,states in lanes:
        ids=[f"{t['task_id']} {t['task_name']}" for t in d['tasks'] if t['status'] in states]
        cells.append('<br>'.join(ids) if ids else '—')
    out.append('| '+' | '.join(cells)+' |')
    out+=['','Items retain their detailed dependencies, evidence, acceptance criteria, effort, and dates in PROJECT_STATUS.json. COMPLETE_WITH_LIMITATIONS is shown in the review lane and is not a passed gate.','']
    (ROOT/'KANBAN.md').write_text('\n'.join(out),encoding='utf-8')

def render_trackers(d):
    ts=d['tasks']; stages=d['stages']
    out=['# Task register','','Machine-readable task detail is in PROJECT_STATUS.json.','', '| ID | Stage | Phase | Task | Priority | Status |','|---|---|---|---|---|---|']
    out += [f"| {t['task_id']} | {t['stage_id']} | {t['phase_id']} / {t['subphase_id']} | {t['task_name']} | {t['priority']} | `{t['status']}` |" for t in ts]
    (ROOT/'TASKS.md').write_text('\n'.join(out)+'\n',encoding='utf-8')
    out=['# Phase tracker','','| Stage | Phase | Subphase | Status |','|---|---|---|---|']
    for p in d['phases']:
        for sub in p.get('subphases',[]): out.append(f"| {p['stage_id']} · {next(s['name'] for s in stages if s['stage_id']==p['stage_id'])} | {p['phase_id']} · {p['name']} | {sub['subphase_id']} · {sub['name']} | `{p['status']}` |")
    (ROOT/'PHASE_TRACKER.md').write_text('\n'.join(out)+'\n',encoding='utf-8')
    for s in stages:
        path=ROOT/'stages'/('stage_'+s['stage_id']+'.md'); text=path.read_text(encoding='utf-8')
        text=re.sub(r'^\*\*Status:\*\*.*$',f"**Status:** `{s['status']}`  ",text,flags=re.M)
        a=text.find('| ID | Phase / subphase |'); b=text.find('\n\n## Stage gate',a)
        if a>=0 and b>a:
            rows=['| ID | Phase / subphase | Task | Status | Priority | Dependencies | Verification cue |','|---|---|---|---|---|---|---|']
            for t in ts:
                if t['stage_id']==s['stage_id']:
                    rows.append(f"| {t['task_id']} | {t['phase_id']} / {t['subphase_id']} | {t['task_name']} | `{t['status']}` | {t['priority']} | {', '.join(t['dependencies']) or '—'} | {t['verification_method']} |")
            text=text[:a]+'\n'.join(rows)+text[b:]
        path.write_text(text,encoding='utf-8')
    path=ROOT/'MASTER_ROADMAP.md'; text=path.read_text(encoding='utf-8')
    a=text.find('| Stage | Name | Status |'); b=text.find('\n\nGate order',a)
    if a>=0 and b>a:
        rows=['| Stage | Name | Status |','|---|---|---|']+[f"| {s['stage_id']} | {s['name']} | `{s['status']}` |" for s in stages]
        text=text[:a]+'\n'.join(rows)+text[b:]; path.write_text(text,encoding='utf-8')
    rows=['# Blockers','','| ID | Severity | State | Blocker | Evidence reviewed | Closure criteria |','|---|---|---|---|---|---|']
    rows += [f"| {b['id']} | {b['severity']} | {b['status']} | {b['title']} | {'; '.join(b.get('evidence',[]))} | {b['resolution_criteria']} |" for b in d['blockers']]
    rows += ['', 'Evidence paths/commands are relative to the repository root. Closure requires dated verification.']
    (ROOT/'BLOCKERS.md').write_text('\n'.join(rows)+'\n',encoding='utf-8')

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--check',action='store_true'); ap.add_argument('--refresh',action='store_true')
    ap.add_argument('--task'); ap.add_argument('--status',choices=sorted(VALID)); ap.add_argument('--evidence',action='append',default=[])
    ap.add_argument('--reviewer'); ap.add_argument('--acceptance-met',action='store_true'); a=ap.parse_args()
    update=bool(a.task or a.status or a.evidence or a.reviewer or a.acceptance_met)
    if sum((a.check,a.refresh,update))!=1: ap.error('choose exactly one of --check, --refresh, or task update arguments')
    d=json.loads(DB.read_text(encoding='utf-8')); errors=validate(d)
    if errors:
        print('\n'.join('ERROR: '+e for e in errors)); return 1
    if update:
        if not a.task or not a.status: ap.error('task update requires --task and --status')
        matches=[t for t in d['tasks'] if t['task_id']==a.task]
        if not matches: print('ERROR: unknown task ID'); return 1
        task=matches[0]; previous={'status':task['status'],'evidence':task['evidence']}
        if a.status=='VERIFIED_COMPLETE':
            if not a.evidence or not a.reviewer or not a.acceptance_met:
                print('ERROR: VERIFIED_COMPLETE requires --evidence, --reviewer, and --acceptance-met'); return 1
            by_id={t['task_id']:t for t in d['tasks']}
            pending=[dep for dep in task['dependencies'] if by_id[dep]['status']!='VERIFIED_COMPLETE']
            if pending: print('ERROR: incomplete dependencies: '+', '.join(pending)); return 1
            missing=[ev for ev in a.evidence if not (ROOT.parent/ev).exists()]
            if missing: print('ERROR: evidence path not found from repository root: '+', '.join(missing)); return 1
            task['evidence']=list(dict.fromkeys(task['evidence']+a.evidence)); task['acceptance_criteria_met']=True
            task['verified_by']=a.reviewer; task['verified_at']=datetime.datetime.now(datetime.timezone.utc).date().isoformat()
            task['completion_date']=task['verified_at']
        else:
            task['status']=a.status
            if a.evidence: task['evidence']=list(dict.fromkeys(task['evidence']+a.evidence))
            task['acceptance_criteria_met']=False; task['verified_by']=None; task['verified_at']=None; task['completion_date']=None
        task['status']=a.status
        event={'at':datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat().replace('+00:00','Z'),'task_id':a.task,'previous':previous,'new':{'status':task['status'],'evidence':task['evidence']},'reviewer':a.reviewer,'note':'Human-asserted task update; stage status was not changed.'}
        hist=ROOT/'history'/'status_history.jsonl'; hist.parent.mkdir(exist_ok=True)
        with hist.open('a',encoding='utf-8') as f:f.write(json.dumps(event,ensure_ascii=False)+'\n')
        d=refresh(d,verified=(a.status=='VERIFIED_COMPLETE')); DB.write_text(json.dumps(d,ensure_ascii=False,indent=2)+'\n',encoding='utf-8'); render_dashboard(d); render_kanban(d); render_trackers(d)
        print(f"Updated {a.task} to {a.status}; task history recorded. No stage status was changed.")
        return 0
    before=d.get('overall_progress'); expected=round(100*sum(t['status']=='VERIFIED_COMPLETE' for t in d['tasks'])/len(d['tasks']),1)
    if a.check:
        gaps=dependency_gaps(d)
        expected_done=[t['task_id'] for t in d['tasks'] if t['status']=='VERIFIED_COMPLETE']
        expected_remaining=[t['task_id'] for t in d['tasks'] if t['status']!='VERIFIED_COMPLETE']
        expected_blocked=sorted(set([t['task_id'] for t in d['tasks'] if t['status']=='BLOCKED']+[g['task_id'] for g in gaps]))
        stale=(before!=expected or set(expected_done)!=set(d.get('completed_tasks',[])) or
               set(expected_remaining)!=set(d.get('remaining_tasks',[])) or expected_blocked!=d.get('blocked_tasks',[]) or
               gaps!=d.get('dependency_gaps',[]))
        print(f"JSON/task references valid; derived progress {expected}% (stored {before}%); incomplete dependency edges: {len(gaps)}. Read-only.")
        return 1 if stale else 0
    old={k:d.get(k) for k in ('overall_progress','completed_tasks','remaining_tasks','blocked_tasks','last_verified_update')}
    d=refresh(d); DB.write_text(json.dumps(d,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    render_dashboard(d); render_kanban(d); render_trackers(d)
    hist=ROOT/'history'/'status_history.jsonl'; hist.parent.mkdir(exist_ok=True)
    entry={'refreshed_at':d['last_status_refresh'],'derived_before':old,'derived_after':{k:d.get(k) for k in old if k!='last_verified_update'},'note':'Derived counters refreshed from human-reviewed task statuses; no task or stage status changed.'}
    with hist.open('a',encoding='utf-8') as f:f.write(json.dumps(entry,ensure_ascii=False)+'\n')
    counts={}
    for t in d['tasks']: counts[t['status']]=counts.get(t['status'],0)+1
    report=['# Periodic status snapshot', '', f"Generated: {d['last_status_refresh']}", '', f"Last verified task update: {d['last_verified_update']}", '', f"Strict verified progress: {d['overall_progress']}% ({len(d['completed_tasks'])}/{len(d['tasks'])} tasks).", '', '## Task counts', '']
    report += [f"- {k}: {v}" for k,v in sorted(counts.items())]
    report += ['', '## Dependency gaps', '']
    report += [f"- {g['task_id']} waits for {g['dependency']} (currently {g['dependency_status']})" for g in d['dependency_gaps']] or ['- None']
    report += ['', '## Open blockers', '']
    report += [f"- {b['id']} [{b['severity']}]: {b['title']}" for b in d['blockers'] if b['status']=='OPEN'] or ['- None']
    report += ['', '## Gate rule', '', 'This report is derived from human-maintained task records. It did not change task or stage statuses and does not approve any stage.', '']
    (ROOT/'reports'/('status_snapshot_'+d['last_verified_update'].replace(':','').replace('-','')+'.md')).write_text('\n'.join(report),encoding='utf-8')
    print('Derived progress and task lists refreshed. No task or stage status was changed.')
    return 0
if __name__=='__main__': sys.exit(main())
