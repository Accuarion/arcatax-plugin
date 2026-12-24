"""Compatibility alias: this module moved to ``arcatax.core.tool_schema``.

Existing imports (``from arcatax import tool_schema``) keep working. The alias is the moved module object itself, so
attributes read or patched through this name are the real module's.
"""

import sys

from arcatax.core import tool_schema as _impl

sys.modules[__name__] = _impl
