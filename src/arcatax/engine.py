"""Compatibility alias: this module moved to ``arcatax.personal.engine``.

Existing imports (``from arcatax import engine``) keep working. The alias is the moved module object itself, so
attributes read or patched through this name are the real module's.
"""

import sys

from arcatax.personal import engine as _impl

sys.modules[__name__] = _impl
