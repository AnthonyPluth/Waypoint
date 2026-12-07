import sqlalchemy as sa
from alembic import op

revision = '0059'
down_revision = '0058'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('flight_arrivals',
    sa.Column('segment_id', sa.Integer(), autoincrement=False, nullable=False),
    sa.Column('flight_number', sa.Text(), nullable=False),
    sa.Column('date', sa.Text(), nullable=False),
    sa.Column('seen_at', sa.Float(), nullable=False),
    sa.PrimaryKeyConstraint('segment_id'),
    )


def downgrade() -> None:
    op.drop_table('flight_arrivals')
