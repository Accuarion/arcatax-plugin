"""Compatibility alias: this module moved to ``arcatax.personal.filing_guide``.

Existing imports (``from arcatax import filing_guide``) keep working. The alias is the moved module object itself, so
attributes read or patched through this name are the real module's.
"""

import sys

from arcatax.personal import filing_guide as _impl

sys.modules[__name__] = _impl
