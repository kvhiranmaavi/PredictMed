"""Draft one review queue per assigned nurse. No changes to schedules."""
from .clinical import day, flag

def prioritize(summaries, assignments, capacity, work_date, minutes=20):
    if type(minutes) is not int or minutes <= 0: raise ValueError('Positive whole review minutes required')
    when = day(work_date)
    if not summaries: raise ValueError('No cases')
    mode = summaries[0]['synthetic_only']
    slots, owners = {}, {}
    for row in capacity:
        if day(row['work_date']) != when: continue
        nurse = row['team_id'],row['nurse_id']
        if nurse in slots or flag(row['is_synthetic']) != mode:
            raise ValueError('Duplicate or incompatible shift')
        shift, used = int(row['shift_minutes']),int(row['already_booked_minutes'])
        if not 0 <= used <= shift: raise ValueError('Invalid shift')
        slots[nurse] = shift-used
    for row in assignments:
        k = row['member_key']
        if k in owners or flag(row['is_synthetic']) != mode: raise ValueError('Invalid assignment')
        owners[k] = row['team_id'],row['nurse_id']
    result = dict(work_date=when.isoformat(),review_minutes=minutes,synthetic_only=mode,
                  requires_nurse_approval=True,proposed=[],overflow=[],data_review=[],
                  unassigned=[],unallocated_alerts=[],remaining_minutes=[])
    seen = set()
    def order(c):
        return (c['route']!='clinical_review', -(c['risk_12m'] if c['risk_12m'] is not None else -1),
                c['member_key'])
    for c in sorted(summaries,key=order):
        key = c['member_key']
        if key in seen or c['synthetic_only'] != mode or day(c['as_of']) != when:
            raise ValueError('Duplicate, mixed-source or wrong-date case')
        seen.add(key)
        nurse = owners.get(key,(None,None))
        item = dict(member_key=key,team_id=nurse[0],nurse_id=nurse[1],route=c['route'],
                    risk_12m=c['risk_12m'],alerts=c['alerts'],requires_nurse_approval=True)
        if c['route']=='data_review':
            bucket='data_review'
        elif nurse not in slots:
            bucket='unassigned'
        elif slots[nurse] < minutes:
            bucket='overflow'
        else:
            bucket='proposed'
            slots[nurse]-=minutes
        result[bucket].append(item)
        if c['alerts'] and bucket!='proposed':
            result['unallocated_alerts'].append(key)
    result['remaining_minutes']=[dict(team_id=t,nurse_id=n,minutes=m) for (t,n),m in sorted(slots.items())]
    return result
