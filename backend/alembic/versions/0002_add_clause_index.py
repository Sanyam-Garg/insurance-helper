"""Add clause_index to policy_clauses for deterministic document ordering

Revision ID: 0002_clause_index
Revises: 0001_initial
Create Date: 2026-12-11
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = "0002_clause_index"
down_revision: Union[str, None] = "0001_initial"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("policy_clauses", sa.Column("clause_index", sa.Integer(), nullable=True))
    op.create_index("idx_clauses_version_order", "policy_clauses", ["version_id", "clause_index"])


def downgrade() -> None:
    op.drop_index("idx_clauses_version_order", table_name="policy_clauses")
    op.drop_column("policy_clauses", "clause_index")
