"""PredictMed follow-up agent: standalone integration candidate, not clinically validated.
All times must be timezone-aware ISO-8601. No external actions are executed.
Policy intervals and thresholds must be supplied by the integrating application.
Backend owns persistence, authorization, atomic writes and event deduplication.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json, math, heapq, uuid
from copy import deepcopy


def time(value):
    d = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if d.tzinfo is None: raise ValueError('Timezone required')
    return d.astimezone(timezone.utc)


def number(value):
    if isinstance(value, bool): raise ValueError('Boolean is not a measurement')
    n = float(value)
    if not math.isfinite(n): raise ValueError('Nonfinite measurement')
    return n


@dataclass(frozen=True)
class Policy:
    version: str
    intervals_days: dict  # care priority -> proposed interval; approved policy only
    reminder_days: int
    overdue_escalation_days: int
    egfr_decline_pct: float | None
    risk_increase_pp: float | None

    def __post_init__(self):
        if not self.version or not self.intervals_days: raise ValueError('Policy required')
        for v in [*self.intervals_days.values(), self.overdue_escalation_days]:
            if type(v) is not int or v <= 0: raise ValueError('Positive integer days required')
        if type(self.reminder_days) is not int or self.reminder_days < 0: raise ValueError('Invalid reminder interval')
        for v in (self.egfr_decline_pct, self.risk_increase_pp):
            if v is None: continue
            if type(v) not in (int, float) or not 0 < number(v) <= 100: raise ValueError('Invalid threshold')


class FollowUpAgent:
    transitions = {'proposed': {'approved','rejected','cancelled'},
                   'approved': {'scheduled','cancelled'},
                   'scheduled': {'completed','overdue','cancelled'},
                   'overdue': {'completed','scheduled','cancelled'}}
    def __init__(self, policy):
        self.policy = policy

    def _task(self,p,kind,key,reason,now):
        tid = str(uuid.uuid5(uuid.NAMESPACE_URL, json.dumps([p['id'],kind,key])))
        task = dict(id=tid,plan_id=p['id'],patient=p['patient'],cohort=p['cohort'],kind=kind,reason=reason,created_at=now,requires_human_review=True,status='proposed')
        return task

    def process(self,event, *, plan=None, prior_event=None, authorized_reviewer=False):
        """Trusted adapter must authenticate reviewer; never pass raw client flag.
        Event keys: id, type, at, patient, cohort (synthetic/clinical), plus type-specific fields.
        Stable event IDs required for replay. No implicit approval or external messaging.
        Backend supplies a trusted current plan and optional prior_event record with
        event_json and result. Persist result atomically with a plan-version check,
        unique event IDs (scoped by cohort/tenant), and unique task IDs. Never use
        client-supplied plan snapshots or reviewer authorization. No I/O here.
        """
        for k in ('id','type','at','patient','cohort'):
            if not isinstance(event.get(k),str) or not event[k]: raise ValueError('Missing '+k)
        if event['cohort'] not in ('synthetic','clinical'): raise ValueError('Unknown cohort')
        now=time(event['at']); raw=json.dumps(event,sort_keys=True,allow_nan=False)
        if prior_event is not None:
            if prior_event['event_json'] != raw:
                raise ValueError('Event ID collision')
            return deepcopy(prior_event['result'])
        result = self._apply(event, now, authorized_reviewer, deepcopy(plan))
        result['event_json'] = raw
        result['audit'] = dict(event_id=event['id'], patient=event['patient'],
                               cohort=event['cohort'], event_type=event['type'],
                               at=now.isoformat(), reviewer_id=event.get('reviewer_id'),
                               policy_version=self.policy.version)
        return result

    def _apply(self,e,now,authorized,p):
        kind=e['type']; tasks=[]; stamp=now.isoformat()
        if kind=='propose':
            if p is not None: raise ValueError('Plan already exists')
            priority=e['priority']; interval=self.policy.intervals_days.get(priority)
            if interval is None: raise ValueError('No configured interval for priority')
            if not e.get('care_decision_id'): raise ValueError('Care decision reference required')
            p=dict(id=e['id'],patient=e['patient'],cohort=e['cohort'],state='proposed',priority=priority,
                   care_decision_id=e['care_decision_id'],policy_version=self.policy.version,
                   proposed_due=(now+timedelta(days=interval)).isoformat(),due=None,
                   monitoring=deepcopy(e.get('monitoring',[])),last_at=stamp,requires_human_review=True)
        else:
            if p is None or p['id'] != e['plan_id']: raise ValueError('Unknown plan')
            if (p['patient'],p['cohort'])!=(e['patient'],e['cohort']): raise ValueError('Patient/cohort mismatch')
            if now<time(p['last_at']): raise ValueError('Out-of-order event; reconcile upstream')
            if kind in ('approve','reject','schedule','complete','cancel','reschedule'):
                if authorized is not True or not isinstance(e.get('reviewer_id'), str) or not e['reviewer_id'].strip(): raise PermissionError('Authenticated reviewer required')
                target={'approve':'approved','reject':'rejected','schedule':'scheduled','complete':'completed','cancel':'cancelled','reschedule':'scheduled'}[kind]
                if kind=='reschedule' and p['state'] in ('approved','scheduled'): pass
                elif target not in self.transitions.get(p['state'],set()): raise ValueError('Invalid state transition')
                if kind in ('approve','reschedule'):
                    due=time(e['due']);
                    if due<now: raise ValueError('Due date in past')
                    p['due']=due.isoformat()
                if kind=='schedule' and time(p['due']) < now: raise ValueError('Due date in past; reschedule required')
                if kind=='complete' and not e.get('completion_evidence_id'): raise ValueError('Completion evidence required')
                p['state']=target
                if kind=='complete': p['completion_evidence_id']=e['completion_evidence_id']
            elif kind=='tick':
                if p['state'] in ('scheduled','overdue'):
                    due=time(p['due']); delay=(now-due).total_seconds()/86400
                    if delay>0:
                        p['state']='overdue'
                        tasks.append(self._task(p,'overdue',p['due'],'Follow-up overdue',stamp))
                        if delay>=self.policy.overdue_escalation_days: tasks.append(self._task(p,'escalation',p['due'],'Overdue threshold reached',stamp))
                    elif -delay<=self.policy.reminder_days:
                        tasks.append(self._task(p,'reminder',p['due'],'Upcoming approved follow-up',stamp))
            elif kind in ('new_lab','new_prediction','admission','missed_appointment','missing_evidence'):
                if not e.get('evidence_id'): raise ValueError('Evidence reference required')
                metrics={}; reasons=[]
                if kind=='new_lab':
                    a,b=e.get('previous_egfr'),e.get('current_egfr')
                    if a is not None and b is not None:
                        a,b=number(a),number(b)
                        if a<=0 or b<0: raise ValueError('Invalid eGFR')
                        metrics['egfr_decline_pct']=(a-b)/a*100
                        if self.policy.egfr_decline_pct is not None and metrics['egfr_decline_pct']>=self.policy.egfr_decline_pct: reasons.append('Configured eGFR decline threshold reached')
                    tasks.append(self._task(p,'reassessment',e['evidence_id'],'New lab evidence; request existing prediction pipeline',stamp))
                elif kind=='new_prediction':
                    if e.get('comparable') is not True: raise ValueError('Adapter must verify same endpoint, horizon and model version')
                    a,b=number(e['previous_risk']),number(e['current_risk'])
                    if not (0<=a<=1 and 0<=b<=1): raise ValueError('Risk must be probability 0..1')
                    metrics['risk_change_pp']=100*(b-a)
                    if self.policy.risk_increase_pp is not None and metrics['risk_change_pp']>=self.policy.risk_increase_pp: reasons.append('Configured risk change threshold reached')
                elif kind=='admission': reasons.append('New admission reported')
                elif kind=='missed_appointment':
                    if p['state'] in ('scheduled','overdue'):
                        tasks.append(self._task(p,'reminder',e['evidence_id'],'Missed appointment reported',stamp))
                else: tasks.append(self._task(p,'information_request',e['evidence_id'],'Missing evidence; do not impute',stamp))
                if reasons: tasks.append(self._task(p,'escalation',e['evidence_id'],'; '.join(reasons),stamp))
                p['last_metrics']=metrics
            else: raise ValueError('Unsupported event type')
            p['last_at']=stamp
        return {'plan':p,'tasks':tasks,'task_ids':[t['id'] for t in tasks]}

    def queue(self,plans,cohort,priority_order):
        """Existing care priority mapping: smaller rank = higher priority."""
        heap=[]
        for p in plans:
            if p['cohort']==cohort and p['state'] in ('scheduled','overdue'):
                heapq.heappush(heap,(priority_order[p['priority']],time(p['due']),p['id'],p))
        return [deepcopy(heapq.heappop(heap)[-1]) for _ in range(len(heap))]
