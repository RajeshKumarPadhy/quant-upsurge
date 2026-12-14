"""Strategy registry. Add new strategies here; the engine looks them up by name."""
from .base import Context, Leg, Strategy
from .nf_ce_01 import NfCe01
from .nf_ce_06 import NfCe06
from .nf_ce_12 import NfCe12
from .nf_pe_02 import NfPe02
from .sx_ce_01 import SxCe01

REGISTRY: dict[str, type[Strategy]] = {cls.name: cls for cls in (NfCe06, NfCe12, NfCe01, NfPe02, SxCe01)}

__all__ = ["Context", "Leg", "Strategy", "REGISTRY"]
