"""Suite-wide setup.

Tracing is forced off before any test module loads, so no test and no CI run sends data to Langfuse even
when `.env` holds keys (ADR 0045 decision 4; `load_dotenv` never overrides a variable already set).
Tests that check traces build their own client with an in-memory exporter (`tests/test_tracing.py`).
"""

import os

os.environ["LANGFUSE_TRACING_ENABLED"] = "false"
