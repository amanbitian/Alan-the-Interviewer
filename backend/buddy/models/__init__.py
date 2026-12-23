"""ORM models. Importing this package registers every table on `Base.metadata`."""
from buddy.models.buddy import *  # noqa: F401,F403
from buddy.models.buddy import __all__ as _buddy_all
from buddy.models.platform import *  # noqa: F401,F403
from buddy.models.platform import __all__ as _platform_all

__all__ = [*_buddy_all, *_platform_all]
# Buddy Tech tables live in buddy.tech.models (registered by init_db; importing
# them here would be circular because they use buddy.models._common).
