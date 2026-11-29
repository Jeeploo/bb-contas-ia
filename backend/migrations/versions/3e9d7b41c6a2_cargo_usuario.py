"""Adiciona o cargo exibido sem alterar a função operacional."""
from alembic import op
import sqlalchemy as sa

revision = '3e9d7b41c6a2'
down_revision = 'a94c807e10d3'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('usuarios', sa.Column('cargo', sa.String(), nullable=True))


def downgrade():
    op.drop_column('usuarios', 'cargo')
