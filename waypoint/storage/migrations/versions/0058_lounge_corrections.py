import sqlalchemy as sa
from alembic import op

revision = '0058'
down_revision = '0057'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('lounge_corrections',
    sa.Column('iata', sa.Text(), nullable=False),
    sa.Column('name_key', sa.Text(), nullable=False),
    sa.Column('terminal_key', sa.Text(), nullable=False),
    sa.Column('networks', sa.Text(), nullable=False),
    sa.PrimaryKeyConstraint('iata', 'name_key', 'terminal_key'),
    )


def downgrade() -> None:
    op.drop_table('lounge_corrections')
