from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from .schemas import LeadInput, LeadStatus, Qualification, ScoreResult


def iso_now() -> str:
    return datetime.now(timezone.utc).isoformat()


VALID_TRANSITIONS: dict[LeadStatus, set[LeadStatus]] = {
    LeadStatus.NEW: {LeadStatus.QUALIFYING, LeadStatus.HANDED_OVER, LeadStatus.OPTED_OUT, LeadStatus.CLOSED},
    LeadStatus.QUALIFYING: {LeadStatus.SCORED, LeadStatus.HANDED_OVER, LeadStatus.OPTED_OUT, LeadStatus.CLOSED},
    LeadStatus.SCORED: {
        LeadStatus.QUALIFYING,
        LeadStatus.FOLLOW_UP_SENT,
        LeadStatus.HANDED_OVER,
        LeadStatus.NURTURED,
        LeadStatus.OPTED_OUT,
        LeadStatus.CLOSED,
    },
    LeadStatus.FOLLOW_UP_SENT: {
        LeadStatus.QUALIFYING,
        LeadStatus.HANDED_OVER,
        LeadStatus.NURTURED,
        LeadStatus.OPTED_OUT,
        LeadStatus.CLOSED,
    },
    LeadStatus.HANDED_OVER: {LeadStatus.QUALIFYING, LeadStatus.OPTED_OUT, LeadStatus.CLOSED},
    LeadStatus.NURTURED: {LeadStatus.QUALIFYING, LeadStatus.HANDED_OVER, LeadStatus.OPTED_OUT, LeadStatus.CLOSED},
    LeadStatus.OPTED_OUT: set(),
    LeadStatus.CLOSED: set(),
}


class StatusTransitionError(ValueError):
    pass


def payload_hash(payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def normalise_phone(phone: str | None) -> str | None:
    if not phone:
        return None
    digits = re.sub(r"\D", "", phone)
    return digits if len(digits) >= 7 else None


def dedupe_key_for(lead: LeadInput) -> str:
    if lead.email:
        return f"email:{lead.email.strip().lower()}"
    phone = normalise_phone(lead.phone)
    if phone:
        return f"phone:{phone}"
    if lead.username:
        return f"username:{lead.username.strip().lower()}"
    if lead.external_user_id:
        return f"{lead.source.value}:{lead.external_user_id}"
    basis = f"{lead.name or ''}|{lead.message}".lower()
    return "anonymous:" + hashlib.sha256(basis.encode()).hexdigest()[:20]


class CRM:
    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.init_db()

    def close(self) -> None:
        self.conn.close()

    def _execute(self, sql: str, params: tuple[Any, ...] = ()) -> sqlite3.Cursor:
        last_error: sqlite3.Error | None = None
        for attempt in range(3):
            try:
                with self._lock:
                    cursor = self.conn.execute(sql, params)
                    self.conn.commit()
                    return cursor
            except sqlite3.OperationalError as exc:
                last_error = exc
                if "locked" not in str(exc).lower() or attempt == 2:
                    raise
                time.sleep(0.1 * (attempt + 1))
        raise last_error or sqlite3.OperationalError("unknown sqlite error")

    def init_db(self) -> None:
        schema = """
        CREATE TABLE IF NOT EXISTS leads (
            id TEXT PRIMARY KEY,
            dedupe_key TEXT NOT NULL UNIQUE,
            source TEXT NOT NULL,
            external_user_id TEXT,
            username TEXT,
            name TEXT,
            email TEXT,
            phone TEXT,
            company TEXT,
            location TEXT,
            message TEXT NOT NULL,
            page_url TEXT,
            metadata_json TEXT NOT NULL DEFAULT '{}',
            raw_payload_json TEXT NOT NULL,
            qualification_json TEXT,
            score TEXT,
            score_reason TEXT,
            confidence REAL,
            status TEXT NOT NULL,
            owner TEXT NOT NULL DEFAULT 'automation',
            opted_out INTEGER NOT NULL DEFAULT 0,
            automated_message_count INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_leads_email ON leads(email);
        CREATE INDEX IF NOT EXISTS idx_leads_phone ON leads(phone);
        CREATE INDEX IF NOT EXISTS idx_leads_status ON leads(status);

        CREATE TABLE IF NOT EXISTS webhook_events (
            event_id TEXT NOT NULL,
            source TEXT NOT NULL,
            payload_hash TEXT NOT NULL,
            lead_id TEXT,
            status TEXT NOT NULL,
            first_seen_at TEXT NOT NULL,
            processed_at TEXT,
            error TEXT,
            PRIMARY KEY (source, event_id)
        );

        CREATE TABLE IF NOT EXISTS activities (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            lead_id TEXT NOT NULL,
            event_type TEXT NOT NULL,
            details_json TEXT NOT NULL,
            model TEXT,
            prompt_version TEXT,
            created_at TEXT NOT NULL,
            FOREIGN KEY (lead_id) REFERENCES leads(id)
        );
        CREATE INDEX IF NOT EXISTS idx_activities_lead ON activities(lead_id);

        CREATE TABLE IF NOT EXISTS outbound_messages (
            id TEXT PRIMARY KEY,
            lead_id TEXT NOT NULL,
            template_key TEXT NOT NULL,
            recipient TEXT,
            subject TEXT,
            body TEXT NOT NULL,
            status TEXT NOT NULL,
            attempts INTEGER NOT NULL DEFAULT 0,
            error TEXT,
            created_at TEXT NOT NULL,
            sent_at TEXT,
            UNIQUE (lead_id, template_key),
            FOREIGN KEY (lead_id) REFERENCES leads(id)
        );

        CREATE TABLE IF NOT EXISTS handovers (
            id TEXT PRIMARY KEY,
            lead_id TEXT NOT NULL,
            reason TEXT NOT NULL,
            priority TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'open',
            created_at TEXT NOT NULL,
            UNIQUE (lead_id, reason),
            FOREIGN KEY (lead_id) REFERENCES leads(id)
        );

        CREATE TABLE IF NOT EXISTS error_queue (
            id TEXT PRIMARY KEY,
            lead_id TEXT,
            event_id TEXT,
            error_type TEXT NOT NULL,
            error_message TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'open',
            retry_count INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );
        """
        with self._lock:
            self.conn.executescript(schema)
            self.conn.commit()

    def begin_event(self, event_id: str, source: str, payload: dict[str, Any]) -> bool:
        """Register an event. Returns True if this is an idempotent replay."""
        now = iso_now()
        digest = payload_hash(payload)
        with self._lock:
            cursor = self.conn.execute(
                "INSERT OR IGNORE INTO webhook_events(event_id, source, payload_hash, status, first_seen_at) VALUES (?, ?, ?, 'processing', ?)",
                (event_id, source, digest, now),
            )
            self.conn.commit()
            if cursor.rowcount == 0:
                row = self.conn.execute(
                    "SELECT status, payload_hash FROM webhook_events WHERE source=? AND event_id=?",
                    (source, event_id),
                ).fetchone()
                return bool(row)
            return False

    def complete_event(self, event_id: str, source: str, lead_id: str, status: str = "processed", error: str | None = None) -> None:
        self._execute(
            "UPDATE webhook_events SET lead_id=?, status=?, processed_at=?, error=? WHERE source=? AND event_id=?",
            (lead_id, status, iso_now(), error, source, event_id),
        )

    def _merge_existing_lead(self, row: sqlite3.Row, lead: LeadInput) -> tuple[str, bool]:
        existing_id = row["id"]
        now = iso_now()
        merged = {
            "email": row["email"] or lead.email,
            "phone": row["phone"] or lead.phone,
            "name": row["name"] or lead.name,
            "company": row["company"] or lead.company,
            "location": row["location"] or lead.location,
            "username": row["username"] or lead.username,
            "external_user_id": row["external_user_id"] or lead.external_user_id,
        }
        self.conn.execute(
            """
            UPDATE leads SET email=?, phone=?, name=?, company=?, location=?, username=?,
                external_user_id=?, updated_at=? WHERE id=?
            """,
            (
                merged["email"], merged["phone"], merged["name"], merged["company"], merged["location"],
                merged["username"], merged["external_user_id"], now, existing_id,
            ),
        )
        self.conn.commit()
        return existing_id, True

    def _find_identity_match(self, lead: LeadInput) -> sqlite3.Row | None:
        """Find the same person across channels using strongest shared identifiers.

        Email and phone are checked independently of the row's primary dedupe key. This
        handles the common path where Instagram supplies only a phone/username and the
        later website form supplies both phone and email.
        """
        rows = self.conn.execute("SELECT * FROM leads").fetchall()
        email = (lead.email or "").lower()
        phone = normalise_phone(lead.phone)
        username = (lead.username or "").lower()
        external = lead.external_user_id
        for row in rows:
            if email and (row["email"] or "").lower() == email:
                return row
            if phone and normalise_phone(row["phone"]) == phone:
                return row
            if username and (row["username"] or "").lower() == username:
                return row
            if external and row["external_user_id"] == external and row["source"] == lead.source.value:
                return row
        return None

    def upsert_lead(self, lead: LeadInput) -> tuple[str, bool]:
        key = dedupe_key_for(lead)
        now = iso_now()
        lead_id = str(uuid4())
        values = (
            lead_id,
            key,
            lead.source.value,
            lead.external_user_id,
            lead.username,
            lead.name,
            lead.email,
            lead.phone,
            lead.company,
            lead.location,
            lead.message,
            lead.page_url,
            json.dumps(lead.metadata, default=str),
            json.dumps(lead.raw_payload, default=str),
            LeadStatus.NEW.value,
            "automation",
            now,
            now,
        )
        with self._lock:
            identity_match = self._find_identity_match(lead)
            if identity_match:
                return self._merge_existing_lead(identity_match, lead)
            try:
                self.conn.execute(
                    """
                    INSERT INTO leads(
                        id, dedupe_key, source, external_user_id, username, name, email, phone,
                        company, location, message, page_url, metadata_json, raw_payload_json,
                        status, owner, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    values,
                )
                self.conn.commit()
                return lead_id, False
            except sqlite3.IntegrityError:
                row = self.conn.execute("SELECT * FROM leads WHERE dedupe_key=?", (key,)).fetchone()
                if not row:
                    raise
                return self._merge_existing_lead(row, lead)

    def get_lead(self, lead_id: str) -> dict[str, Any] | None:
        row = self.conn.execute("SELECT * FROM leads WHERE id=?", (lead_id,)).fetchone()
        return dict(row) if row else None

    def list_leads(self) -> list[dict[str, Any]]:
        rows = self.conn.execute("SELECT * FROM leads ORDER BY created_at DESC").fetchall()
        return [dict(row) for row in rows]

    def set_status(self, lead_id: str, new_status: LeadStatus) -> None:
        with self._lock:
            row = self.conn.execute("SELECT status FROM leads WHERE id=?", (lead_id,)).fetchone()
            if not row:
                raise KeyError(f"lead not found: {lead_id}")
            current = LeadStatus(row["status"])
            if current == new_status:
                return
            allowed = VALID_TRANSITIONS[current]
            if new_status not in allowed:
                raise StatusTransitionError(f"invalid status transition: {current.value} -> {new_status.value}")
            self.conn.execute("UPDATE leads SET status=?, updated_at=? WHERE id=?", (new_status.value, iso_now(), lead_id))
            self.conn.commit()

    def force_status_for_terminal_event(self, lead_id: str, new_status: LeadStatus) -> None:
        """Used only for opt-out, where compliance takes precedence over sales-state flow."""
        self._execute(
            "UPDATE leads SET status=?, opted_out=?, updated_at=? WHERE id=?",
            (new_status.value, 1 if new_status is LeadStatus.OPTED_OUT else 0, iso_now(), lead_id),
        )

    def update_qualification(self, lead_id: str, qualification: Qualification) -> None:
        self._execute(
            "UPDATE leads SET qualification_json=?, updated_at=? WHERE id=?",
            (json.dumps(qualification.model_dump(mode="json"), default=str), iso_now(), lead_id),
        )

    def update_score(self, lead_id: str, score: ScoreResult) -> None:
        self._execute(
            "UPDATE leads SET score=?, score_reason=?, confidence=?, updated_at=? WHERE id=?",
            (score.score.value, score.reason, score.confidence, iso_now(), lead_id),
        )

    def update_owner(self, lead_id: str, owner: str) -> None:
        self._execute("UPDATE leads SET owner=?, updated_at=? WHERE id=?", (owner, iso_now(), lead_id))

    def add_activity(
        self,
        lead_id: str,
        event_type: str,
        details: dict[str, Any],
        model: str | None = None,
        prompt_version: str | None = None,
    ) -> None:
        self._execute(
            "INSERT INTO activities(lead_id, event_type, details_json, model, prompt_version, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (lead_id, event_type, json.dumps(details, default=str), model, prompt_version, iso_now()),
        )

    def activities_for(self, lead_id: str) -> list[dict[str, Any]]:
        rows = self.conn.execute("SELECT * FROM activities WHERE lead_id=? ORDER BY id", (lead_id,)).fetchall()
        return [dict(row) for row in rows]

    def record_outbound(
        self,
        lead_id: str,
        template_key: str,
        recipient: str | None,
        subject: str | None,
        body: str,
        status: str,
        attempts: int,
        error: str | None = None,
    ) -> tuple[str, bool]:
        message_id = str(uuid4())
        now = iso_now()
        with self._lock:
            cursor = self.conn.execute(
                """
                INSERT OR IGNORE INTO outbound_messages(
                    id, lead_id, template_key, recipient, subject, body, status, attempts, error, created_at, sent_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (message_id, lead_id, template_key, recipient, subject, body, status, attempts, error, now, now if status == "sent" else None),
            )
            if cursor.rowcount == 0:
                row = self.conn.execute(
                    "SELECT id FROM outbound_messages WHERE lead_id=? AND template_key=?",
                    (lead_id, template_key),
                ).fetchone()
                self.conn.commit()
                return row["id"], False
            if status == "sent":
                self.conn.execute(
                    "UPDATE leads SET automated_message_count=automated_message_count+1, updated_at=? WHERE id=?",
                    (now, lead_id),
                )
            self.conn.commit()
            return message_id, True

    def outbound_count(self, lead_id: str) -> int:
        row = self.conn.execute(
            "SELECT COUNT(*) AS count FROM outbound_messages WHERE lead_id=? AND status='sent'",
            (lead_id,),
        ).fetchone()
        return int(row["count"])

    def outbound_messages(self, lead_id: str | None = None) -> list[dict[str, Any]]:
        if lead_id:
            rows = self.conn.execute("SELECT * FROM outbound_messages WHERE lead_id=? ORDER BY created_at", (lead_id,)).fetchall()
        else:
            rows = self.conn.execute("SELECT * FROM outbound_messages ORDER BY created_at").fetchall()
        return [dict(row) for row in rows]

    def create_handover(self, lead_id: str, reason: str, priority: str = "normal") -> tuple[str, bool]:
        handover_id = str(uuid4())
        with self._lock:
            cursor = self.conn.execute(
                "INSERT OR IGNORE INTO handovers(id, lead_id, reason, priority, status, created_at) VALUES (?, ?, ?, ?, 'open', ?)",
                (handover_id, lead_id, reason, priority, iso_now()),
            )
            self.conn.commit()
            if cursor.rowcount == 0:
                row = self.conn.execute("SELECT id FROM handovers WHERE lead_id=? AND reason=?", (lead_id, reason)).fetchone()
                return row["id"], False
            return handover_id, True

    def list_handovers(self) -> list[dict[str, Any]]:
        rows = self.conn.execute("SELECT * FROM handovers ORDER BY created_at DESC").fetchall()
        return [dict(row) for row in rows]

    def queue_error(self, lead_id: str | None, event_id: str | None, error_type: str, error_message: str, payload: dict[str, Any]) -> str:
        error_id = str(uuid4())
        self._execute(
            "INSERT INTO error_queue(id, lead_id, event_id, error_type, error_message, payload_json, status, retry_count, created_at) VALUES (?, ?, ?, ?, ?, ?, 'open', 0, ?)",
            (error_id, lead_id, event_id, error_type, error_message, json.dumps(payload, default=str), iso_now()),
        )
        return error_id

    def list_errors(self) -> list[dict[str, Any]]:
        rows = self.conn.execute("SELECT * FROM error_queue ORDER BY created_at DESC").fetchall()
        return [dict(row) for row in rows]
