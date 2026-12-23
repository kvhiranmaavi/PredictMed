import unittest
from copy import deepcopy
from predictmed_agents.followup import FollowUpAgent, Policy
from predictmed_agents.followup_adapter import prediction_event, proposal
from predictmed_agents.clinical import clinical_reasoning
from predictmed_agents.care import prioritize
from followup_replay import simulate, stamp


def at(n):
    return stamp(f"2026-01-{n:02d}")


class Followup(unittest.TestCase):
    def setUp(self):
        self.policy = Policy("unit", {"risk_review": 3}, 1, 2, 20, 5)
        self.agent = FollowUpAgent(self.policy)
        self.base = dict(patient="A", cohort="synthetic", plan_id="P")
        self.plan = self.agent.process(dict(self.base, id="P", type="propose",
            priority="risk_review", care_decision_id="C", at=at(1)))["plan"]

    def step(self, kind, day=2, auth=False, **kw):
        e = dict(self.base, id=kind+str(day), type=kind, at=at(day), **kw)
        if auth:
            e["reviewer_id"] = "N"
        result = self.agent.process(e, plan=self.plan, authorized_reviewer=auth)
        self.plan = result["plan"]
        return result

    def schedule(self):
        self.step("approve", auth=True, due=at(4))
        self.step("schedule", auth=True)

    def test_policy(self):
        for x in (0, -1, 101, float("nan"), True):
            with self.assertRaises(ValueError):
                Policy("test", {"A":1}, 0, 1, x, None)
        self.assertEqual(self.plan["proposed_due"][:10], at(4)[:10])

    def test_permission(self):
        for kind in ("reject","approve","schedule","cancel","reschedule","complete"):
            with self.assertRaises(PermissionError):
                self.step(kind, reviewer_id="spoof")

    def test_terminal(self):
        self.step("reject", auth=True)
        with self.assertRaises(ValueError):
            self.step("approve", auth=True, due=at(4))

    def test_due(self):
        with self.assertRaises(ValueError):
            self.step("approve", auth=True, due=at(1))

    def test_time(self):
        self.schedule()
        with self.assertRaises(ValueError):
            self.step("tick", 1)
        with self.assertRaises(ValueError):
            self.agent.process(dict(self.base,id="x",type="tick",at="2026-01-03"),plan=self.plan)

    def test_scope(self):
        for field in ("patient", "cohort", "plan_id"):
            with self.assertRaises(ValueError):
                self.agent.process(dict(self.base,id="x",type="tick",at=at(2)) |
                                   {field:"clinical"},plan=self.plan)

    def test_ticks(self):
        self.schedule()
        self.assertFalse(self.step("tick")["tasks"])
        a = self.step("tick",3)
        self.assertEqual(a["task_ids"],self.step("tick",4)["task_ids"])
        self.assertEqual(len(self.step("tick",5)["tasks"]),1)
        self.assertEqual([t["kind"] for t in self.step("tick",6)["tasks"]],
                         ["overdue","escalation"])
        self.step("reschedule",7,True,due=at(9))
        self.step("cancel",8,True)
        self.assertFalse(self.step("tick",10)["tasks"])

    def test_complete(self):
        self.schedule()
        with self.assertRaises(ValueError):
            self.step("complete",3,True)
        self.step("complete",3,True,completion_evidence_id="result")
        self.assertEqual(self.plan["state"],"completed")

    def test_lab(self):
        result = self.step("new_lab",evidence_id="L",previous_egfr=50,current_egfr=40)
        self.assertEqual(self.plan["last_metrics"]["egfr_decline_pct"],20)
        self.assertEqual(len(result["tasks"]),2)
        self.step("new_lab",3,evidence_id="L2")
        self.assertFalse(self.plan["last_metrics"])
        with self.assertRaises(ValueError):
            self.step("new_lab",4,evidence_id="L3",previous_egfr=30,current_egfr=float("inf"))

    def test_evidence(self):
        self.schedule()
        for i,(kind,task) in enumerate([("admission","escalation"),
                ("missing_evidence","information_request"),("missed_appointment","reminder")]):
            t = self.step(kind,day=3+i,evidence_id=str(i))["tasks"][0]
            self.assertTrue(t["requires_human_review"])
            self.assertEqual(t["kind"],task)

    def test_prediction(self):
        a = dict(self.base, at=at(1), endpoint="progression", model_version="test",
                 horizon_months=12, risk_12m=.125)
        b = dict(a, at=at(2), risk_12m=.25, evidence_id="E")
        def adapt(x):
            return prediction_event(a,x,plan_id="P",event_id="new")
        r = self.agent.process(adapt(b),plan=self.plan)
        self.assertEqual(r["plan"]["last_metrics"]["risk_change_pp"],12.5)
        self.assertEqual(r["tasks"][0]["kind"],"escalation")
        self.assertEqual(adapt(dict(b,risk_12m=None))["type"],"missing_evidence")
        for k in ("patient","cohort","model_version","endpoint","horizon_months"):
            with self.assertRaises(ValueError):
                adapt(b | {k:"other"})

    def test_retry(self):
        event = dict(self.base,id="x",type="tick",at=at(2))
        r = self.agent.process(event,plan=self.plan)
        prior = dict(event_json=r["event_json"],result=r)
        self.assertEqual(self.agent.process(event,prior_event=prior),r)
        with self.assertRaises(ValueError):
            self.agent.process(dict(event,at=at(3)),prior_event=prior)
        self.assertEqual(self.plan["last_at"][:10],at(1)[:10])

    def test_queue(self):
        self.schedule()
        other = dict(self.plan,id="Q",cohort="clinical")
        self.assertEqual(self.agent.queue([other,self.plan],"synthetic",{"risk_review":1}),[self.plan])

    def test_integration(self):
        score = dict(member_key="A",as_of="2026-01-01",synthetic_only=True,
                     eligibility="research_scored",risk_12m=.25,sudden_drop_review=False)
        visits = [dict(member_key="A",date=d,egfr=60,is_synthetic=1)
                  for d in ("2025-01-01","2025-07-01","2026-01-01")]
        evidence = dict(score,lmm_slope_year=0,shap=dict(member_key="A",
            predicted_risk=.25,reference_probability=.2,contributions={"f":.05}))
        s = clinical_reasoning(score,visits,evidence)
        nurse = dict(nurse_id="N",team_id="T",is_synthetic=1)
        q = prioritize([s],[dict(nurse,member_key="A")],
            [dict(nurse,work_date=score["as_of"],shift_minutes=60,already_booked_minutes=0)],score["as_of"])
        draft = dict(queue=q,summaries=[s])
        rows = [dict(member_key="A",plan_id="P",case_id="C",task_id="X",
            event_type=k,available_at=at(i)[:10],detail=d,**nurse)
            for i,(k,d) in enumerate([("review_requested",""),("approved",""),
            ("ordered","due 2026-01-07"),("followup","overdue")],2)]
        for r in rows:
            r["is_synthetic"]="1"
        rows[-1]["available_at"]=at(9)[:10]
        result = simulate(draft,rows,self.policy)
        self.assertEqual(len(result["escalations"]),1)
        self.assertEqual(result["plans"][0]["monitoring"][0]["summary"]["drivers"][0]["feature"],"f")
        rows[1]["event_type"]="modified"
        rows[2]["event_type"]="booked"
        self.assertEqual(simulate(draft,rows,self.policy)["plans"][0]["state"],"proposed")
        q["synthetic_only"]=False
        with self.assertRaises(ValueError):
            simulate(draft,rows,self.policy)
