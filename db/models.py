from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(6), server_default=func.now(6), nullable=False
    )

    submissions: Mapped[list["Submission"]] = relationship(back_populates="author")


class ProgrammingLanguage(Base):
    __tablename__ = "programming_languages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(64), nullable=False)

    submissions: Mapped[list["Submission"]] = relationship(back_populates="language")


class Submission(Base):
    __tablename__ = "submissions"
    __table_args__ = (
        Index("ix_submissions_lang_uploaded", "language_id", "uploaded_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    language_id: Mapped[int] = mapped_column(
        ForeignKey("programming_languages.id"), nullable=False
    )
    task_code: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    source_code: Mapped[str] = mapped_column(Text, nullable=False)
    uploaded_at: Mapped[datetime] = mapped_column(
        DateTime(6), server_default=func.now(6), nullable=False
    )

    author: Mapped["User"] = relationship(back_populates="submissions")
    language: Mapped["ProgrammingLanguage"] = relationship(back_populates="submissions")
    report: Mapped[Optional["PlagiarismReport"]] = relationship(
        back_populates="submission", uselist=False, cascade="all, delete-orphan"
    )


class PlagiarismReport(Base):
    __tablename__ = "plagiarism_reports"
    __table_args__ = (
        CheckConstraint(
            "status IN ('PENDING', 'COMPLETED', 'FAILED')",
            name="ck_report_status",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    submission_id: Mapped[int] = mapped_column(
        ForeignKey("submissions.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="PENDING")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(6), server_default=func.now(6), nullable=False
    )
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(6), nullable=True)

    submission: Mapped["Submission"] = relationship(back_populates="report")
    matches: Mapped[list["PlagiarismMatch"]] = relationship(
        back_populates="report", cascade="all, delete-orphan"
    )


class PlagiarismMatch(Base):
    __tablename__ = "plagiarism_matches"
    __table_args__ = (
        UniqueConstraint(
            "report_id",
            "matched_submission_id",
            "source_start_line",
            "matched_start_line",
            name="uq_match_fragment",
        ),
        CheckConstraint("source_end_line >= source_start_line", name="ck_src_lines"),
        CheckConstraint("matched_end_line >= matched_start_line", name="ck_match_lines"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    report_id: Mapped[int] = mapped_column(
        ForeignKey("plagiarism_reports.id", ondelete="CASCADE"), nullable=False
    )
    matched_submission_id: Mapped[int] = mapped_column(
        ForeignKey("submissions.id", ondelete="CASCADE"), nullable=False
    )
    source_start_line: Mapped[int] = mapped_column(Integer, nullable=False)
    source_end_line: Mapped[int] = mapped_column(Integer, nullable=False)
    matched_start_line: Mapped[int] = mapped_column(Integer, nullable=False)
    matched_end_line: Mapped[int] = mapped_column(Integer, nullable=False)
    similarity: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), nullable=False, default=Decimal("100.00")
    )

    report: Mapped["PlagiarismReport"] = relationship(back_populates="matches")
    matched_submission: Mapped["Submission"] = relationship(
        foreign_keys=[matched_submission_id]
    )