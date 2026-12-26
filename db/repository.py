from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
import re
from sqlalchemy import delete, select
from sqlalchemy.orm import joinedload, sessionmaker

from db.models import (
    PlagiarismMatch,
    PlagiarismReport,
    ProgrammingLanguage,
    Submission,
    User,
)

DEFAULT_PYTHON_TEMPLATES = {
    'if __name__ == "__main__":',
    'main()',
    '[int(i) for i in int(input())]',
    'for i in range(x):',
    'for j in range(y):',
    'print(arr[x][y])',
}

PYTHON_KEYWORDS = {
    'False', 'None', 'True', 'and', 'as', 'assert', 'async', 'await',
    'break', 'class', 'continue', 'def', 'del', 'elif', 'else', 'except',
    'finally', 'for', 'from', 'global', 'if', 'import', 'in', 'is', 'lambda',
    'nonlocal', 'not', 'or', 'pass', 'raise', 'return', 'try', 'while', 'with',
    'yield', 'print', 'len', 'range', 'input', 'int', 'str', 'list', 'dict',
    'set', 'tuple', 'sys', 'stdin', 'stdout', '__main__',
}

_IDENT_RE = re.compile(r'\b[A-Za-z_]\w*\b')
_COMMENT_RE = re.compile(r'#.*$')


def _strip_comment(line: str) -> str:
    return _COMMENT_RE.sub('', line).strip()


def _is_template_line(line: str, language: str = 'python') -> bool:
    if language != 'python':
        return False
    return line.strip() in DEFAULT_PYTHON_TEMPLATES


def _normalize_line(line: str) -> str:
    line = _strip_comment(line)
    if not line:
        return ''
    def repl(match):
        name = match.group(0)
        return name if name in PYTHON_KEYWORDS else '_v'
    return _IDENT_RE.sub(repl, line)


def find_matching_fragments(
    source_code: str,
    candidate_code: str,
    language: str = 'python',
    min_len: int = 3,
) -> list[tuple[int, int, int, int]]:
    src_lines = source_code.splitlines()
    dst_lines = candidate_code.splitlines()

    src_norm, src_map = [], []
    for idx, raw in enumerate(src_lines, start=1):
        stripped = _strip_comment(raw)
        if not stripped or _is_template_line(stripped, language):
            continue
        norm = _normalize_line(stripped)
        if norm:
            src_norm.append(norm)
            src_map.append(idx)

    dst_norm, dst_map = [], []
    for idx, raw in enumerate(dst_lines, start=1):
        stripped = _strip_comment(raw)
        if not stripped or _is_template_line(stripped, language):
            continue
        norm = _normalize_line(stripped)
        if norm:
            dst_norm.append(norm)
            dst_map.append(idx)

    matches = []
    i = 0
    while i < len(src_norm):
        for j in range(len(dst_norm)):
            k = 0
            while (
                i + k < len(src_norm)
                and j + k < len(dst_norm)
                and src_norm[i + k] == dst_norm[j + k]
            ):
                k += 1
            if k >= min_len:
                matches.append((src_map[i], src_map[i + k - 1], dst_map[j], dst_map[j + k - 1]))
                i += k
                break
        else:
            i += 1
    return matches


@dataclass(frozen=True)
class MatchFragmentInput:
    matched_submission_id: int
    source_start_line: int
    source_end_line: int
    matched_start_line: int
    matched_end_line: int
    similarity: Decimal = Decimal("100.00")


class AntiplagiarismRepository:
    def __init__(self, session_factory: sessionmaker) -> None:
        self._session_factory = session_factory

    def ensure_language(self, code: str, name: str) -> ProgrammingLanguage:
        normalized_code = code.strip().lower()
        with self._session_factory() as session:
            with session.begin():
                lang = session.execute(
                    select(ProgrammingLanguage).where(
                        ProgrammingLanguage.code == normalized_code
                    )
                ).scalar_one_or_none()
                if lang is None:
                    lang = ProgrammingLanguage(code=normalized_code, name=name)
                    session.add(lang)
                    session.flush()
                return lang

    def register_user(self, username: str, email: str, password_hash: str) -> User:
        with self._session_factory() as session:
            with session.begin():
                user = User(
                    username=username.strip(),
                    email=email.strip().lower(),
                    password_hash=password_hash,
                )
                session.add(user)
                session.flush()
                return user

    def get_user_by_username(self, username: str) -> User | None:
        with self._session_factory() as session:
            stmt = select(User).where(User.username == username)
            return session.execute(stmt).scalar_one_or_none()

    def create_submission(
        self,
        user_id: int,
        language_code: str,
        filename: str,
        source_code: str,
        task_code: str | None = None,
        uploaded_at: datetime | None = None,
    ) -> Submission:
        lang_code = language_code.strip().lower()
        with self._session_factory() as session:
            with session.begin():
                lang = session.execute(
                    select(ProgrammingLanguage).where(
                        ProgrammingLanguage.code == lang_code
                    )
                ).scalar_one()

                submission = Submission(
                    user_id=user_id,
                    language_id=lang.id,
                    task_code=task_code,
                    filename=filename,
                    source_code=source_code,
                    uploaded_at=uploaded_at or datetime.now(timezone.utc).replace(tzinfo=None),
                )
                session.add(submission)
                session.flush()
                return submission

    def delete_submission(self, submission_id: int) -> bool:
        with self._session_factory() as session:
            with session.begin():
                sub = session.get(Submission, submission_id)
                if sub is None:
                    return False

                session.execute(
                    delete(PlagiarismMatch).where(
                        PlagiarismMatch.matched_submission_id == submission_id
                    )
                )

                report = session.execute(
                    select(PlagiarismReport).where(
                        PlagiarismReport.submission_id == submission_id
                    )
                ).scalar_one_or_none()
                if report is not None:
                    session.execute(
                        delete(PlagiarismMatch).where(
                            PlagiarismMatch.report_id == report.id
                        )
                    )
                    session.delete(report)

                session.delete(sub)
                session.flush()
                return True

    def get_submission(self, submission_id: int) -> Submission | None:
        with self._session_factory() as session:
            stmt = (
                select(Submission)
                .options(
                    joinedload(Submission.language),
                    joinedload(Submission.author),
                )
                .where(Submission.id == submission_id)
            )
            return session.execute(stmt).scalar_one_or_none()

    def get_candidate_submissions(self, target_submission_id: int) -> list[Submission]:
        with self._session_factory() as session:
            raw_conn = session.connection().connection
            with raw_conn.cursor() as cursor:
                cursor.callproc("sp_get_candidate_submissions", (target_submission_id,))
                rows = cursor.fetchall()

            candidate_ids = [row[0] for row in rows]
            if not candidate_ids:
                return []

            stmt = (
                select(Submission)
                .options(
                    joinedload(Submission.language),
                    joinedload(Submission.author),
                )
                .where(Submission.id.in_(candidate_ids))
                .order_by(Submission.uploaded_at.asc(), Submission.id.asc())
            )
            return list(session.execute(stmt).scalars().all())

    def save_plagiarism_report_atomic(
        self,
        submission_id: int,
        fragments: list[MatchFragmentInput],
    ) -> PlagiarismReport:
        valid_fragments = [
            f for f in fragments
            if (f.source_end_line - f.source_start_line + 1) >= 3
            and (f.matched_end_line - f.matched_start_line + 1) >= 3
        ]

        with self._session_factory() as session:
            with session.begin():
                report = session.execute(
                    select(PlagiarismReport).where(
                        PlagiarismReport.submission_id == submission_id
                    )
                ).scalar_one_or_none()

                if report is None:
                    report = PlagiarismReport(
                        submission_id=submission_id,
                        status="PENDING",
                    )
                    session.add(report)
                    session.flush()
                else:
                    session.execute(
                        delete(PlagiarismMatch).where(
                            PlagiarismMatch.report_id == report.id
                        )
                    )

                for frag in valid_fragments:
                    session.add(
                        PlagiarismMatch(
                            report_id=report.id,
                            matched_submission_id=frag.matched_submission_id,
                            source_start_line=frag.source_start_line,
                            source_end_line=frag.source_end_line,
                            matched_start_line=frag.matched_start_line,
                            matched_end_line=frag.matched_end_line,
                            similarity=frag.similarity,
                        )
                    )

                report.status = "COMPLETED"
                report.completed_at = datetime.now(timezone.utc).replace(tzinfo=None)
                session.flush()
                return report

    def analyze_submission(self, submission_id: int) -> PlagiarismReport:
        with self._session_factory() as session:
            target = session.execute(
                select(Submission)
                .options(joinedload(Submission.language))
                .where(Submission.id == submission_id)
            ).scalar_one_or_none()
            if target is None:
                raise ValueError(f"Submission {submission_id} not found")
            language_code = target.language.code
            target_code = target.source_code

        candidates = self.get_candidate_submissions(submission_id)

        fragments: list[MatchFragmentInput] = []
        for cand in candidates:
            matches = find_matching_fragments(
                target_code,
                cand.source_code,
                language=language_code,
                min_len=3,
            )
            for (src_start, src_end, dst_start, dst_end) in matches:
                fragments.append(
                    MatchFragmentInput(
                        matched_submission_id=cand.id,
                        source_start_line=src_start,
                        source_end_line=src_end,
                        matched_start_line=dst_start,
                        matched_end_line=dst_end,
                        similarity=Decimal("100.00"),
                    )
                )

        return self.save_plagiarism_report_atomic(submission_id, fragments)

    def get_report_with_details(self, submission_id: int) -> PlagiarismReport | None:
        with self._session_factory() as session:
            stmt = (
                select(PlagiarismReport)
                .options(
                    joinedload(PlagiarismReport.submission).joinedload(
                        Submission.language
                    ),
                    joinedload(PlagiarismReport.matches)
                    .joinedload(PlagiarismMatch.matched_submission)
                    .joinedload(Submission.author),
                )
                .where(PlagiarismReport.submission_id == submission_id)
            )
            return session.execute(stmt).unique().scalar_one_or_none()