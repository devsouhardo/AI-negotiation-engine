"""Guard the repository layout expected by the API and tooling."""

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
APP_ROOT = REPO_ROOT / "apps" / "api" / "app"
TESTS_ROOT = REPO_ROOT / "apps" / "api" / "tests"


def test_app_packages_exist() -> None:
    packages = [
        "db",
        "migrations",
        "auth",
        "models",
        "schemas",
        "routers",
        "services",
        "rules",
        "ai",
        "jobs",
        "integrations",
    ]

    for package in packages:
        package_path = APP_ROOT / package
        assert package_path.is_dir()
        assert (package_path / "__init__.py").is_file()


def test_test_dirs_exist() -> None:
    directories = [
        "unit",
        "api",
        "rls",
        "golden",
        "golden/cassettes",
        "fixtures",
    ]

    for directory in directories:
        assert (TESTS_ROOT / directory).is_dir()


def test_makefile_declares_required_targets() -> None:
    makefile = (REPO_ROOT / "Makefile").read_text()

    for target in ("dev", "test", "e2e", "seed", "check"):
        assert f"{target}:" in makefile.splitlines()
