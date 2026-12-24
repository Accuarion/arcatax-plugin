"""Compatibility alias: this module moved to ``arcatax.personal.mcp_server``.

Existing imports (``from arcatax import mcp_server``) and ``python -m arcatax.mcp_server`` keep working.
Claude Desktop configs written by ``arcatax-setup`` launch the server that way. The alias is
the moved module object itself, so attributes read or patched through this name are the real module's.
"""

import sys

from arcatax.personal import mcp_server as _impl

if __name__ == "__main__":
    _impl.main()
else:
    sys.modules[__name__] = _impl
