"""ORM models. Importing this package registers every table on `Base.metadata`."""
from alan.models.alan import *  # noqa: F401,F403
from alan.models.alan import __all__ as _alan_all
from alan.models.platform import *  # noqa: F401,F403
from alan.models.platform import __all__ as _platform_all

__all__ = [*_alan_all, *_platform_all]
# Alan Tech tables live in alan.tech.models (registered by init_db; importing
# them here would be circular because they use alan.models._common).
