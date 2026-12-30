"""Agent governance profiles: what an AI agent may do in each industry, derived from the catalog.

A profile is a design scope, like an industry profile. It says how conservative an agent
built for that industry should be, given the authorities and candidate CFR parts the
catalog names. It establishes no legal obligation, states no applicability, and is not a
compliance determination: nothing here says a provision applies to a company.
"""
from .profiles import GENERATOR_VERSION, build, build_all, write  # noqa: F401
from .decide import POLICY_ID, decide  # noqa: F401
