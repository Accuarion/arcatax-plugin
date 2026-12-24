"""Compatibility alias: this module moved to ``arcatax.core.pdf_filler``.

Existing imports (``from arcatax import pdf_filler``) and ``python -m arcatax.pdf_filler`` keep working. The alias is
the moved module object itself, so attributes read or patched through this name are the real module's.
"""

import sys

from arcatax.core import pdf_filler as _impl

if __name__ == "__main__":
    sys.exit(_impl.main())
else:
    sys.modules[__name__] = _impl
