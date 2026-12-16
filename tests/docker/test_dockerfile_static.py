"""The Dockerfile and the `.dockerignore`, read as text (T-28, AC-1, AC-2, AC-11).

No Docker is started. The dependency closure of each image is computed from `uv.lock`, so the
claim "the `ui` image has no ML or graph package" is checked on the lock, not only on a flag.
"""

import json
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

import pytest

FORBIDDEN_IN_UI = frozenset({"onnxruntime", "qdrant-client", "bm25s", "tokenizers", "langgraph"})
FORBIDDEN_IN_API = frozenset({"torch", "sentence-transformers", "transformers", "tensorflow"})
DIGEST = re.compile(r"@sha256:[0-9a-f]{64}$")
PROJECT = "esco-hr-agent"


@dataclass
class Stage:
    name: str
    base: str
    instructions: list[tuple[str, str]] = field(default_factory=list)


def instructions_of(text: str) -> list[tuple[str, str]]:
    """The instructions of a Dockerfile with line continuations joined and comments dropped."""
    joined = re.sub(r"\\\r?\n", " ", text)
    result: list[tuple[str, str]] = []
    for raw in joined.splitlines():
        line = raw.strip()
        if line and not line.startswith("#"):
            keyword, _, rest = line.partition(" ")
            result.append((keyword.upper(), rest.strip()))
    return result


def stages_of(text: str) -> dict[str, Stage]:
    stages: dict[str, Stage] = {}
    current: Stage | None = None
    for keyword, rest in instructions_of(text):
        if keyword == "FROM":
            match = re.fullmatch(r"(?:--\S+\s+)*(\S+)(?:\s+AS\s+(\S+))?", rest, re.IGNORECASE)
            assert match, rest
            current = Stage(name=match.group(2) or match.group(1), base=match.group(1))
            stages[current.name] = current
        else:
            assert current is not None, "an instruction before the first FROM"
            current.instructions.append((keyword, rest))
    return stages


def lineage(stages: dict[str, Stage], name: str) -> list[Stage]:
    """The stage and the stages it is built on, the oldest first (inside this file only)."""
    chain = [stages[name]]
    while chain[0].base in stages:
        chain.insert(0, stages[chain[0].base])
    return chain


def inputs(stages: dict[str, Stage], name: str) -> list[Stage]:
    """The stage, its base chain and every stage of this file it copies files from."""
    found: list[Stage] = []
    pending = [name]
    while pending:
        for stage in lineage(stages, pending.pop()):
            if stage not in found:
                found.append(stage)
                pending += [
                    source
                    for keyword, rest in stage.instructions
                    if keyword == "COPY"
                    for source in re.findall(r"--from=(\S+)", rest)
                    if source in stages
                ]
    return found


def run_lines(chain: list[Stage]) -> list[str]:
    return [rest for stage in chain for keyword, rest in stage.instructions if keyword == "RUN"]


def uv_sync_lines(chain: list[Stage]) -> list[str]:
    return [line for line in run_lines(chain) if "uv sync" in line]


def last_value(chain: list[Stage], keyword: str) -> str | None:
    values = [rest for stage in chain for key, rest in stage.instructions if key == keyword]
    return values[-1] if values else None


def environment_of(chain: list[Stage]) -> dict[str, str]:
    env: dict[str, str] = {}
    for stage in chain:
        for keyword, rest in stage.instructions:
            if keyword == "ENV":
                for key, value in re.findall(r"(\w+)=(\"[^\"]*\"|\S+)", rest):
                    env[key] = value.strip('"')
    return env


@pytest.fixture(scope="module")
def dockerfile(repo_root: Path) -> str:
    return (repo_root / "Dockerfile").read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def stages(dockerfile: str) -> dict[str, Stage]:
    return stages_of(dockerfile)


def lock_closure(repo_root: Path, groups: tuple[str, ...]) -> set[str]:
    """Names of the packages the project and the given dependency groups pull in (any marker)."""
    lock = tomllib.loads((repo_root / "uv.lock").read_text(encoding="utf-8"))
    packages = {package["name"]: package for package in lock["package"]}
    project = packages[PROJECT]
    queue = [dep["name"] for dep in project.get("dependencies", [])]
    for group in groups:
        queue += [dep["name"] for dep in project["dev-dependencies"][group]]
    seen: set[str] = set()
    while queue:
        name = queue.pop()
        if name not in seen:
            seen.add(name)
            queue += [dep["name"] for dep in packages[name].get("dependencies", [])]
    return seen


def lock_group_closure(repo_root: Path, group: str) -> set[str]:
    """The closure of one dependency group alone, without the project's own dependencies."""
    lock = tomllib.loads((repo_root / "uv.lock").read_text(encoding="utf-8"))
    packages = {package["name"]: package for package in lock["package"]}
    queue = [dep["name"] for dep in packages[PROJECT]["dev-dependencies"][group]]
    seen: set[str] = set()
    while queue:
        name = queue.pop()
        if name not in seen:
            seen.add(name)
            queue += [dep["name"] for dep in packages[name].get("dependencies", [])]
    return seen


# AC-1


def test_the_dockerfile_is_multi_stage_with_the_two_targets(stages: dict[str, Stage]) -> None:
    assert {"api", "ui"} <= set(stages)
    assert len(stages) >= 4


def test_the_api_target_is_built_on_python_3_12_slim(stages: dict[str, Stage]) -> None:
    roots = [stage.base for stage in lineage(stages, "api")]

    assert roots[0].startswith("python:3.12-slim@")


def test_the_ui_target_is_built_on_python_3_12_slim(stages: dict[str, Stage]) -> None:
    roots = [stage.base for stage in lineage(stages, "ui")]

    assert roots[0].startswith("python:3.12-slim@")


def test_every_external_image_is_pinned_by_digest(
    stages: dict[str, Stage], dockerfile: str
) -> None:
    external = [stage.base for stage in stages.values() if stage.base not in stages]
    external += re.findall(r"COPY\s+--from=(\S+)", dockerfile)
    external = [image for image in external if image not in stages]

    assert external
    for image in external:
        assert DIGEST.search(image), image
        assert ":latest" not in image


def test_the_ui_installs_only_the_ui_group(stages: dict[str, Stage]) -> None:
    lines = uv_sync_lines(inputs(stages, "ui"))

    assert lines
    for line in lines:
        assert "--only-group ui" in line
        assert "--no-install-project" in line
        assert not re.search(r"--(all-)?groups?\s+(?!ui\b)|--all-groups|--all-extras|--extra", line)


def test_the_ui_does_not_install_the_project_with_its_shared_dependencies(
    stages: dict[str, Stage],
) -> None:
    chain = inputs(stages, "ui")

    assert environment_of(chain)["PYTHONPATH"] == "/app/src"
    assert all("--no-install-project" in line for line in uv_sync_lines(chain))
    assert not any("pip install" in line for line in run_lines(chain))


def test_the_lock_closure_of_the_ui_group_has_no_ml_or_graph_package(repo_root: Path) -> None:
    closure = lock_group_closure(repo_root, "ui")

    assert "streamlit" in closure
    assert not closure & FORBIDDEN_IN_UI, sorted(closure & FORBIDDEN_IN_UI)


def test_the_ui_group_of_the_project_file_has_no_ml_or_graph_package(repo_root: Path) -> None:
    pyproject = tomllib.loads((repo_root / "pyproject.toml").read_text(encoding="utf-8"))
    names = {
        re.split(r"[<>=!~\s\[;]", requirement, maxsplit=1)[0].lower().replace("_", "-")
        for requirement in pyproject["dependency-groups"]["ui"]
    }

    assert "streamlit" in names
    assert not names & FORBIDDEN_IN_UI


def test_the_ui_starts_streamlit_headless_on_all_interfaces(stages: dict[str, Stage]) -> None:
    command = last_value(lineage(stages, "ui"), "CMD")

    assert command is not None
    assert json.loads(command) == [
        "streamlit",
        "run",
        "src/esco_hr_agent/ui/app.py",
        "--server.address",
        "0.0.0.0",
        "--server.headless",
        "true",
        "--browser.gatherUsageStats",
        "false",
        # no developer toolbar ("Deploy") in the product (STATUS Q199)
        "--client.toolbarMode",
        "viewer",
    ]


def test_the_ui_environment_points_at_the_api_and_the_sample_folder(
    stages: dict[str, Stage],
) -> None:
    env = environment_of(lineage(stages, "ui"))

    assert env["API_URL"] == "http://api:8000"
    assert env["SAMPLE_CVS_DIR"] == "/app/data/synthetic/cvs"


# The api target


def test_the_api_installs_the_ml_and_api_groups_from_the_lock(stages: dict[str, Stage]) -> None:
    lines = uv_sync_lines(inputs(stages, "api"))

    assert lines
    for line in lines:
        assert "--no-default-groups" in line
        assert "--group ml" in line
        assert "--group api" in line
        assert "--group dev" not in line
        assert "--all-groups" not in line


def test_every_uv_sync_uses_the_lock(stages: dict[str, Stage]) -> None:
    for name in ("api", "ui"):
        for line in uv_sync_lines(inputs(stages, name)):
            assert "--locked" in line, line


def test_the_uv_version_is_the_one_ci_uses(dockerfile: str, repo_root: Path) -> None:
    workflow = (repo_root / ".github" / "workflows" / "check.yml").read_text(encoding="utf-8")
    ci_version = re.search(r'version: "(\d+\.\d+\.\d+)"', workflow)
    assert ci_version

    assert f"astral-sh/uv:{ci_version.group(1)}@sha256:" in dockerfile


def test_the_api_starts_the_server_module_on_all_interfaces(stages: dict[str, Stage]) -> None:
    chain = lineage(stages, "api")
    env = environment_of(chain)
    command = last_value(chain, "CMD")

    assert command is not None
    assert command == '["python", "-m", "esco_hr_agent.api.app"]'
    assert env["API_HOST"] == "0.0.0.0"
    assert env["DATA_DIR"] == "/app/data"
    assert env["STATE_DIR"] == "/app/app-state"


def test_the_package_sits_where_the_samples_default_expects_it(
    stages: dict[str, Stage],
) -> None:
    chain = lineage(stages, "api")

    assert last_value(chain, "WORKDIR") == "/app"
    assert ("COPY", "src ./src") in stages["api"].instructions


# AC-2


def test_the_api_closure_has_no_torch(repo_root: Path) -> None:
    closure = lock_closure(repo_root, ("ml", "api"))

    assert "onnxruntime" in closure
    assert not closure & FORBIDDEN_IN_API, sorted(closure & FORBIDDEN_IN_API)


def test_the_dockerfile_never_mentions_torch_or_a_model_file(dockerfile: str) -> None:
    lowered = dockerfile.lower()

    assert "torch" not in lowered
    assert "sentence-transformers" not in lowered
    for suffix in (".onnx", ".safetensors", ".gguf", ".bin"):
        assert suffix not in lowered


def test_nothing_is_copied_from_the_data_folder_or_the_whole_context(
    stages: dict[str, Stage],
) -> None:
    for stage in stages.values():
        for keyword, rest in stage.instructions:
            if keyword not in {"COPY", "ADD"}:
                continue
            sources = [part for part in rest.split()[:-1] if not part.startswith("--")]
            for source in sources:
                assert source not in {".", "./", "*", "./*"}, rest
                assert not source.startswith(("data", "./data", "private", ".env")), rest
    assert not any(
        keyword == "ADD" for stage in stages.values() for keyword, _ in stage.instructions
    )


def test_the_snapshot_comes_from_the_volume_not_from_the_image(stages: dict[str, Stage]) -> None:
    for name in ("api", "ui"):
        for stage in lineage(stages, name):
            for keyword, rest in stage.instructions:
                assert not (keyword == "COPY" and "snapshot" in rest)


# Non-root and the state folder


@pytest.mark.parametrize("target", ["api", "ui"])
def test_the_image_runs_as_a_non_root_user(stages: dict[str, Stage], target: str) -> None:
    user = last_value(lineage(stages, target), "USER")

    assert user is not None
    assert user.split(":")[0] not in {"root", "0"}


def test_the_user_has_a_fixed_id_that_matches_a_typical_host_user(dockerfile: str) -> None:
    assert re.search(r"useradd[^\n]*--uid 1000\b", dockerfile)
    assert re.search(r"groupadd[^\n]*--gid 1000\b", dockerfile)


def test_the_state_folder_exists_in_the_api_image_owned_by_the_user(
    stages: dict[str, Stage],
) -> None:
    runs = run_lines(lineage(stages, "api"))

    assert any("/app/app-state" in line and "mkdir" in line for line in runs)
    assert any(re.search(r"chown\s+(-R\s+)?app:app\s+/app/app-state", line) for line in runs)


def test_the_user_instruction_comes_after_the_install_steps(stages: dict[str, Stage]) -> None:
    for target in ("api", "ui"):
        stage = stages[target]
        keywords = [keyword for keyword, _ in stage.instructions]
        assert "USER" in keywords
        assert not {"RUN"} & set(keywords[keywords.index("USER") :])


# Secrets, exec form, line endings


def test_no_secret_in_an_arg_or_env_instruction(stages: dict[str, Stage]) -> None:
    pattern = re.compile(r"PASSWORD|SECRET|TOKEN|API_KEY|CREDENTIAL", re.IGNORECASE)
    for stage in stages.values():
        for keyword, rest in stage.instructions:
            if keyword in {"ARG", "ENV"}:
                assert not pattern.search(rest), rest


def test_the_commands_use_the_exec_form(stages: dict[str, Stage]) -> None:
    for name in ("api", "ui"):
        command = last_value(lineage(stages, name), "CMD")
        assert command is not None and command.startswith("[")


def test_dockerfile_and_script_use_unix_line_endings(repo_root: Path) -> None:
    for name in ("Dockerfile", ".dockerignore", "docker/ollama-init.sh"):
        assert b"\r" not in (repo_root / name).read_bytes(), name


# AC-11


def ignore_lines(repo_root: Path) -> list[str]:
    text = (repo_root / ".dockerignore").read_text(encoding="utf-8")
    return [line.strip() for line in text.splitlines() if line.strip() and not line.startswith("#")]


@pytest.mark.parametrize(
    "entry",
    [
        "private/",
        ".env",
        ".env.*",
        "**/private/",
        "**/.env",
        "**/.env.*",
        "data/raw/",
        "data/index/",
        "data/models/",
        "spikes/",
        ".git/",
        "*.sqlite",
    ],
)
def test_dockerignore_excludes_the_sensitive_and_built_paths(repo_root: Path, entry: str) -> None:
    assert entry in ignore_lines(repo_root)


@pytest.mark.parametrize("entry", ["data/", ".claude/", "tests/", "**/__pycache__/"])
def test_dockerignore_keeps_the_image_independent_of_local_files(
    repo_root: Path, entry: str
) -> None:
    assert entry in ignore_lines(repo_root)


def test_dockerignore_does_not_bring_anything_back(repo_root: Path) -> None:
    assert not [line for line in ignore_lines(repo_root) if line.startswith("!")]


def test_dockerignore_keeps_what_the_build_needs(repo_root: Path) -> None:
    lines = ignore_lines(repo_root)

    for needed in ("src", "src/", "pyproject.toml", "uv.lock", "README.md", "docker/"):
        assert needed not in lines


def test_every_ignored_secret_pattern_of_gitignore_is_also_ignored_by_docker(
    repo_root: Path,
) -> None:
    ignored_by_git = (repo_root / ".gitignore").read_text(encoding="utf-8").splitlines()
    ignored_by_docker = ignore_lines(repo_root)

    for entry in ("private/", ".env", ".env.*", "data/raw/", "data/index/", "data/models/"):
        assert entry in ignored_by_git
        assert entry in ignored_by_docker
