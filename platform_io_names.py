"""Re-exports the input/window helpers of the current OS (macos_io or linux_io)."""
import sys

if sys.platform == "darwin":
    from macos_io import *  # noqa: F401,F403
else:
    from linux_io import *  # noqa: F401,F403
