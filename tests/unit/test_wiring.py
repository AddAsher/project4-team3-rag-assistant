import logging

import pytest

from app.core.config import Impl, Settings, StartupError
from app.dependencies import IMPL_SETTINGS, active_stubs, build_components


def test_every_impl_setting_has_an_owner() -> None:
    in_settings = {name.upper() for name in Settings.model_fields if name.endswith("_impl")}
    assert in_settings == set(IMPL_SETTINGS)


def test_stubs_are_announced(settings: Settings, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING):
        build_components(settings)
    [record] = caplog.records
    assert record.levelno == logging.WARNING
    assert all(name in record.getMessage() for name in IMPL_SETTINGS)


@pytest.mark.parametrize("env", ["staging", "production"])
def test_one_stub_is_enough_to_stop_production(settings: Settings, env: str) -> None:
    changes = {name.lower(): Impl.REAL for name in IMPL_SETTINGS} | {"rag_impl": Impl.STUB}
    live = settings.model_copy(update={"app_env": type(settings.app_env)(env), **changes})
    assert active_stubs(live) == ["RAG_IMPL"]
    with pytest.raises(StartupError, match="RAG_IMPL"):
        build_components(live)


@pytest.mark.parametrize(("name", "owner"), IMPL_SETTINGS.items())
def test_real_without_an_implementation_fails(settings: Settings, name: str, owner: str) -> None:
    """When you add your real class, remove your setting from this test."""
    with pytest.raises(StartupError, match=rf"{name}=real.*{owner}"):
        build_components(settings.model_copy(update={name.lower(): Impl.REAL}))
