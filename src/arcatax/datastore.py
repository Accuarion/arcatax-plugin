"""Compatibility alias: this module moved to ``arcatax.core.datastore``.

Existing imports (``from arcatax import datastore``) keep working. The alias is the moved module object itself, so
attributes read or patched through this name are the real module's.
"""

import sys

from arcatax.core import datastore as _impl

sys.modules[__name__] = _impl
