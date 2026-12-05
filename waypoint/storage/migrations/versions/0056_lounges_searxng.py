import sqlalchemy as sa
from alembic import op

revision = '0056'
down_revision = '0055'
branch_labels = None
depends_on = None


def upgrade() -> None:
    settings = sa.table('settings', sa.column('key', sa.Text()))
    op.execute(settings.delete().where(settings.c.key == 'lounges_web_key'))


def downgrade() -> None:
    pass
