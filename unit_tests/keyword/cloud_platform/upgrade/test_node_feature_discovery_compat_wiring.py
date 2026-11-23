"""Wiring contracts for the node-feature-discovery upgrade/rollback compatibility test body.

The real test body runs with one stand-in that plays the platform, the application health reads, the
NFD keyword and the configuration. These tests check how the body is wired: the order of the steps,
the guards before the lab is touched, the retried version and alarm checks and the teardown order.
The keyword's own rules are covered by test_node_feature_discovery_compat_check_keywords.py.
"""

from contextlib import ExitStack
from importlib import import_module
from unittest.mock import patch

import pytest

MODULE = "testcases.cloud_platform.upgrade.app_compat.test_node_feature_discovery_upgrade_compat"
NODES = ["host-0", "host-1"]


class CompatibilityModel:
    """Stand-in for every collaborator of the test body, with a stateful platform and application."""

    def __init__(self, release="26.03", baseline="applied", target="26.10", scripts=None):
        self.original_release = release
        self.release = release
        self.target = target
        self.baseline_status = {"applied": "applied", "uploaded": "uploaded", "absent": None}[baseline]
        # Reads that still disagree after the upgrade or the rollback: scripts[check][phase] is a list.
        self.scripts = {"version": {}, "alarm": {}, **(scripts or {})}
        self.rolled_back = False
        self.release_load_present = True
        self.install_error = None
        self.app_version = f"{get_major_minor(release)}-1"
        self.calls = []
        self.ready_calls = []
        self.finalizers = []
        self.restore_baseline_calls = []

    def phase(self):
        """Return the phase the platform is in."""
        return "rollback" if self.rolled_back else "upgrade" if self.release == self.target else "baseline"

    def pop_script(self, check, default):
        """Return the next scripted read of a check in the current phase, or the default."""
        script = self.scripts[check].get(self.phase())
        return script.pop(0) if script else default

    # Configuration and finalizer registration; the health waits are no-ops: the application is healthy.
    addfinalizer = property(lambda self: self.finalizers.append)
    get_app_name = get_namespace = staticmethod(lambda key: key)
    get_base_application_path = staticmethod(lambda: "/usr/local/share/applications/helm/")
    wait_for_app_applied = wait_for_pods_present_and_healthy = staticmethod(lambda *args, **kwargs: None)
    get_to_version = property(lambda self: lambda: self.target)
    get_running_release = property(lambda self: lambda: self.release)

    def restore_to_release(self, release):
        """Record the release restore."""
        assert release == self.original_release
        self.calls.append("restore release")

    # Platform deploy sequence.
    def get_release_id_for_version(self, version):
        """Record the target-load check, which must come first."""
        self.calls.append("release load check")
        if not self.release_load_present:
            raise KeyError("No uploaded release matches the target version")

    def deploy_upgrade(self, version, leave_at_activate_done):
        """Upgrade after the baseline checks, leaving the deploy rollback-able."""
        assert version == self.target and leave_at_activate_done and self.calls[-1] == "labels"
        self.calls.append("upgrade")
        self.release = version
        self.app_version = f"{get_major_minor(version)}-2"

    def deploy_rollback(self):
        """Return the platform and the application to the starting release."""
        self.calls.append("rollback")
        self.rolled_back = True
        self.release = self.original_release
        self.app_version = f"{get_major_minor(self.original_release)}-1"

    # Application health.
    def get_app_version(self, app_name):
        """Return the application version, stale first when the phase scripts it."""
        return self.pop_script("version", self.app_version)

    def get_app_or_deploy_alarm_count(self):
        """Return the alarm count, raised first when the phase scripts it."""
        return self.pop_script("alarm", 0)

    # NFD keyword.
    def get_app_status(self, app_name):
        """Return the status NFD had before the install."""
        self.calls.append("get_app_status")
        return self.baseline_status

    def ensure_applied(self, app_name, tar_file_path):
        """Record the install step, or stop half-way."""
        assert tar_file_path == "/usr/local/share/applications/helm/node-feature-discovery*.tgz"
        self.calls.append("ensure_applied")
        if self.install_error:
            raise self.install_error

    def wait_for_nfd_ready(self, namespace, required_nodes=None):
        """Return the ready nodes; the baseline has no required nodes, the later phases the baseline nodes."""
        assert required_nodes == (None if not self.ready_calls else NODES)
        self.ready_calls.append(self.release)
        return list(NODES)

    def wait_for_feature_labels(self, worker_nodes, expected=None, ignored_labels=frozenset()):
        """Check that the labels are read for the baseline nodes."""
        assert worker_nodes == NODES
        self.calls.append("labels")
        return {}

    def restore_baseline(self, app_name, baseline_status):
        """Record the teardown restore of NFD with the status it was given."""
        self.restore_baseline_calls.append(baseline_status)
        self.calls.append("restore baseline")

    def run(self, **module_constants):
        """Execute the test body without lab configuration or SSH, with the given test module constants overridden."""
        module = import_module(MODULE)
        with ExitStack() as stack:
            for name in ("SoftwareDeploySequenceKeywords", "ApplicationHealthKeywords", "NodeFeatureDiscoveryCompatCheckKeywords", "UpgradeRecoveryKeywords"):
                stack.enter_context(patch.object(module, name, return_value=self))
            for name, value in module_constants.items():
                stack.enter_context(patch.object(module, name, value))
            for name in ("LabConnectionKeywords", "get_logger"):
                stack.enter_context(patch.object(module, name))
            stack.enter_context(patch("framework.validation.validation.get_logger"))
            stack.enter_context(patch("framework.validation.validation.sleep"))
            for name in ("get_app_upgrade_compat_config", "get_app_config"):
                stack.enter_context(patch.object(module.ConfigurationManager, name, return_value=self))
            module.test_node_feature_discovery_upgrade_rollback(self)

    def teardown(self):
        """Run pytest's reverse finalizer order."""
        with patch.object(import_module(MODULE), "get_logger"):
            for finalizer in reversed(self.finalizers):
                finalizer()


def get_major_minor(release):
    """Return the major.minor of a release, as the application version carries it ("26.03-1")."""
    return import_module(MODULE).get_major_minor(release)


@pytest.mark.parametrize(("release", "expected"), [("26.03.100", "26.03"), ("26.10", "26.10"), ("25.09.400", "25.09")])
def test_get_major_minor_drops_the_patch_level(release: str, expected: str) -> None:
    """The application version carries only major.minor ("26.03-1"), so a patch level is dropped."""
    assert get_major_minor(release) == expected


@pytest.mark.parametrize("baseline", ["absent", "uploaded", "applied"])
def test_state_is_read_then_installed_then_phases_run_in_order(baseline: str) -> None:
    """Read the NFD state, install it, then run baseline, upgrade and rollback in order, checking readiness each time."""
    model = CompatibilityModel(baseline=baseline)
    model.run()
    assert model.calls[:3] == ["release load check", "get_app_status", "ensure_applied"]
    assert [call for call in model.calls if call in ("upgrade", "rollback")] == ["upgrade", "rollback"]
    assert model.ready_calls == [model.original_release, model.target, model.original_release]


@pytest.mark.parametrize(
    ("release", "target", "load_present", "calls", "error"),
    [
        ("26.03", "26.10", False, ["release load check"], KeyError),
        ("26.10", "26.10", True, [], Exception),
        ("26.10", "26.03", True, [], Exception),
        ("26.10.100", "26.10", True, [], Exception),
    ],
)
def test_a_missing_target_load_or_a_target_that_is_not_newer_fails_before_the_lab_is_touched(release: str, target: str, load_present: bool, calls: list[str], error: type[Exception]) -> None:
    """Nothing is read, installed or registered for teardown when the upgrade could not start."""
    model = CompatibilityModel(release=release, target=target)
    model.release_load_present = load_present
    with pytest.raises(error):
        model.run()
    assert model.calls == calls
    assert model.finalizers == []


@pytest.mark.parametrize("baseline", ["absent", "uploaded", "applied"])
def test_teardown_restores_the_release_first_then_returns_nfd_to_its_baseline(baseline: str) -> None:
    """The platform is put back on the starting release before NFD is returned to the state it was found in."""
    model = CompatibilityModel(baseline=baseline)
    model.run()
    assert "restore release" not in model.calls
    model.teardown()
    assert model.calls[-2:] == ["restore release", "restore baseline"]
    assert model.restore_baseline_calls == [model.baseline_status]


def test_the_cleanup_is_registered_before_the_install() -> None:
    """If the install step fails half-way, the cleanup and the release restore are already registered."""
    model = CompatibilityModel(baseline="absent")
    model.install_error = RuntimeError("apply failed")
    with pytest.raises(RuntimeError):
        model.run()
    model.teardown()
    assert model.calls[-2:] == ["restore release", "restore baseline"]
    assert model.restore_baseline_calls == [None]


# The stale read after the rollback is a near miss: it holds the starting major.minor but not the exact baseline build.
@pytest.mark.parametrize(("check", "constant_prefix", "phase", "stale"), [("version", "VERSION_MATCH", "upgrade", "26.03-1"), ("version", "VERSION_MATCH", "rollback", "26.03-2"), ("alarm", "ALARM_CLEAR", "upgrade", 3), ("alarm", "ALARM_CLEAR", "rollback", 3)])
@pytest.mark.parametrize("converges", [True, False])
def test_the_version_and_alarm_checks_retry_until_they_settle_or_time_out(check: str, constant_prefix: str, phase: str, stale: object, converges: bool) -> None:
    """A stale app version or a raised alarm after the upgrade or the rollback is read again until the timeout."""
    script = [stale] * (2 if converges else 100000)
    model = CompatibilityModel(scripts={check: {phase: script}})
    timing = {f"{constant_prefix}_TIMEOUT_SECONDS": 5 if converges else 0.05, f"{constant_prefix}_POLL_SECONDS": 0}
    if converges:
        model.run(**timing)
        assert not script
    else:
        with pytest.raises(TimeoutError):
            model.run(**timing)
