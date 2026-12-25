import pytest

from .engine import ChaosEngine, _current_engine


def pytest_addoption(parser):
  group = parser.getgroup("agent-chaos")
  group.addoption(
      "--chaos-config",
      action="store",
      default="chaos.yaml",
      help="Path to agent-chaos configuration",
  )


@pytest.fixture
def chaos_session(request):
  """Use a fresh engine for this test and its decorated tools."""
  engine = ChaosEngine(request.config.getoption("--chaos-config"))
  token = _current_engine.set(engine)
  try:
    yield engine
  finally:
    try:
      engine.assert_budgets()
    finally:
      _current_engine.reset(token)


@pytest.fixture
def chaos_engine(chaos_session):
  return chaos_session
