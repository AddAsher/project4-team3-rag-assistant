import logging
import re

import pytest

from app import dependencies
from app.core.config import Impl, Settings, StartupError
from app.core.database import Database
from app.dependencies import IMPL_SETTINGS, active_stubs, build_components
from app.domain.types import Principal

# What each setting builds.
FIELDS = {
    "INGESTION_IMPL": ("ingestion", "extractor"),
    "CHUNKING_IMPL": ("chunker",),
    "EMBEDDING_IMPL": ("embeddings",),
    "VECTOR_STORE_IMPL": ("vector_store",),
    "RETRIEVAL_IMPL": ("retriever",),
    "POLICY_IMPL": ("policy",),
    "RAG_IMPL": ("rag",),
    "CONVERSATION_IMPL": ("conversations",),
    "P3_CLIENT_IMPL": ("p3",),
}


def test_every_impl_setting_has_an_owner() -> None:
    in_settings = {name.upper() for name in Settings.model_fields if name.endswith("_impl")}
    assert in_settings == set(IMPL_SETTINGS) == set(FIELDS)


def test_stubs_are_announced(
    settings: Settings, offline_database: Database, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING):
        build_components(settings, offline_database)
    [record] = caplog.records
    assert record.levelno == logging.WARNING
    assert all(name in record.getMessage() for name in IMPL_SETTINGS)


@pytest.mark.parametrize("env", ["staging", "production"])
def test_one_stub_is_enough_to_stop_production(
    settings: Settings, offline_database: Database, env: str
) -> None:
    changes = {name.lower(): Impl.REAL for name in IMPL_SETTINGS} | {"rag_impl": Impl.STUB}
    live = settings.model_copy(update={"app_env": type(settings.app_env)(env), **changes})
    assert active_stubs(live) == ["RAG_IMPL"]
    with pytest.raises(StartupError, match="RAG_IMPL"):
        build_components(live, offline_database)


@pytest.mark.parametrize(("name", "owner"), IMPL_SETTINGS.items())
def test_real_builds_an_object_or_names_the_owner(
    settings: Settings, offline_database: Database, name: str, owner: str
) -> None:
    """You don't need to change this test when you add your real class."""
    real = settings.model_copy(update={name.lower(): Impl.REAL})
    try:
        components = build_components(real, offline_database)
    except StartupError as error:
        assert re.search(rf"{name}=real.*{owner}", str(error))
    else:
        for field in FIELDS[name]:
            module = type(getattr(components, field)).__module__
            assert not module.startswith("app.stubs"), f"{name}=real still gives a stub"


def test_p3_can_be_replaced(
    settings: Settings, offline_database: Database, learner: Principal
) -> None:
    class FixedCourses:
        def enrolled_course_ids(self, principal: Principal) -> set[str]:
            return {"only-this-one"}

    components = build_components(settings, offline_database, p3=FixedCourses())
    access = components.policy.access_filter_for(learner, None)
    assert access.course_ids == {"only-this-one"}


def test_components_are_instrumented(
    settings: Settings, offline_database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    instrumented = object()
    monkeypatch.setattr(dependencies, "instrument_components", lambda components: instrumented)
    assert build_components(settings, offline_database) is instrumented
