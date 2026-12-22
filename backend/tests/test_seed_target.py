"""The hosted seed must be impossible to aim at the wrong project by accident."""

import pytest

from scripts import seed_demo

REF = "abcdefghijklmnopqrst"
GOOD = {
    "DEMO_API_URL": f"https://{REF}.supabase.co",
    "DEMO_SECRET_KEY": "placeholder",
    "DEMO_ADMIN_DSN": f"postgresql://postgres.{REF}:x@pooler.example.com:5432/postgres",
    "DEMO_PASSWORD": "long-enough",
}


@pytest.fixture
def env(monkeypatch):
    def use(**changes):
        for name, value in {**GOOD, **changes}.items():
            if value is None:
                monkeypatch.delenv(name, raising=False)
            else:
                monkeypatch.setenv(name, value)

    return use


def test_matching_project_is_accepted(env):
    env()
    assert seed_demo._hosted_target(REF).api_url == GOOD["DEMO_API_URL"]


@pytest.mark.parametrize(
    "changes",
    [
        {"DEMO_PASSWORD": None},
        {"DEMO_PASSWORD": "short"},
        {"DEMO_API_URL": "https://zzzzzzzzzzzzzzzzzzzz.supabase.co"},
        {
            "DEMO_ADMIN_DSN": "postgresql://postgres.zzzzzzzzzzzzzzzzzzzz:x@pooler.example.com/postgres"
        },
    ],
)
def test_mismatch_or_missing_setting_stops(env, changes):
    env(**changes)
    with pytest.raises(SystemExit):
        seed_demo._hosted_target(REF)


def test_local_seed_refuses_a_hosted_database(monkeypatch):
    monkeypatch.setattr(
        seed_demo, "_local_status", lambda: {"API_URL": "http://127.0.0.1:1", "SECRET_KEY": "x"}
    )
    monkeypatch.setattr(seed_demo, "ADMIN_DSN", GOOD["DEMO_ADMIN_DSN"])
    with pytest.raises(SystemExit, match="non-local"):
        seed_demo._local_target()
