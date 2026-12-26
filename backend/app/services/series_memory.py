"""Webtoon Studio series memory. Python 3.10+, standard library only.

Place under backend/app.
Use Memory("studio.sqlite3") for persistence. Use stable entity IDs.
Each subject/predicate pair has one value at a time. For multiple
relationships use distinct keys, e.g. ally:ren and ally:jin.
Episodes are reveal order. The optional end is exclusive.
Only call approve from a trusted human review action.
"""
import sqlite3


class Memory:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS series_fact(
            id INTEGER PRIMARY KEY,
            series TEXT NOT NULL, subject TEXT NOT NULL,
            predicate TEXT NOT NULL, object TEXT NOT NULL,
            start INTEGER NOT NULL CHECK(start >= 1),
            end INTEGER CHECK(end > start),
            origin TEXT NOT NULL CHECK(origin IN ('canon','inferred','adaptation')),
            source TEXT NOT NULL,
            reviewer TEXT
        );
        CREATE INDEX IF NOT EXISTS series_lookup
        ON series_fact(series, subject, predicate, start);
        CREATE TRIGGER IF NOT EXISTS series_no_overlap
        BEFORE UPDATE OF reviewer ON series_fact
        WHEN NEW.reviewer IS NOT NULL AND EXISTS (
            SELECT 1 FROM series_fact f WHERE f.id != NEW.id
            AND f.series=NEW.series AND f.subject=NEW.subject
            AND f.predicate=NEW.predicate AND f.reviewer IS NOT NULL
            AND (NEW.end IS NULL OR f.start < NEW.end)
            AND (f.end IS NULL OR NEW.start < f.end)
        ) BEGIN SELECT RAISE(ABORT,'Overlapping approved facts'); END;
        """)

    def propose(self, series, subject, predicate, obj, start, source,
                origin='canon', end=None):
        if not all(s.strip() for s in (series, subject, predicate, obj, source)):
            raise ValueError("Missing fact or source")
        if type(start) is not int or (end is not None and type(end) is not int):
            raise ValueError("Expected whole episode numbers")
        with self.db:
            return self.db.execute("""
                INSERT INTO series_fact
                (series,subject,predicate,object,start,end,origin,source)
                VALUES (?,?,?,?,?,?,?,?)""",
                (series, subject, predicate, obj, start, end, origin, source)).lastrowid

    def pending(self, series):
        return [dict(r) for r in self.db.execute(
            "SELECT * FROM series_fact WHERE series=? AND reviewer IS NULL ORDER BY id",
            (series,))]

    def approve(self, fact_id, reviewer, replaces=None):
        """Optionally close a specific previous open fact in the same transaction."""
        if not reviewer.strip():
            raise ValueError("Reviewer required")
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            new = self.db.execute(
                "SELECT * FROM series_fact WHERE id=? AND reviewer IS NULL",
                (fact_id,)).fetchone()
            if new is None:
                raise ValueError("Expected pending fact")
            if replaces is not None:
                changed = self.db.execute("""
                    UPDATE series_fact SET end=? WHERE id=? AND series=?
                    AND subject=? AND predicate=? AND reviewer IS NOT NULL
                    AND end IS NULL AND start < ?""",
                    (new['start'], replaces, new['series'], new['subject'],
                     new['predicate'], new['start']))
                if not changed.rowcount:
                    raise ValueError("Invalid previous fact")
            self.db.execute("UPDATE series_fact SET reviewer=? WHERE id=?",
                            (reviewer, fact_id))

    def snapshot(self, series, episode):
        """Production context excludes source notes and future end dates."""
        if type(episode) is not int or episode < 1:
            raise ValueError("Expected a positive episode number")
        return [dict(r) for r in self.db.execute("""
            SELECT subject,predicate,object,origin FROM series_fact
            WHERE series=? AND reviewer IS NOT NULL AND start<=?
            AND (end IS NULL OR end>?) ORDER BY subject,predicate""",
            (series, episode, episode))]
