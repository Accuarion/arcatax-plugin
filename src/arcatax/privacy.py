"""Compatibility alias: this module moved to ``arcatax.core.privacy``.

Existing imports (``from arcatax import privacy``) keep working. The alias is the moved module object itself, so
attributes read or patched through this name are the real module's.
"""

import sys

from arcatax.core import privacy as _impl

sys.modules[__name__] = _impl
