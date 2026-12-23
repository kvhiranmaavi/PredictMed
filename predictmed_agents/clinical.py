"""Deterministic research summaries. Consumes already screened, as-of evidence."""
from datetime import date, datetime
from math import isfinite, fsum


def day(x):
    return datetime.fromisoformat(str(x)).date()


def flag(x):
    v = str(x).lower()
    if v in ('1','true'): return True
    if v in ('0','false'): return False
    raise ValueError('Expected an explicit boolean or 0/1')


def number(x):
    if isinstance(x, bool) or not isfinite(float(x)):
        raise ValueError('Expected a finite number')
    return float(x)


def clinical_reasoning(score, timeline, evidence=None):
    """One prediction snapshot. Never infer missing probabilities or medication effects."""
    key = score['member_key']
    cutoff = day(score['as_of'])
    synthetic = flag(score['synthetic_only'])
    if not key or not str(key).strip():
        raise ValueError('Missing member key')
    status = score['eligibility']
    alerts, notes, observations = [], [], {}
    if status == 'clinical_review' or flag(score['sudden_drop_review']):
        alerts.append('Layer 1 clinical review flag')
    for row in timeline:
        if row['member_key'] != key:
            raise ValueError('Mixed member history')
        if 'is_synthetic' in row and flag(row['is_synthetic']) != synthetic:
            raise ValueError('Mixed timeline sources')
        d = day(row['date'])
        if d > cutoff or (row.get('available_at') and day(row['available_at']) > cutoff):
            continue
        if row.get('egfr') in (None,''): continue
        value = number(row['egfr'])
        if value <= 0 or d in observations:
            raise ValueError('Invalid or duplicate timeline measurement')
        observations[d] = dict(date=d.isoformat(), egfr=value,
                               g_category=row.get('g_category') or None,
                               a_category=row.get('a_category') or None)
    visits = [observations[d] for d in sorted(observations)]
    risk = None
    if status == 'research_scored':
        risk = number(score['risk_12m'])
        if not 0 <= risk <= 1: raise ValueError('Risk outside [0,1]')
        if cutoff not in observations or len(visits) < 3:
            notes.append('Scored record missing supporting history. Check input pairing.')
            risk = None
    else:
        notes.append('Prediction withheld by upstream pipeline: '+status)
    lines = ['12-month progression estimate %.2f%%.' % (100*risk)
             if risk is not None else 'No usable risk estimate.']
    if visits:
        lines.append('Observed eGFR: '+', '.join('%s %.1f' % (v['date'],v['egfr']) for v in visits)+'.')
    drivers, slope, medication = [], None, None
    if evidence is not None:
        if (evidence['member_key'] != key or day(evidence['as_of']) != cutoff
                or flag(evidence['synthetic_only']) != synthetic):
            raise ValueError('Evidence does not match member/date/source')
        if evidence.get('independent_review') is not None and flag(evidence['independent_review']):
            alerts.append('Independent review requested by upstream assessment')
        if evidence.get('medication_pattern'):
            if not synthetic: raise ValueError('Medication patterns restricted to simulation')
            medication = evidence['medication_pattern']
            lines.append('Simulated medication pattern: '+str(medication)+'.')
        if evidence.get('lmm_slope_year') is not None:
            slope = number(evidence['lmm_slope_year'])
            lines.append('Fitted eGFR slope %+.2f per year.' % slope)
        if risk is not None and 'shap' in evidence:
            try:
                x = evidence['shap']
                raw = x['contributions']
                if isinstance(raw, list):
                    mapped = {v['feature']: v['contribution'] for v in raw}
                    if len(mapped) != len(raw):
                        raise ValueError('Duplicate feature')
                    raw = mapped
                parts = {k:number(v) for k,v in raw.items()}
                base = number(x['reference_probability'])
                if (x['member_key'] != key or not parts or not 0 <= base <= 1
                        or abs(number(x['predicted_risk'])-risk)>1e-6
                        or abs(base+fsum(parts.values())-risk)>1e-6):
                    raise ValueError()
                drivers = [dict(feature=k,contribution_pp=round(100*parts[k],5))
                           for k in sorted(parts,key=lambda k:(-abs(parts[k]),k))[:3] if parts[k]]
            except (ValueError,TypeError,AttributeError,KeyError,OverflowError):
                notes.append('SHAP mismatch. Explanation withheld.')
    if not drivers: notes.append('No verified nonzero SHAP drivers available.')
    else:
        lines.append('Model contributions: '+', '.join('%s %+.2f pp' %
                     (v['feature'].replace('_',' '),v['contribution_pp']) for v in drivers)+'.')
    if not medication: notes.append('Medication pattern unavailable.')
    route = 'clinical_review' if alerts else 'data_review' if risk is None else 'risk_review'
    return dict(member_key=key,as_of=cutoff.isoformat(),synthetic_only=synthetic,
                eligibility=status,flags=score.get('flags',''),event_flags=score.get('event_flags',''),
                route=route,alerts=alerts,risk_12m=risk,observations=visits,
                lmm_slope_year=slope,drivers=drivers,medication_pattern=medication,
                summary=' '.join(lines),limitations=notes,requires_nurse_approval=True)
