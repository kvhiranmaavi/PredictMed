"""Transaction helpers for minimized orchestration tracking records."""

from datetime import datetime, timezone
import logging
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db.models import AgentExecution, AuditEvent, OrchestrationRun

logger = logging.getLogger("predictmed.orchestration_persistence")


class OrchestrationPersistenceError(RuntimeError):
    """Persistence failed; callers must not report a successful run."""


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def safe_output_summary(component: str, output: dict | None) -> dict | None:
    """Keep operational counts/codes only; never persist patient values or prose."""
    if output is None:
        return None
    if component == "patient_data_analysis":
        return {
            "output_type": component,
            "available_field_count": len(output.get("available_fields", [])),
            "missing_field_count": len(output.get("missing_fields", [])),
            "inconsistent_issue_count": len(output.get("inconsistent_fields", [])),
            "observation_count": len(output.get("observations", [])),
        }
    if component == "ckd_risk_analysis":
        return {
            "output_type": component,
            "status": output.get("status"),
            "research_only": output.get("research_only") is True,
            "risk_persisted": False,
        }
    if component == "clinical_information_support":
        return {
            "output_type": component,
            "finding_codes": sorted({item.get("code") for item in output.get("findings", []) if item.get("code")}),
            "review_flags": sorted(set(output.get("review_flags", []))),
        }
    if component == "care_coordination":
        suggestions = output.get("suggestions", [])
        return {
            "output_type": component,
            "proposal_count": len(suggestions),
            "proposal_kinds": sorted({item.get("kind") for item in suggestions if item.get("kind")}),
            "completed_count": 0,
        }
    if component == "explanation_reporting":
        return {
            "output_type": component,
            "report_type": output.get("report_type"),
            "observed_item_count": len(output.get("observed_information", [])),
            "generated_summary_count": len(output.get("generated_summaries", [])),
            "missing_information_count": len(output.get("missing_information", [])),
            "feature_attribution_persisted": False,
        }
    raise OrchestrationPersistenceError("Unknown agent output type")


class OrchestrationPersistence:
    def __init__(self, session: Session) -> None:
        self.session = session

    def _flush(self) -> None:
        try:
            self.session.flush()
        except SQLAlchemyError as exc:
            self.session.rollback()
            raise OrchestrationPersistenceError("Orchestration persistence failed") from exc

    def _commit(self) -> None:
        try:
            self.session.commit()
        except SQLAlchemyError as exc:
            self.session.rollback()
            raise OrchestrationPersistenceError("Orchestration persistence failed") from exc

    def _audit(self, actor: str, run_id: str | None, event_type: str, outcome: str, metadata: dict) -> None:
        self.session.add(AuditEvent(
            event_id=str(uuid4()),
            actor=actor,
            run_id=run_id,
            event_type=event_type,
            event_at=utc_now(),
            event_metadata=metadata,
            outcome=outcome,
        ))

    def create_run(self, run_id: str, actor: str, components: list[str]) -> OrchestrationRun:
        now = utc_now()
        run = OrchestrationRun(
            run_id=run_id,
            requesting_user=actor,
            task_type="patient_analysis",
            status="running",
            requested_components=list(components),
            started_at=now,
            completed_at=None,
            duration_ms=None,
            error_summary=None,
            created_at=now,
            updated_at=now,
        )
        self.session.add(run)
        self._flush()  # audit_events.run_id references this new parent
        self._audit(actor, run_id, "run_started", "running", {
            "task_type": "patient_analysis",
            "requested_component_count": len(components),
        })
        self._commit()
        return run

    def start_execution(self, run_id: str, actor: str, component: str) -> str:
        now = utc_now()
        execution_id = str(uuid4())
        self.session.add(AgentExecution(
            execution_id=execution_id,
            run_id=run_id,
            component_name=component,
            status="running",
            started_at=now,
            completed_at=None,
            duration_ms=0,
            output_summary=None,
            error_summary=None,
        ))
        self._audit(actor, run_id, "agent_started", "running", {"component": component})
        self._commit()
        return execution_id

    def finish_execution(
        self,
        execution_id: str,
        run_id: str,
        actor: str,
        component: str,
        status: str,
        duration_ms: float,
        output: dict | None,
        reason: str | None,
    ) -> None:
        execution = self.session.get(AgentExecution, execution_id)
        if execution is None or execution.status != "running":
            raise OrchestrationPersistenceError("Agent execution state could not be updated")
        execution.status = status
        execution.completed_at = utc_now()
        execution.duration_ms = max(0, float(duration_ms))
        execution.output_summary = safe_output_summary(component, output)
        execution.error_summary = reason if status in {"failed", "skipped"} else None
        self._audit(actor, run_id, "agent_finished", status, {"component": component})
        self._commit()

    def finish_run(self, run_id: str, actor: str, status: str, duration_ms: float) -> None:
        run = self.session.get(OrchestrationRun, run_id)
        if run is None or run.status != "running":
            raise OrchestrationPersistenceError("Orchestration run state could not be updated")
        run.status = {"success": "completed", "partial": "partial", "failed": "failed"}[status]
        run.completed_at = utc_now()
        run.duration_ms = max(0, float(duration_ms))
        run.error_summary = "one_or_more_components_failed_or_skipped" if status != "success" else None
        run.updated_at = run.completed_at
        self._audit(actor, run_id, "run_finished", run.status, {"status": run.status})
        self._commit()

    def fail_run_after_persistence_error(self, run_id: str, actor: str) -> None:
        """Best-effort terminal state after a persistence failure; never masks the original error."""
        try:
            self.session.rollback()
            run = self.session.get(OrchestrationRun, run_id)
            if run is None:
                return
            now = utc_now()
            running = self.session.scalars(select(AgentExecution).where(
                AgentExecution.run_id == run_id,
                AgentExecution.status == "running",
            )).all()
            for execution in running:
                execution.status = "failed"
                execution.completed_at = now
                execution.error_summary = "persistence_failure"
            run.status = "failed"
            run.completed_at = now
            run.updated_at = now
            run.error_summary = "persistence_failure"
            if run.duration_ms is None:
                started_at = run.started_at
                if started_at.tzinfo is None:
                    started_at = started_at.replace(tzinfo=timezone.utc)
                run.duration_ms = max(0, (now - started_at).total_seconds() * 1000)
            self._audit(actor, run_id, "run_failed", "failed", {"reason": "persistence_failure"})
            self.session.commit()
        except Exception:
            logger.exception("Could not record orchestration persistence failure")
            self.session.rollback()

    @staticmethod
    def list_runs(session: Session, actor: str, role: str, offset: int, limit: int) -> list[OrchestrationRun]:
        query = select(OrchestrationRun)
        if role != "admin":
            query = query.where(OrchestrationRun.requesting_user == actor)
        return list(session.scalars(
            query.order_by(OrchestrationRun.created_at.desc(), OrchestrationRun.run_id)
            .offset(offset).limit(limit)
        ).all())

    @staticmethod
    def get_authorized_run(session: Session, run_id: str, actor: str, role: str) -> OrchestrationRun | None:
        run = session.get(OrchestrationRun, run_id)
        if run is None or (role != "admin" and run.requesting_user != actor):
            return None
        return run

    @staticmethod
    def list_executions(session: Session, run_id: str) -> list[AgentExecution]:
        return list(session.scalars(
            select(AgentExecution)
            .where(AgentExecution.run_id == run_id)
            .order_by(AgentExecution.started_at, AgentExecution.component_name)
        ).all())

    @staticmethod
    def list_audit_events(session: Session, run_id: str) -> list[AuditEvent]:
        return list(session.scalars(
            select(AuditEvent)
            .where(AuditEvent.run_id == run_id)
            .order_by(AuditEvent.event_at, AuditEvent.event_id)
        ).all())

