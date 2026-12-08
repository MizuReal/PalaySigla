"""Keep the suite independent of the developer's ``backend/.env``.

``Settings`` reads ``backend/.env`` by default, so local values leak into test
outcomes: a real ``ASSESS_MODEL_PATH`` makes the boot-failure test load the
actual detector instead of raising, and ``available_outputs`` would depend on
whether a variety artifact happens to be configured locally. Dropping the
dotenv source for the whole session leaves the code defaults plus whatever the
environment sets explicitly, so tests behave the same on every machine.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from app.core.config import Settings, get_settings


@pytest.fixture(scope="session", autouse=True)
def isolate_settings_from_dotenv() -> Iterator[None]:
    Settings.model_config["env_file"] = None
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
