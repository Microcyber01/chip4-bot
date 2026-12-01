"""Windows launcher (double-click / shortcut / autostart). The .pyw extension runs without a console window."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from chip4.__main__ import main  # noqa: E402

sys.exit(main())
