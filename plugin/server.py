"""Start an ArcaTax MCP server from the plugin folder: Form 1040, or with the argument `business`, Forms 1120-S and 1065.
`uv run` supplies the packages pinned in uv.lock."""

import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True                  # leave the plugin folder exactly as installed
sys.path.insert(0, str(HERE / "src"))
os.environ["CLAUDE_PLUGIN_ROOT"] = str(HERE)    # so tax data is never placed here: updates replace this folder

if sys.argv[1:] == ["business"]:
    from arcatax.business.mcp_server import main  # noqa: E402
else:
    from arcatax.personal.mcp_server import main  # noqa: E402

if __name__ == "__main__":
    main()
