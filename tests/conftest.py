import json
import os
import shutil

import pytest

from helpers import CASES, EDOPRO, ROOT, case_id, first_valid, load_case  # noqa: F401
from ygo_agent.agent.carddb import CardDB
from ygo_agent.config import load_config


def pytest_addoption(parser):
    parser.addoption("--live", action="store_true", help="also run the tests that make real model calls")


def pytest_collection_modifyitems(config, items):
    edopro = os.path.exists(os.path.join(EDOPRO, "expansions", "cards.cdb"))
    live = config.getoption("--live") or os.environ.get("YGO_AGENT_LIVE") == "1"
    for item in items:
        if "live" in item.keywords:
            if not live:
                item.add_marker(pytest.mark.skip(reason="real model calls: run with --live (or YGO_AGENT_LIVE=1)"))
        elif "integration" in item.keywords and not edopro:
            item.add_marker(pytest.mark.skip(reason=f"EDOPro install not found at {EDOPRO}"))


@pytest.fixture(autouse=True, scope="session")
def _no_user_decks(tmp_path_factory):
    """An empty user decks dir ($XDG_DATA_HOME/ygo-agent/decks), so decks you trained can't change the tests."""
    old = os.environ.get("XDG_DATA_HOME")
    os.environ["XDG_DATA_HOME"] = str(tmp_path_factory.mktemp("xdg-data"))
    yield
    if old is None:
        os.environ.pop("XDG_DATA_HOME", None)
    else:
        os.environ["XDG_DATA_HOME"] = old


@pytest.fixture(autouse=True, scope="session")
def _no_local_config():
    """load_config() without local= reads the defaults only, not this machine's config.local.toml (as on CI): its
    [decks.*] tables can point decks at the EDOPro copies of their lists (bigger Extra Decks, say), and its backends
    and settings would change what the tests check. A test that wants a local file passes it (local=, --config)."""
    from ygo_agent import config
    old = config.load_config.__defaults__
    config.load_config.__defaults__ = (None, None)  # (local, overrides)
    yield
    config.load_config.__defaults__ = old


@pytest.fixture(scope="session")
def deck_files(tmp_path_factory):
    """{"Saffira": path, "Blackwing": path, "Geargia": path}: the repo's deck lists (decks/<name>/deck.ydk), copied
    under their deck names. Not the EDOPro deck folder: the owner edits those lists (bigger Extra Decks, say), which
    would break tests that expect EDOPro's legal sizes."""
    folder = tmp_path_factory.mktemp("decks")
    out = {}
    for name in ("Saffira", "Blackwing", "Geargia"):
        out[name] = str(folder / f"{name}.ydk")
        shutil.copyfile(os.path.join(ROOT, "decks", name.lower(), "deck.ydk"), out[name])
    return out


@pytest.fixture(autouse=True, scope="session")
def _private_core_cache(tmp_path_factory):
    """The core's private copies (ocgcore._snapshot) go to a temporary dir, not ~/.cache/ygo-agent."""
    from ygo_agent.core import ocgcore
    old, ocgcore.CACHE = ocgcore.CACHE, str(tmp_path_factory.mktemp("cache"))
    yield
    ocgcore.CACHE = old


@pytest.fixture(scope="session")
def db():
    """Card data for the saved cases without an EDOPro install (tests/fixtures/make_cards.py makes it)."""
    with open(os.path.join(ROOT, "tests", "fixtures", "cards.json"), encoding="utf-8") as f:
        return CardDB.from_dict(json.load(f))


@pytest.fixture
def cfg(tmp_path):
    """The default config (no config.local.toml), logging into a temporary games folder."""
    return load_config(local=None, overrides={"games_dir": str(tmp_path / "games")})


@pytest.fixture
def scripted(cfg):
    """Make `cfg` use a scripted backend that answers each decision with state["policy"](decision).
    state["sessions"] collects the sessions (each has .system_prompt, .prompts and .requests)."""
    state = {"sessions": [], "policy": first_valid}
    cfg["backends"]["test"] = {"type": "scripted", "policy": lambda d: state["policy"](d),
                               "sessions": state["sessions"]}
    cfg["agent"]["backend"] = "test"
    return state
