"""The compose files, read as YAML (T-28, AC-3..7, AC-10, AC-12, AC-15). No Docker is started."""

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

from esco_hr_agent.config import Settings

OLLAMA_IMAGE = (
    "ollama/ollama:0.40.21@sha256:8079c3b9ed3c128e1eb2f5f59157f5ad895b7050eb8a9fcd4c06f496b282c3fd"
)
QDRANT_IMAGE = "qdrant/qdrant:v1.20.3"
COMPOSE_FILES = ("compose.yaml", "compose.mock.yaml", "compose.dev.yaml")
LOOPBACK_PORT = re.compile(r"127\.0\.0\.1:\d+:\d+(/tcp)?")
SECRET_NAME = re.compile(r"PASSWORD|SECRET|TOKEN|API_KEY|CREDENTIAL|PRIVATE_KEY", re.IGNORECASE)
#: variables the containers read that are not `Settings` fields
EXTRA_VARIABLES = frozenset({"API_HOST", "API_PORT", "API_URL", "SAMPLE_CVS_DIR"})

Service = dict[str, Any]


def load(repo_root: Path, name: str) -> dict[str, Any]:
    document = yaml.safe_load((repo_root / name).read_text(encoding="utf-8"))
    assert isinstance(document, dict)
    return document


def services(repo_root: Path, name: str) -> dict[str, Service]:
    found = load(repo_root, name)["services"]
    assert isinstance(found, dict)
    return found


def environment(service: Service) -> dict[str, str]:
    """The `environment` of a service, whether it is written as a mapping or as a list."""
    raw = service.get("environment", {})
    if isinstance(raw, dict):
        return {str(key): str(value) for key, value in raw.items()}
    return dict(str(item).split("=", 1) for item in raw)


def port_entries(service: Service) -> list[str]:
    """Every `ports` entry as `host_ip:host:container`; a long-form entry is converted."""
    entries: list[str] = []
    for item in service.get("ports", []):
        if isinstance(item, dict):
            entries.append(f"{item.get('host_ip', '')}:{item['published']}:{item['target']}")
        else:
            entries.append(str(item))
    return entries


def depends_on(service: Service) -> dict[str, str]:
    """The dependencies of a service as `{name: condition}`."""
    raw = service.get("depends_on", {})
    if isinstance(raw, list):
        return {name: "service_started" for name in raw}
    return {name: spec["condition"] for name, spec in raw.items()}


def seconds(text: str) -> float:
    match = re.fullmatch(r"(\d+(?:\.\d+)?)(s|m)", text)
    assert match, text
    return float(match.group(1)) * (60 if match.group(2) == "m" else 1)


@pytest.fixture(scope="module")
def base(repo_root: Path) -> dict[str, Service]:
    return services(repo_root, "compose.yaml")


@pytest.fixture(scope="module")
def mock(repo_root: Path) -> dict[str, Service]:
    return services(repo_root, "compose.mock.yaml")


@pytest.fixture(scope="module")
def dev(repo_root: Path) -> dict[str, Service]:
    return services(repo_root, "compose.dev.yaml")


# AC-3


def test_services_of_the_base_file(base: dict[str, Service]) -> None:
    assert set(base) == {"ollama", "ollama-init", "qdrant", "ingest", "warm-cache", "api", "ui"}


def test_ollama_and_ollama_init_use_the_pinned_image(base: dict[str, Service]) -> None:
    assert base["ollama"]["image"] == OLLAMA_IMAGE
    assert base["ollama-init"]["image"] == OLLAMA_IMAGE


def test_qdrant_uses_the_pinned_tag(base: dict[str, Service], mock: dict[str, Service]) -> None:
    assert base["qdrant"]["image"] == QDRANT_IMAGE
    assert mock["qdrant"]["image"] == QDRANT_IMAGE


def test_named_volumes_are_exactly_the_three(repo_root: Path) -> None:
    volumes = load(repo_root, "compose.yaml")["volumes"]

    assert set(volumes) == {"ollama-models", "qdrant-data", "app-state"}


def test_no_image_uses_the_latest_tag_or_a_bare_name(repo_root: Path) -> None:
    for name in COMPOSE_FILES:
        for service in services(repo_root, name).values():
            image = service.get("image")
            if image is not None:
                assert ":" in image and not image.split("@")[0].endswith(":latest"), image


def test_our_services_are_built_from_the_right_dockerfile_targets(
    base: dict[str, Service], mock: dict[str, Service]
) -> None:
    for services_of_file in (base, mock):
        for name, target in (("ingest", "api"), ("api", "api"), ("ui", "ui")):
            build = services_of_file[name]["build"]
            assert build["target"] == target
            assert build["context"] == "."


def test_the_ollama_models_volume_is_the_models_folder_of_ollama(base: dict[str, Service]) -> None:
    assert "ollama-models:/root/.ollama" in base["ollama"]["volumes"]


def test_qdrant_storage_is_a_named_volume_in_both_files(
    base: dict[str, Service], mock: dict[str, Service]
) -> None:
    assert "qdrant-data:/qdrant/storage" in base["qdrant"]["volumes"]
    assert "qdrant-data:/qdrant/storage" in mock["qdrant"]["volumes"]


# AC-4


def test_ollama_environment_is_the_measured_reference(base: dict[str, Service]) -> None:
    env = environment(base["ollama"])

    assert env["OLLAMA_NUM_PARALLEL"] == "1"
    assert env["OLLAMA_KEEP_ALIVE"] == "-1"
    assert env["OLLAMA_MAX_LOADED_MODELS"] == "1"
    assert env["LLAMA_ARG_CACHE_RAM"] == "0"


def test_the_product_loads_the_model_with_mmap_by_default(base: dict[str, Service]) -> None:
    """T-50 AC-1, DESIGN 12.2 step 1 (STATUS Q167): every Ollama call of the product, the API's and
    the cache warm-up's, asks for `use_mmap: true`, so the weights stay in the reclaimable page
    cache; the variable can still be overridden for a measurement."""
    for name in ("api", "warm-cache"):
        assert environment(base[name])["USE_MMAP"] == "${USE_MMAP:-true}", name


def test_the_mock_file_sets_no_mmap_because_it_calls_no_model(mock: dict[str, Service]) -> None:
    """T-50 AC-3: the mock stack has no Ollama, so no service of it names the switch."""
    for name, service in mock.items():
        assert "USE_MMAP" not in environment(service), name


def test_review_the_load_test_override_names_the_three_settings_without_a_default(
    repo_root: Path,
) -> None:
    """STATUS Q146: a row of the load test sets the three settings it is about, and only those;
    a missing one stops `docker compose` (`:?`) instead of falling back to a default."""
    override = services(repo_root, "compose.loadtest.yaml")

    assert set(override) == {"api", "ollama"}
    api, ollama = environment(override["api"]), environment(override["ollama"])
    assert set(api) == {"EXTRACTION_CACHE", "USE_MMAP"}
    assert set(ollama) == {"LLAMA_ARG_CACHE_RAM"}
    for name, value in {**api, **ollama}.items():
        assert value.startswith("${" + name + ":?"), value
    assert set(override) <= set(services(repo_root, "compose.yaml"))


def test_ollama_does_not_set_the_thread_count(base: dict[str, Service]) -> None:
    assert "num_thread" not in {key.lower() for key in environment(base["ollama"])}


def test_the_model_is_not_part_of_the_repository_or_the_service(base: dict[str, Service]) -> None:
    for volume in base["ollama"]["volumes"]:
        assert not str(volume).startswith(("./", "/", ".."))


# AC-5 (negative)


@pytest.mark.parametrize("name", COMPOSE_FILES)
def test_every_published_port_is_bound_to_loopback(repo_root: Path, name: str) -> None:
    for service_name, service in services(repo_root, name).items():
        for entry in port_entries(service):
            assert LOOPBACK_PORT.fullmatch(entry), f"{name} {service_name}: {entry}"


def test_the_published_ports_of_the_base_file_are_the_two_of_the_product(
    base: dict[str, Service],
) -> None:
    published = {
        name: port_entries(service) for name, service in base.items() if "ports" in service
    }

    assert published == {"api": ["127.0.0.1:8000:8000"], "ui": ["127.0.0.1:8501:8501"]}


@pytest.mark.parametrize("name", ["compose.yaml", "compose.mock.yaml"])
def test_qdrant_and_ollama_have_no_published_port(repo_root: Path, name: str) -> None:
    for service_name, service in services(repo_root, name).items():
        if service_name in {"qdrant", "ollama", "ollama-init"}:
            assert "ports" not in service


def test_nothing_publishes_a_port_through_the_short_host_form(repo_root: Path) -> None:
    text = "".join((repo_root / name).read_text(encoding="utf-8") for name in COMPOSE_FILES)

    assert "0.0.0.0:" not in text
    assert not re.search(r"""^\s*-\s*["']?\d+:\d+""", text, re.MULTILINE)


# AC-6


def test_ingest_runs_once_in_the_setup_profile_without_a_cpu_limit(
    base: dict[str, Service],
) -> None:
    ingest = base["ingest"]

    assert ingest["profiles"] == ["setup"]
    assert ingest.get("restart", "no") == "no"
    for key in ("cpus", "cpu_count", "cpu_shares", "cpuset", "mem_limit", "deploy"):
        assert key not in ingest
    assert ingest["command"][-2:] == ["all", "--download-model"]


def test_ingest_reads_and_writes_the_data_folder_and_reaches_qdrant(
    base: dict[str, Service],
) -> None:
    ingest = base["ingest"]

    assert "./data:/app/data" in ingest["volumes"]
    assert environment(ingest)["QDRANT_URL"] == "http://qdrant:6333"
    assert depends_on(ingest) == {"qdrant": "service_healthy"}


def test_ollama_init_is_in_no_profile_and_runs_once_per_start(base: dict[str, Service]) -> None:
    init = base["ollama-init"]

    assert "profiles" not in init
    assert init.get("restart", "no") == "no"
    assert depends_on(init) == {"ollama": "service_healthy"}
    assert "./docker/ollama-init.sh:/docker/ollama-init.sh:ro" in init["volumes"]


def test_ollama_init_shares_the_model_and_digest_with_the_api(base: dict[str, Service]) -> None:
    init_env = environment(base["ollama-init"])
    api_env = environment(base["api"])

    assert init_env["LLM_MODEL"] == api_env["LLM_MODEL"]
    assert init_env["LLM_DIGEST"] == api_env["LLM_DIGEST"]
    assert init_env["OLLAMA_HOST"] == api_env["OLLAMA_URL"] == "http://ollama:11434"


def test_the_default_model_and_digest_are_the_pinned_ones(base: dict[str, Service]) -> None:
    defaults = Settings()

    for variable, expected in (
        ("LLM_MODEL", defaults.llm_model),
        ("LLM_DIGEST", defaults.llm_digest),
    ):
        value = environment(base["api"])[variable]
        assert re.fullmatch(r"\$\{" + variable + r":-([^}]+)\}", value), value
        assert value.endswith(f":-{expected}}}")


def test_api_starts_only_after_qdrant_is_healthy_and_the_model_check_passed(
    base: dict[str, Service],
) -> None:
    assert depends_on(base["api"]) == {
        "qdrant": "service_healthy",
        "ollama-init": "service_completed_successfully",
    }


def test_ui_waits_for_the_ready_endpoint_of_the_api(base: dict[str, Service]) -> None:
    assert depends_on(base["ui"]) == {"api": "service_healthy"}
    assert "/ready" in " ".join(base["api"]["healthcheck"]["test"])


def test_api_healthcheck_covers_the_first_start(base: dict[str, Service]) -> None:
    check = base["api"]["healthcheck"]

    # model file check about 11 s cold, warm-up up to 120 s (T-22)
    assert seconds(check["start_period"]) >= 150
    assert check["test"][0] == "CMD"
    assert "urllib" in " ".join(check["test"])
    assert "curl" not in " ".join(check["test"])


def test_api_gets_enough_time_to_stop(base: dict[str, Service], mock: dict[str, Service]) -> None:
    assert seconds(base["api"]["stop_grace_period"]) >= 15
    assert seconds(mock["api"]["stop_grace_period"]) >= 15


@pytest.mark.parametrize("name", ["compose.yaml", "compose.mock.yaml"])
def test_every_health_probe_works_in_a_thin_image(repo_root: Path, name: str) -> None:
    for service in services(repo_root, name).values():
        probe = " ".join(service.get("healthcheck", {}).get("test", []))
        assert "curl" not in probe
        assert "wget" not in probe


def test_qdrant_probe_opens_the_port_with_bash(base: dict[str, Service]) -> None:
    probe = base["qdrant"]["healthcheck"]["test"]

    assert probe[:2] == ["CMD", "bash"]
    assert "/dev/tcp/127.0.0.1/6333" in " ".join(probe)
    assert "/readyz" in " ".join(probe)


# AC-7


def test_api_gets_the_data_folder_read_only_and_the_state_folder_writable(
    base: dict[str, Service],
) -> None:
    api = base["api"]

    assert "./data:/app/data:ro" in api["volumes"]
    assert "app-state:/app/app-state" in api["volumes"]
    env = environment(api)
    assert env["DATA_DIR"] == "/app/data"
    assert env["STATE_DIR"] == "/app/app-state"


def test_ui_gets_the_sample_cvs_read_only_and_nothing_else(base: dict[str, Service]) -> None:
    ui = base["ui"]

    assert ui["volumes"] == ["./data/synthetic/cvs:/app/data/synthetic/cvs:ro"]
    assert environment(ui)["API_URL"] == "http://api:8000"


def networks_of(service: Service) -> set[str]:
    """The networks of a service, whether they are written as a list or as a mapping."""
    raw = service.get("networks", [])
    return set(raw if isinstance(raw, list) else dict(raw))


@pytest.mark.parametrize("name", ["compose.yaml", "compose.mock.yaml"])
def test_the_ui_reaches_only_the_api(repo_root: Path, name: str) -> None:
    """Review: the UI handles CV text; it has no route to Qdrant (no auth) or to Ollama."""
    found = services(repo_root, name)

    assert set(load(repo_root, name)["networks"]) == {"front", "back"}
    assert networks_of(found["ui"]) == {"front"}
    assert networks_of(found["api"]) == {"front", "back"}
    for other in set(found) - {"ui", "api"}:
        assert networks_of(found[other]) == {"back"}, other


def test_only_the_api_and_the_cache_warm_up_use_the_state_volume(base: dict[str, Service]) -> None:
    users = [
        name
        for name, service in base.items()
        if "app-state:/app/app-state" in service.get("volumes", [])
    ]

    assert sorted(users) == ["api", "warm-cache"]


def test_every_bind_mount_of_the_api_and_ui_is_read_only(
    base: dict[str, Service], mock: dict[str, Service]
) -> None:
    for services_of_file in (base, mock):
        for name in ("api", "ui"):
            for volume in services_of_file[name]["volumes"]:
                if str(volume).startswith("./"):
                    assert str(volume).endswith(":ro"), volume


# T-37, AC-11: the cache warm-up


def test_warm_cache_runs_once_in_the_setup_profile_after_ingest_and_the_model_check(
    base: dict[str, Service],
) -> None:
    warm = base["warm-cache"]

    assert warm["profiles"] == ["setup"]
    assert warm.get("restart", "no") == "no"
    assert depends_on(warm) == {
        "ingest": "service_completed_successfully",
        "ollama-init": "service_completed_successfully",
    }
    assert warm["command"] == ["python", "-m", "esco_hr_agent.extraction.cli", "warm-cache"]


def test_warm_cache_reads_the_data_folder_and_writes_the_state_volume(
    base: dict[str, Service],
) -> None:
    warm = base["warm-cache"]

    assert "./data:/app/data:ro" in warm["volumes"]
    assert "app-state:/app/app-state" in warm["volumes"]
    assert [v for v in warm["volumes"] if str(v).startswith("./")] == ["./data:/app/data:ro"]


def test_warm_cache_uses_the_same_model_state_folder_and_ollama_as_the_api(
    base: dict[str, Service],
) -> None:
    warm_env, api_env = environment(base["warm-cache"]), environment(base["api"])

    for variable in (
        "LLM_MODEL",
        "LLM_DIGEST",
        "LLM_BACKEND",
        "APP_MODE",
        "DATA_DIR",
        "STATE_DIR",
        "OLLAMA_URL",
        "USE_MMAP",
    ):
        assert warm_env[variable] == api_env[variable], variable
    assert warm_env["LLM_BACKEND"] == "ollama"


def test_warm_cache_is_built_from_the_api_target_with_the_same_hardening(
    base: dict[str, Service],
) -> None:
    warm = base["warm-cache"]

    assert warm["build"] == {"context": ".", "target": "api"}
    assert warm["cap_drop"] == ["ALL"]
    assert "no-new-privileges:true" in warm["security_opt"]
    assert "ports" not in warm
    assert networks_of(warm) == {"back"}


def test_the_mock_file_has_no_warm_cache(mock: dict[str, Service]) -> None:
    assert "warm-cache" not in mock


def test_every_variable_of_warm_cache_is_one_the_code_reads(base: dict[str, Service]) -> None:
    known = {field.upper() for field in Settings.model_fields} | EXTRA_VARIABLES

    assert set(environment(base["warm-cache"])) <= known


# Our services: environment names and hardening


@pytest.mark.parametrize("name", ["compose.yaml", "compose.mock.yaml"])
def test_every_variable_of_our_services_is_one_the_code_reads(repo_root: Path, name: str) -> None:
    known = {field.upper() for field in Settings.model_fields} | EXTRA_VARIABLES
    for service_name in ("ingest", "api", "ui"):
        env = environment(services(repo_root, name)[service_name])
        assert set(env) <= known, f"{name} {service_name}: {sorted(set(env) - known)}"


@pytest.mark.parametrize("name", COMPOSE_FILES)
def test_no_environment_value_is_empty(repo_root: Path, name: str) -> None:
    for service_name, service in services(repo_root, name).items():
        for variable, value in environment(service).items():
            assert value.strip(), f"{name} {service_name}: {variable}"


@pytest.mark.parametrize("name", ["compose.yaml", "compose.mock.yaml"])
def test_our_services_run_with_no_capabilities_and_no_new_privileges(
    repo_root: Path, name: str
) -> None:
    for service_name in ("ingest", "api", "ui"):
        service = services(repo_root, name)[service_name]
        assert service["cap_drop"] == ["ALL"]
        assert "no-new-privileges:true" in service["security_opt"]


def test_the_api_listens_on_all_interfaces_inside_the_container(base: dict[str, Service]) -> None:
    assert environment(base["api"])["API_HOST"] == "0.0.0.0"


def test_the_real_stack_runs_the_real_model_in_normal_mode(base: dict[str, Service]) -> None:
    env = environment(base["api"])

    assert env["LLM_BACKEND"] == "ollama"
    assert env["APP_MODE"] == "normal"
    assert env["QDRANT_URL"] == "http://qdrant:6333"


# AC-10


def test_mock_file_has_no_ollama_service(mock: dict[str, Service]) -> None:
    assert set(mock) == {"qdrant", "ingest", "api", "ui"}


def test_mock_api_is_mock_in_load_test_mode_and_independent_of_ollama(
    mock: dict[str, Service],
) -> None:
    api = mock["api"]
    env = environment(api)

    assert env["LLM_BACKEND"] == "mock"
    assert env["APP_MODE"] == "loadtest"
    assert "OLLAMA_URL" not in env
    assert depends_on(api) == {"qdrant": "service_healthy"}


def test_mock_file_still_has_the_real_search(mock: dict[str, Service]) -> None:
    assert depends_on(mock["ingest"]) == {"qdrant": "service_healthy"}
    assert mock["ingest"]["profiles"] == ["setup"]
    assert environment(mock["api"])["QDRANT_URL"] == "http://qdrant:6333"
    assert "./data:/app/data:ro" in mock["api"]["volumes"]
    assert "app-state:/app/app-state" in mock["api"]["volumes"]


def test_mock_ui_waits_for_the_api_and_shows_the_mock_badge_by_reading_it(
    mock: dict[str, Service],
) -> None:
    ui = mock["ui"]

    assert depends_on(ui) == {"api": "service_healthy"}
    assert environment(ui)["API_URL"] == "http://api:8000"
    assert port_entries(ui) == ["127.0.0.1:8501:8501"]
    assert port_entries(mock["api"]) == ["127.0.0.1:8000:8000"]


def test_mock_file_declares_its_own_volumes(repo_root: Path) -> None:
    assert set(load(repo_root, "compose.mock.yaml")["volumes"]) == {"qdrant-data", "app-state"}


# AC-12 (negative)


@pytest.mark.parametrize("name", COMPOSE_FILES)
def test_no_env_file_no_privileged_no_secret(repo_root: Path, name: str) -> None:
    text = (repo_root / name).read_text(encoding="utf-8")

    assert "env_file" not in text
    assert "privileged" not in text
    assert "secrets:" not in text
    assert ".env" not in text
    for service_name, service in services(repo_root, name).items():
        for variable in environment(service):
            assert not SECRET_NAME.search(variable), f"{name} {service_name}: {variable}"
        assert "pid" not in service
        assert service.get("network_mode") != "host"
        assert not any("docker.sock" in str(volume) for volume in service.get("volumes", []))


@pytest.mark.parametrize("name", COMPOSE_FILES)
def test_no_credential_in_a_url(repo_root: Path, name: str) -> None:
    text = (repo_root / name).read_text(encoding="utf-8")

    assert not re.search(r"://[^/\s]*@", text)


@pytest.mark.parametrize("name", COMPOSE_FILES)
def test_no_private_folder_and_no_raw_data_is_mounted(repo_root: Path, name: str) -> None:
    for service in services(repo_root, name).values():
        for volume in service.get("volumes", []):
            assert "private" not in str(volume)
            assert "data/raw" not in str(volume)
            assert not str(volume).startswith(("/", "~", ".."))


# AC-15


def test_dev_file_only_adds_loopback_ports(dev: dict[str, Service]) -> None:
    assert set(dev) == {"ollama", "qdrant"}
    for service in dev.values():
        assert set(service) == {"ports"}
    assert port_entries(dev["ollama"]) == ["127.0.0.1:11434:11434"]
    assert port_entries(dev["qdrant"]) == ["127.0.0.1:6333:6333"]


def test_dev_file_has_nothing_but_services(repo_root: Path) -> None:
    assert set(load(repo_root, "compose.dev.yaml")) == {"services"}


def test_base_file_keeps_the_dev_ports_internal(base: dict[str, Service]) -> None:
    assert "ports" not in base["ollama"]
    assert "ports" not in base["qdrant"]


# Line endings


@pytest.mark.parametrize("name", COMPOSE_FILES)
def test_compose_files_use_unix_line_endings(repo_root: Path, name: str) -> None:
    assert b"\r" not in (repo_root / name).read_bytes()
