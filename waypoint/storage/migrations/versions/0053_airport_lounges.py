import sqlalchemy as sa
from alembic import op

revision = '0053'
down_revision = '0052'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('airport_lounges',
    sa.Column('iata', sa.Text(), nullable=False),
    sa.Column('fetched_at', sa.Float(), nullable=True),
    sa.Column('attempted_at', sa.Float(), nullable=True),
    sa.Column('failed', sa.Boolean(), server_default=sa.false(), nullable=False),
    sa.Column('sources', sa.Text(), nullable=False),
    sa.Column('lounges', sa.Text(), nullable=False),
    sa.PrimaryKeyConstraint('iata'),
    )


def downgrade() -> None:
    op.drop_table('airport_lounges')
