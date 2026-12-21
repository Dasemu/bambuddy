"""Fork-only business module (costs, products, sales) for this Bambuddy fork.

Everything the fork adds lives under this package. Upstream code only calls the
two entry points below; see docs/fork.md for every upstream file the fork touches.
"""

from backend.app.business.install import business_startup, install_business_module

__all__ = ["business_startup", "install_business_module"]
