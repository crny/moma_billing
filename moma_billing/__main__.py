"""包入口：默认启动 GUI，带参数时走 CLI。"""
from __future__ import annotations

import sys

if __name__ == "__main__":
    if len(sys.argv) > 1:
        from moma_billing.cli import main
        raise SystemExit(main())
    from moma_billing.gui.app import main as gui_main
    raise SystemExit(gui_main())
