"""The supported Pythons and their package pins agree wherever they are stated.

requirements.txt pins NumPy and OpenCV per Python with environment markers,
verify_env.py checks the same versions, setup.py's python_requires admits the
same interpreters, and dev_tools/install_basicsr.py builds the pinned BasicSR.
setup_env.sh's interpreter check is tested in test_setup_env.py.
"""
import ast
import importlib.util
from pathlib import Path

import pytest
from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet

ROOT = Path(__file__).resolve().parents[1]


def load(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


verify_env = load(ROOT / "verify_env.py")


def requirements():
    for line in (ROOT / "requirements.txt").read_text().splitlines():
        line = line.strip()
        if line and not line.startswith(("#", "-")):
            yield Requirement(line)


def exact_pins(python, names):
    """The == versions requirements.txt selects for names under python ("3.14")."""
    pins = {}
    for requirement in requirements():
        if requirement.name not in names:
            continue
        if requirement.marker is not None and not requirement.marker.evaluate({"python_version": python}):
            continue
        [specifier] = requirement.specifier
        assert specifier.operator == "==", f"{requirement} is not an exact pin"
        assert requirement.name not in pins, f"two {requirement.name} pins apply to Python {python}"
        pins[requirement.name] = specifier.version
    return pins


@pytest.mark.parametrize("python", sorted(verify_env.PYTHON_PACKAGES),
                         ids=lambda version: "%d.%d" % version)
def test_requirements_pin_what_verify_env_expects(python):
    expected = verify_env.expected_packages(python)
    assert exact_pins("%d.%d" % python, set(expected)) == expected


@pytest.mark.parametrize("python", [(3, 12), (3, 13)], ids=["3.12", "3.13"])
def test_verify_env_has_no_package_set_for_untested_pythons(python):
    assert verify_env.expected_packages(python) is None


def test_install_basicsr_builds_the_pinned_release():
    tool = load(ROOT / "dev_tools" / "install_basicsr.py")
    assert tool.BASICSR_VERSION == verify_env.BASICSR_VERSION
    assert tool.SDIST_URL.endswith(f"/basicsr-{tool.BASICSR_VERSION}.tar.gz")


def python_requires():
    tree = ast.parse((ROOT / "setup.py").read_text())
    for node in ast.walk(tree):
        if isinstance(node, ast.keyword) and node.arg == "python_requires":
            return SpecifierSet(node.value.value)
    raise AssertionError("setup.py has no python_requires")


@pytest.mark.parametrize("minor", range(8, 17), ids=lambda minor: f"3.{minor}")
def test_python_requires_admits_exactly_the_validated_pythons(minor):
    assert python_requires().contains(f"3.{minor}") == ((3, minor) in verify_env.PYTHON_PACKAGES)
