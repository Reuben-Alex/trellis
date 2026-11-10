import os

import pytest
from helpers import FIXTURES

from trellis.gemini import GeminiLLM

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        not (os.environ.get("GOOGLE_CLOUD_PROJECT") and os.environ.get("TRELLIS_MODEL")),
        reason="needs GOOGLE_CLOUD_PROJECT and TRELLIS_MODEL",
    ),
]


def test_real_extraction_finds_requirements():
    drafts = GeminiLLM().extract_requirements(FIXTURES / "sow_initial.txt")
    assert len(drafts) >= 2
