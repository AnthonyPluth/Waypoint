import sqlalchemy as sa
from alembic import op

revision = '0060'
down_revision = '0059'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('ntfy_destinations',
    sa.Column('owner_sub', sa.Text(), nullable=False),
    sa.Column('server', sa.Text(), nullable=False),
    sa.Column('topic', sa.Text(), nullable=False),
    sa.Column('token', sa.Text(), nullable=True),
    sa.Column('details', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('problem', sa.Text(), nullable=True),
    sa.Column('created', sa.Float(), nullable=False),
    sa.PrimaryKeyConstraint('owner_sub'),
    )


def downgrade() -> None:
    op.drop_table('ntfy_destinations')
