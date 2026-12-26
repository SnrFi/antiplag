from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from decimal import Decimal
import os

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from db.models import Base
from db.repository import AntiplagiarismRepository, MatchFragmentInput

CREATE_PROCEDURE_SQL = """
CREATE PROCEDURE sp_get_candidate_submissions(IN p_target_submission_id INT)
BEGIN
    DECLARE v_lang_id INT;
    DECLARE v_uploaded_at DATETIME(6);

    SELECT language_id, uploaded_at
      INTO v_lang_id, v_uploaded_at
      FROM submissions
     WHERE id = p_target_submission_id
     LIMIT 1;

    IF v_lang_id IS NOT NULL THEN
        SELECT s.id
          FROM submissions s
         WHERE s.language_id = v_lang_id
           AND s.id <> p_target_submission_id
           AND (
               s.uploaded_at < v_uploaded_at
               OR (s.uploaded_at = v_uploaded_at AND s.id < p_target_submission_id)
           )
         ORDER BY s.uploaded_at ASC, s.id ASC;
    END IF;
END
"""


@pytest.fixture()
def repo():
    test_url = "mysql+pymysql://antiplag_user:antiplag_pass@127.0.0.1:3306/antiplag_test?charset=utf8mb4"

    engine = create_engine(test_url, future=True)

    raw_conn = engine.raw_connection()
    try:
        with raw_conn.cursor() as cursor:
            cursor.execute("DROP PROCEDURE IF EXISTS sp_get_candidate_submissions")
            cursor.execute("SET FOREIGN_KEY_CHECKS = 0")
            cursor.execute("DROP TABLE IF EXISTS plagiarism_matches")
            cursor.execute("DROP TABLE IF EXISTS plagiarism_reports")
            cursor.execute("DROP TABLE IF EXISTS submissions")
            cursor.execute("DROP TABLE IF EXISTS programming_languages")
            cursor.execute("DROP TABLE IF EXISTS users")
            cursor.execute("SET FOREIGN_KEY_CHECKS = 1")
        raw_conn.commit()
    finally:
        raw_conn.close()

    Base.metadata.create_all(bind=engine)

    raw_conn = engine.raw_connection()
    try:
        with raw_conn.cursor() as cursor:
            cursor.execute(CREATE_PROCEDURE_SQL)
        raw_conn.commit()
    finally:
        raw_conn.close()

    session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    repository = AntiplagiarismRepository(session_factory)
    repository.ensure_language("python", "Python")
    repository.ensure_language("cpp", "C++")
    return repository


def test_sql_injection_blocked_on_username_lookup(repo: AntiplagiarismRepository):
    user = repo.register_user("alice", "alice@example.com", "hash1")
    assert user.id > 0
    assert repo.get_user_by_username("' OR '1'='1") is None


def test_candidates_filtered_by_language_and_timestamp(repo: AntiplagiarismRepository):
    u1 = repo.register_user("student1", "s1@example.com", "h1")
    u2 = repo.register_user("student2", "s2@example.com", "h2")
    t0 = datetime(2026, 12, 1, 10, 0, 0)

    earlier_py = repo.create_submission(
        u1.id, "python", "sol1.py", "print(1)\n", uploaded_at=t0
    )
    earlier_cpp = repo.create_submission(
        u1.id,
        "cpp",
        "sol1.cpp",
        "int main(){return 0;}\n",
        uploaded_at=t0 + timedelta(seconds=1),
    )
    target_py = repo.create_submission(
        u2.id,
        "python",
        "sol2.py",
        "print(1)\n",
        uploaded_at=t0 + timedelta(seconds=2),
    )
    later_py = repo.create_submission(
        u1.id,
        "python",
        "sol3.py",
        "print(1)\n",
        uploaded_at=t0 + timedelta(seconds=3),
    )

    _ = (earlier_cpp, later_py)
    candidates = repo.get_candidate_submissions(target_py.id)
    assert [c.id for c in candidates] == [earlier_py.id]


def test_atomic_report_save_and_rollback(repo: AntiplagiarismRepository):
    u1 = repo.register_user("u1", "u1@example.com", "h1")
    u2 = repo.register_user("u2", "u2@example.com", "h2")
    s1 = repo.create_submission(u1.id, "python", "a.py", "x = 1\ny = 2\nz = 3\n")
    s2 = repo.create_submission(u2.id, "python", "b.py", "a = 1\nb = 2\nc = 3\n")

    report = repo.save_plagiarism_report_atomic(
        s2.id,
        [
            MatchFragmentInput(
                matched_submission_id=s1.id,
                source_start_line=1,
                source_end_line=3,
                matched_start_line=1,
                matched_end_line=3,
                similarity=Decimal("100.00"),
            )
        ],
    )
    assert report.status == "COMPLETED"

    with pytest.raises(Exception):
        repo.save_plagiarism_report_atomic(
            s2.id,
            [
                MatchFragmentInput(
                    matched_submission_id=999999,
                    source_start_line=1,
                    source_end_line=3,
                    matched_start_line=1,
                    matched_end_line=3,
                )
            ],
        )

    saved = repo.get_report_with_details(s2.id)
    assert saved is not None
    assert saved.status == "COMPLETED"
    assert len(saved.matches) == 1


def test_multithreaded_submission_creation(repo: AntiplagiarismRepository):
    user = repo.register_user("concurrent_user", "cu@example.com", "h")

    def worker(idx: int) -> int:
        sub = repo.create_submission(
            user.id, "python", f"file_{idx}.py", f"print({idx})\n"
        )
        return sub.id

    with ThreadPoolExecutor(max_workers=5) as pool:
        ids = list(pool.map(worker, range(10)))

    assert len(set(ids)) == 10