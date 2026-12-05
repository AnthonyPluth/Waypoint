import sqlalchemy as sa
from alembic import op

revision = '0057'
down_revision = '0056'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('airport_lounges') as batch:
        batch.add_column(sa.Column('airside_groups', sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('airport_lounges') as batch:
        batch.drop_column('airside_groups')
