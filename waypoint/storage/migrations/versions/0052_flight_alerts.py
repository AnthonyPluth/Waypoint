import sqlalchemy as sa
from alembic import op

revision = '0052'
down_revision = '0051'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('flight_status', sa.Column('arr_baggage', sa.Text(), nullable=True))
    op.add_column('flight_status', sa.Column('dep_check_in', sa.Text(), nullable=True))
    op.create_table('flight_alerts',
    sa.Column('flight_number', sa.Text(), nullable=False),
    sa.Column('date', sa.Text(), nullable=False),
    sa.Column('subscription_id', sa.Text(), nullable=True),
    sa.Column('subscribed_at', sa.Float(), nullable=True),
    sa.Column('ended_at', sa.Float(), nullable=True),
    sa.Column('seen', sa.Text(), nullable=True),
    sa.PrimaryKeyConstraint('flight_number', 'date'),
    )


def downgrade() -> None:
    op.drop_table('flight_alerts')
    with op.batch_alter_table('flight_status') as batch:
        batch.drop_column('dep_check_in')
        batch.drop_column('arr_baggage')
