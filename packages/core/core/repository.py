from __future__ import annotations

import logging
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import get_args

from pydantic import ValidationError

from core.accounts import normalize_portfolio_accounts
from core.contributions import migrate_legacy_deferrals
from core.defaults import DEFAULT_PLAN_NAME, default_plan
from core.models import Plan
from core.paths import default_db_path
from core.plan_names import copy_plan_name
from core.settings_repository import SettingsRepository
from core.streams import PersonId

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PlanSummary:
    id: int
    name: str


@dataclass(frozen=True)
class UnloadablePlan:
    id: int
    message: str


def _apply_legacy_deferral_migration(plan: Plan) -> Plan:
    if not any(
        job.annual_tax_deferred
        for person in plan.household.people
        for job in person.jobs
    ):
        return plan
    migrated = migrate_legacy_deferrals(plan)
    payload = migrated.model_dump()
    for person_key in get_args(PersonId):
        person = payload["household"].get(person_key)
        if person is None:
            continue
        for job in person["jobs"]:
            job["annual_tax_deferred"] = 0
    return Plan.model_validate(payload)


@dataclass
class PlanRepository:
    db_path: Path

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path or default_db_path()

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.db_path)

    def get_by_id(self, plan_id: int) -> Plan | None:
        loaded = self.load_plan(plan_id)
        if isinstance(loaded, Plan):
            return loaded
        return None

    def load_plan(self, plan_id: int) -> Plan | UnloadablePlan | None:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT data FROM plans WHERE id = ?", (plan_id,)
            ).fetchone()
        finally:
            conn.close()
        if row is None:
            return None
        try:
            migrated = _apply_legacy_deferral_migration(
                Plan.model_validate_json(row[0])
            )
            return normalize_portfolio_accounts(migrated)
        except ValidationError as exc:
            logger.warning(
                "Plan %s failed validation and cannot be loaded: %s", plan_id, exc
            )
            return UnloadablePlan(id=plan_id, message=str(exc))

    def save(self, plan_id: int, plan: Plan) -> None:
        payload = plan.model_dump_json()
        conn = self._connect()
        try:
            conn.execute(
                """
                UPDATE plans
                SET name = ?, data = ?, updated_at = datetime('now')
                WHERE id = ?
                """,
                (plan.name, payload, plan_id),
            )
            conn.commit()
        finally:
            conn.close()

    def list(self) -> list[PlanSummary]:
        conn = self._connect()
        try:
            rows = conn.execute("SELECT id, name FROM plans ORDER BY id").fetchall()
        finally:
            conn.close()
        return [PlanSummary(id=row[0], name=row[1]) for row in rows]

    def exists(self, plan_id: int) -> bool:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT 1 FROM plans WHERE id = ?", (plan_id,)
            ).fetchone()
        finally:
            conn.close()
        return row is not None

    def list_loadable(self) -> list[PlanSummary]:
        return [
            summary for summary in self.list() if self.get_by_id(summary.id) is not None
        ]

    def loadable_ids(self) -> set[int]:
        return {summary.id for summary in self.list_loadable()}

    def create(self, *, name: str) -> tuple[int, Plan]:
        plan = normalize_portfolio_accounts(
            default_plan().model_copy(update={"name": name})
        )
        return self._insert(plan), plan

    def duplicate(self, plan_id: int) -> tuple[int, Plan]:
        source = self.get_by_id(plan_id)
        if source is None:
            raise ValueError(f"Plan {plan_id} does not exist")
        existing_names = [summary.name for summary in self.list()]
        copy_name = copy_plan_name(original_name=source.name, existing=existing_names)
        duplicated = source.model_copy(deep=True, update={"name": copy_name})
        return self._insert(duplicated), duplicated

    def rename(self, plan_id: int, *, name: str) -> Plan:
        stripped_name = name.strip()
        if not stripped_name:
            raise ValueError("name must be non-empty")
        plan = self.get_by_id(plan_id)
        if plan is None:
            raise ValueError(f"Plan {plan_id} does not exist")
        renamed = plan.model_copy(update={"name": stripped_name})
        self.save(plan_id, renamed)
        return renamed

    def delete(self, plan_id: int) -> None:
        if not self.exists(plan_id):
            raise ValueError(f"Plan {plan_id} does not exist")
        loadable = self.loadable_ids()
        if plan_id in loadable and len(loadable) <= 1:
            raise ValueError("cannot delete the last plan")
        conn = self._connect()
        try:
            conn.execute("DELETE FROM plans WHERE id = ?", (plan_id,))
            conn.commit()
        finally:
            conn.close()

    def _insert(self, plan: Plan) -> int:
        payload = plan.model_dump_json()
        conn = self._connect()
        try:
            cur = conn.execute(
                """
                INSERT INTO plans (name, data)
                VALUES (?, ?)
                """,
                (plan.name, payload),
            )
            conn.commit()
            plan_id = cur.lastrowid
            if plan_id is None:
                raise RuntimeError("INSERT into plans did not return a row id")
            return plan_id
        finally:
            conn.close()

    def ensure_bootstrap(
        self, *, settings_repo: SettingsRepository
    ) -> tuple[int, Plan]:
        summaries = self.list()
        if not summaries:
            plan_id, plan = self.create(name=DEFAULT_PLAN_NAME)
            settings = settings_repo.get()
            settings.default_plan_id = plan_id
            settings_repo.save(settings)
            return plan_id, plan

        settings = settings_repo.get()
        default_plan_id = settings.default_plan_id
        valid_ids = {summary.id for summary in summaries}
        preferred_ids: list[int] = []
        if default_plan_id is not None and default_plan_id in valid_ids:
            preferred_ids.append(default_plan_id)
        preferred_ids.extend(
            summary.id for summary in summaries if summary.id not in preferred_ids
        )

        for candidate_id in preferred_ids:
            plan = self.get_by_id(candidate_id)
            if plan is None:
                continue
            if settings.default_plan_id != candidate_id:
                settings.default_plan_id = candidate_id
                settings_repo.save(settings)
            return candidate_id, plan

        plan_id, plan = self.create(name=DEFAULT_PLAN_NAME)
        settings.default_plan_id = plan_id
        settings_repo.save(settings)
        return plan_id, plan

    def get_or_create_default(self) -> tuple[int, Plan]:
        return self.ensure_bootstrap(settings_repo=SettingsRepository(self.db_path))
