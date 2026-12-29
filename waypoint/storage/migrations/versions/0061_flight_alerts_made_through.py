import sqlalchemy as sa
from alembic import op

revision = '0061'
down_revision = '0060'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('flight_alerts', sa.Column('made_through', sa.Text(), nullable=True))
    alerts = sa.table('flight_alerts', sa.column('subscription_id'), sa.column('made_through'))
    op.execute(alerts.update().where(alerts.c.subscription_id.is_not(None)).values(made_through='api.market'))


def downgrade() -> None:
    op.drop_column('flight_alerts', 'made_through')
