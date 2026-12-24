"""Compatibility alias: this module moved to ``arcatax.personal.txf_exporter``.

Existing imports (``from arcatax import txf_exporter``) keep working. The alias is the moved module object itself, so
attributes read or patched through this name are the real module's.
"""

import sys

from arcatax.personal import txf_exporter as _impl

sys.modules[__name__] = _impl
