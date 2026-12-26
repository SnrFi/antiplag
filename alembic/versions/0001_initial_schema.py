from alembic import op
from sqlalchemy import text
from db.models import Base

revision = "0001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind=bind)

    op.execute(
        text(
            """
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
        )
    )


def downgrade() -> None:
    op.execute(text("DROP PROCEDURE IF EXISTS sp_get_candidate_submissions"))
    bind = op.get_bind()
    Base.metadata.drop_all(bind=bind)