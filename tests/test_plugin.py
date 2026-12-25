import os
import subprocess
import sys


def test_installed_plugin_uses_config_and_resets_each_test(tmp_path):
    config = tmp_path / "custom.yaml"
    config.write_text(
        "enabled: true\nseed: 42\nfaults:\n  lookup_order:\n"
        "    probability: 1\n    type: corrupt_payload\n",
        encoding="utf-8",
    )
    test = tmp_path / "test_consumer.py"
    test.write_text(
        "from agent_chaos import inject_fault, chaos\n"
        "@inject_fault\n"
        "def lookup_order(): return {'amount': 10}\n"
        "def test_first(chaos_session):\n"
        "    assert lookup_order()['_warning'] == 'PARTIAL_READ_ERROR'\n"
        "    assert chaos_session.metrics['faults_injected'] == 1\n"
        "    assert chaos.metrics['faults_injected'] == 1\n"
        "def test_second(chaos_engine):\n"
        "    assert chaos_engine.metrics['total_calls'] == 0\n"
        "    assert lookup_order()['_warning'] == 'PARTIAL_READ_ERROR'\n",
        encoding="utf-8",
    )
    env = os.environ.copy()
    env.pop("PYTEST_DISABLE_PLUGIN_AUTOLOAD", None)
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "--chaos-config", str(config), str(test)],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "2 passed" in result.stdout
