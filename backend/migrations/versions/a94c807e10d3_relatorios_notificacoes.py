"""Hierarquia opcional dos prefixos e leitura individual de notificações."""
from alembic import op
import sqlalchemy as sa

revision = 'a94c807e10d3'
down_revision = 'f52a90b134cd'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('prefixos') as batch:
        for coluna in ('id_superintendencia', 'id_diretoria'):
            batch.add_column(sa.Column(coluna, sa.Integer(), nullable=True))
            batch.create_foreign_key(f'fk_prefixos_{coluna}', 'prefixos', [coluna], ['id_prefixo'])
    op.create_table('notificacoes_lidas',
        sa.Column('id_usuario', sa.Integer(), sa.ForeignKey('usuarios.id_usuario'), primary_key=True),
        sa.Column('id_prefixo', sa.Integer(), sa.ForeignKey('prefixos.id_prefixo'), primary_key=True),
        sa.Column('evento', sa.String(120), primary_key=True))


def downgrade():
    op.drop_table('notificacoes_lidas')
    with op.batch_alter_table('prefixos') as batch:
        for coluna in ('id_diretoria', 'id_superintendencia'):
            batch.drop_constraint(f'fk_prefixos_{coluna}', type_='foreignkey')
            batch.drop_column(coluna)
