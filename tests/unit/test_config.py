"""Settings: defaults, RAG constants, overrides, fail-closed validation (T-01, AC-1..8, AC-12)."""

from collections.abc import Mapping
from pathlib import Path

import pytest
from pydantic import ValidationError

from esco_hr_agent.config import ConfigError, RagConstants, Settings
from esco_hr_agent.domain import MAX_CANDIDATES

LLM_DIGEST = "68ceab7e468a31c988b44d5a4984a0e21f58c4f7158c6ce29c1804babac38df7"


def test_empty_environment_builds_with_documented_defaults() -> None:
    settings = Settings.from_env({})

    assert settings.llm_backend == "mock"
    assert settings.app_mode == "demo"
    assert settings.hw_profile == "default"
    assert settings.embedder_precision == "fp32"


@pytest.mark.parametrize(
    ("field", "expected"),
    [
        ("llm_model", "gemma3:4b-it-q4_K_M"),
        ("llm_digest", LLM_DIGEST),
        ("temperature", 0),
        ("seed", 42),
        ("num_ctx", 4096),
        ("num_thread", 4),
        ("ollama_num_parallel", 1),
        ("llama_arg_cache_ram", 0),
        ("max_message_chars", 3000),
        ("max_cv_chars", 6000),
        ("max_cvs", 5),
        ("recursion_limit", 25),
        ("session_ttl_hours", 24),
        ("prefill_tokens_per_s", 36),
        ("decode_tokens_per_s", 8.8),
    ],
)
def test_design_values_are_the_defaults(field: str, expected: object) -> None:
    assert getattr(Settings.from_env({}), field) == expected


def test_rag_constants_match_design_table() -> None:
    rag = Settings.from_env({}).rag

    assert isinstance(rag, RagConstants)
    occupation = rag.occupation_fusion
    assert (occupation.bm25_hu, occupation.bm25_en, occupation.dense) == (0.1, 0.1, 1)
    skill = rag.skill_fusion
    assert (skill.bm25_hu, skill.bm25_en, skill.dense) == (0.5, 0.5, 1)
    assert rag.rrf_k == 20
    assert rag.list_depth == 100
    assert rag.tau_low_occupation == 0.856
    assert rag.tau_low_skill == 0.851
    assert rag.tau_low_skill_filtered == 0.835
    assert rag.max_attempts_occupation == 2
    assert rag.max_attempts_skill == 1
    assert rag.offered_candidates == 5


def test_settings_and_rag_constants_are_immutable() -> None:
    settings = Settings.from_env({})

    with pytest.raises(ValidationError):
        settings.seed = 1
    with pytest.raises(ValidationError):
        settings.rag.tau_low_occupation = 0.5
    with pytest.raises(ValidationError):
        settings.rag.occupation_fusion.dense = 2


def test_rag_constants_cannot_be_overridden_from_the_environment() -> None:
    settings = Settings.from_env({"RAG": "x", "TAU_LOW_OCCUPATION": "0.1", "RRF_K": "1"})

    assert settings.rag == RagConstants()


def test_unknown_environment_variables_are_ignored() -> None:
    assert Settings.from_env({"PATH": "/usr/bin", "HOME": "/root"}) == Settings.from_env({})


def test_places_and_switches_have_defaults() -> None:
    settings = Settings.from_env({})

    assert settings.ollama_url.startswith("http")
    assert settings.qdrant_url.startswith("http")
    # "localhost" costs 2 s per request on Windows (see the comment in the settings).
    assert "localhost" not in settings.qdrant_url + settings.ollama_url
    assert settings.data_dir == Path("./data")
    assert settings.state_dir == Path("./app-state")
    assert settings.extraction_cache == "on"
    assert settings.use_mmap is None


def test_places_and_switches_can_be_overridden_from_the_environment() -> None:
    settings = Settings.from_env(
        {
            "OLLAMA_URL": "http://ollama:11434",
            "QDRANT_URL": "http://qdrant:6333",
            "DATA_DIR": "/srv/data",
            "STATE_DIR": "/srv/state",
            "EXTRACTION_CACHE": "off",
            "USE_MMAP": "true",
            "NUM_CTX": "8192",
            "SEED": "7",
        }
    )

    assert settings.ollama_url == "http://ollama:11434"
    assert settings.qdrant_url == "http://qdrant:6333"
    assert settings.data_dir == Path("/srv/data")
    assert settings.state_dir == Path("/srv/state")
    assert settings.extraction_cache == "off"
    assert settings.use_mmap is True
    assert settings.num_ctx == 8192
    assert settings.seed == 7


@pytest.mark.parametrize("mode", ["test", "demo", "loadtest"])
def test_mock_backend_is_allowed_outside_normal_mode(mode: str) -> None:
    settings = Settings.from_env({"LLM_BACKEND": "mock", "APP_MODE": mode})

    assert settings.llm_backend == "mock"
    assert settings.app_mode == mode


def test_mock_backend_in_normal_mode_is_rejected() -> None:
    with pytest.raises(ConfigError, match="LLM_BACKEND"):
        Settings.from_env({"LLM_BACKEND": "mock", "APP_MODE": "normal"})


def test_default_backend_in_normal_mode_is_rejected() -> None:
    with pytest.raises(ConfigError, match="LLM_BACKEND"):
        Settings.from_env({"APP_MODE": "normal"})


def test_ollama_backend_in_normal_mode_is_allowed() -> None:
    settings = Settings.from_env({"LLM_BACKEND": "ollama", "APP_MODE": "normal"})

    assert settings.llm_backend == "ollama"


def test_low_profile_with_ollama_is_rejected() -> None:
    with pytest.raises(ConfigError, match="HW_PROFILE") as error:
        Settings.from_env({"HW_PROFILE": "low", "LLM_BACKEND": "ollama"})

    assert "LLM_BACKEND" in str(error.value)


def test_low_profile_with_the_default_mock_backend_is_allowed() -> None:
    assert Settings.from_env({"HW_PROFILE": "low"}).hw_profile == "low"


def test_high_profile_is_an_unsupported_profile() -> None:
    with pytest.raises(ConfigError, match="HW_PROFILE") as error:
        Settings.from_env({"HW_PROFILE": "high"})

    assert "nem támogatott profil" in str(error.value)


def test_qint8_embedder_is_rejected_without_silent_fallback() -> None:
    with pytest.raises(ConfigError, match="EMBEDDER_PRECISION") as error:
        Settings.from_env({"EMBEDDER_PRECISION": "qint8"})

    assert "qint8" in str(error.value)
    assert "fp32" in str(error.value)


def test_fp32_embedder_is_accepted() -> None:
    assert Settings.from_env({"EMBEDDER_PRECISION": "fp32"}).embedder_precision == "fp32"


@pytest.mark.parametrize(
    ("env", "variable"),
    [
        ({"NUM_CTX": "abc"}, "NUM_CTX"),
        ({"LLM_BACKEND": "x"}, "LLM_BACKEND"),
        ({"APP_MODE": "x"}, "APP_MODE"),
        ({"EXTRACTION_CACHE": "maybe"}, "EXTRACTION_CACHE"),
        ({"HW_PROFILE": "medium"}, "HW_PROFILE"),
        ({"USE_MMAP": "perhaps"}, "USE_MMAP"),
        ({"NUM_THREAD": "0"}, "NUM_THREAD"),
        ({"OLLAMA_URL": "ollama:11434"}, "OLLAMA_URL"),
        ({"LLM_DIGEST": "abc"}, "LLM_DIGEST"),
    ],
)
def test_bad_values_name_the_variable_and_the_value(env: Mapping[str, str], variable: str) -> None:
    with pytest.raises(ConfigError, match=variable) as error:
        Settings.from_env(env)

    assert next(iter(env.values())) in str(error.value)


def test_unknown_backend_message_lists_the_allowed_values() -> None:
    with pytest.raises(ConfigError) as error:
        Settings.from_env({"LLM_BACKEND": "x"})

    assert "ollama" in str(error.value)
    assert "mock" in str(error.value)


def test_all_bad_variables_are_reported_together() -> None:
    with pytest.raises(ConfigError) as error:
        Settings.from_env({"NUM_CTX": "abc", "APP_MODE": "x"})

    assert "NUM_CTX" in str(error.value)
    assert "APP_MODE" in str(error.value)


def test_config_error_is_not_a_validation_error() -> None:
    assert not issubclass(ConfigError, ValidationError)
    assert issubclass(ConfigError, Exception)


@pytest.mark.parametrize(
    ("variable", "value"),
    [
        ("TEMPERATURE", "inf"),
        ("TEMPERATURE", "nan"),
        ("PREFILL_TOKENS_PER_S", "inf"),
        ("DECODE_TOKENS_PER_S", "1e400"),
        ("LLM_MODEL", ""),
        ("LLM_MODEL", "  "),
        ("DATA_DIR", ""),
        ("NUM_CTX", ""),
        ("OLLAMA_URL", "http://"),
        ("QDRANT_URL", "http://:6333"),
    ],
)
def test_unusable_values_are_rejected(variable: str, value: str) -> None:
    with pytest.raises(ConfigError, match=variable):
        Settings.from_env({variable: value})


@pytest.mark.parametrize("url", ["ftp://user:titok@host", "http://user:titok@host:11434"])
def test_a_password_in_a_url_is_rejected_and_not_echoed(url: str) -> None:
    with pytest.raises(ConfigError, match="OLLAMA_URL") as error:
        Settings.from_env({"OLLAMA_URL": url})

    assert "titok" not in str(error.value)
    assert "host" in str(error.value)


def test_more_cvs_than_there_are_aliases_is_refused() -> None:
    """Not cut to five in silence: the candidates are named with the letters A to E."""
    assert Settings.from_env({"MAX_CVS": str(MAX_CANDIDATES)}).max_cvs == MAX_CANDIDATES
    with pytest.raises(ConfigError, match="MAX_CVS"):
        Settings.from_env({"MAX_CVS": str(MAX_CANDIDATES + 1)})
