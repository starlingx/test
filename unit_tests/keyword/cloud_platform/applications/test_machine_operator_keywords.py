from collections.abc import Iterator
from unittest.mock import NonCallableMagicMock, patch

import pytest

from framework.exceptions.keyword_exception import KeywordException
from keywords.cloud_platform.applications.machine_operator.machine_operator_keywords import EXPECTED_CRDS, MachineOperatorKeywords
from keywords.cloud_platform.helm.objects.helm_list_output import HelmListOutput
from keywords.k8s.pods.object.kubectl_daemonset_ready_pods_output import KubectlDaemonSetReadyPodsOutput
from keywords.k8s.pods.object.kubectl_pod_object import KubectlPodObject
from keywords.k8s.webhook.object.kubectl_webhook_configuration_object import KubectlWebhookConfigurationObject

MODULE = "keywords.cloud_platform.applications.machine_operator.machine_operator_keywords"
RELEASE_JSON = '[{"name":"rel","namespace":"ns","revision":"1","status":"deployed","chart":"machine-operator-0.1.3","app_version":"0.1.0"}]'


@pytest.fixture(autouse=True)
def _silence_loggers() -> Iterator[None]:
    """Silence the loggers, which need configuration to exist.

    Yields:
        None: for the duration of each test.
    """
    with patch("keywords.base_keyword.get_logger"), patch(f"{MODULE}.get_logger"), patch("framework.validation.validation.get_logger"):
        yield


def _app_config() -> NonCallableMagicMock:
    """Build an app config stand-in with the Machine Operator settings.

    Returns:
        NonCallableMagicMock: the stand-in config.
    """
    config = NonCallableMagicMock()
    config.get_machine_operator_namespace.return_value = "ns"
    config.get_machine_operator_release_name.return_value = "rel"
    config.get_machine_operator_chart_ref.return_value = "oci://host:30093/proj/charts/machine-operator"
    config.get_machine_operator_chart_version.return_value = "0.1.3"
    config.get_machine_operator_image_registry.return_value = "host:30093/proj"
    config.get_machine_operator_image_tag.return_value = "dev"
    return config


def _keywords() -> MachineOperatorKeywords:
    """Build MachineOperatorKeywords with a stand-in config and SSH connection.

    Returns:
        MachineOperatorKeywords: the keywords under test.
    """
    with patch(f"{MODULE}.ConfigurationManager") as manager:
        manager.get_app_config.return_value = _app_config()
        return MachineOperatorKeywords(NonCallableMagicMock())


def _helm(calls: list, releases: list[str]) -> NonCallableMagicMock:
    """Build a Helm keywords stand-in that records calls and answers 'helm ls' from a list of outputs.

    Args:
        calls (list): shared list that receives ('helm.method', args, kwargs) entries.
        releases (list[str]): JSON outputs returned by successive get_helm_list calls; the last one repeats.

    Returns:
        NonCallableMagicMock: the stand-in.
    """
    helm = NonCallableMagicMock()

    def get_helm_list(*args, **kwargs):
        calls.append(("helm.get_helm_list", args, kwargs))
        return HelmListOutput(releases.pop(0) if len(releases) > 1 else releases[0])

    def record(name):
        def method(*args, **kwargs):
            calls.append((f"helm.{name}", args, kwargs))

        return method

    helm.get_helm_list = get_helm_list
    helm.helm_upgrade_install = record("helm_upgrade_install")
    helm.helm_uninstall = record("helm_uninstall")
    return helm


def _pod(name: str, ready: str = "1/1", restarts: int = 0, node: str = "controller-0") -> KubectlPodObject:
    """Build a pod object as KubectlGetPodsOutput builds it from JSON.

    Args:
        name (str): Pod name.
        ready (str): Ready containers, for example '1/1'.
        restarts (int): Restart count of the app containers.
        node (str): Node the pod runs on.

    Returns:
        KubectlPodObject: The pod.
    """
    pod = KubectlPodObject(name)
    pod.set_ready(ready)
    pod.set_restart_count(restarts)
    pod.set_node(node)
    return pod


def test_set_values_cover_every_component():
    """Each component gets repository, tag and pull policy."""
    values = _keywords().build_set_values()
    for component in ("controller", "daemon", "webhook"):
        assert values[f"{component}.image.repository"] == f"host:30093/proj/machine-operator-{component}"
        assert values[f"{component}.image.tag"] == "dev"
        assert values[f"{component}.image.pullPolicy"] == "Always"
    assert len(values) == 9


def test_get_release_reads_the_namespace_as_the_ssh_user_and_picks_the_release_by_name():
    """The release is picked from the namespace's helm list; an absent release means not installed."""
    calls = []
    keywords = _keywords()
    keywords.helm_keywords = _helm(calls, [RELEASE_JSON])
    assert keywords.get_release().get_chart() == "machine-operator-0.1.3"
    assert calls[0] == ("helm.get_helm_list", ("ns",), {"as_sudo": False})
    keywords.helm_keywords = _helm(calls, ["[]"])
    assert keywords.is_installed() is False


def test_install_creates_the_namespace_then_upgrades_and_warns_on_existing_release():
    """An existing release is logged, the namespace comes first, and the install runs as the SSH user with --wait."""
    calls = []
    keywords = _keywords()
    keywords.helm_keywords = _helm(calls, [RELEASE_JSON])
    namespaces = NonCallableMagicMock()
    namespaces.create_namespace_if_absent = lambda namespace: calls.append(("ns.create_namespace_if_absent", (namespace,), {}))
    with patch(f"{MODULE}.KubectlCreateNamespacesKeywords", return_value=namespaces), patch(f"{MODULE}.get_logger") as logger:
        release = keywords.install()
    names = [name for name, _, _ in calls]
    assert names.index("ns.create_namespace_if_absent") < names.index("helm.helm_upgrade_install")
    assert "helm.helm_uninstall" not in names
    logger.return_value.log_warning.assert_called_once()
    install = next(kwargs for name, _, kwargs in calls if name == "helm.helm_upgrade_install")
    assert install["as_sudo"] is False and install["wait"] is True and install["timeout"] == 300 and install["version"] == "0.1.3"
    assert install["set_string_values"]["controller.image.tag"] == "dev"
    assert release.get_status() == "deployed"


def test_install_refuses_to_run_without_the_chart_settings():
    """With no chart settings in the app config, the install fails before touching the lab."""
    keywords = _keywords()
    keywords.app_config.get_machine_operator_chart_ref.return_value = ""
    keywords.app_config.get_machine_operator_image_tag.return_value = ""
    calls = []
    keywords.helm_keywords = _helm(calls, ["[]"])
    with pytest.raises(KeywordException, match="machine_operator_chart_ref, machine_operator_image_tag"):
        keywords.install()
    assert calls == []
    keywords.app_config.get_machine_operator_chart_ref.return_value = "/local/chart.tgz"
    keywords.app_config.get_machine_operator_image_tag.return_value = "dev"
    with pytest.raises(KeywordException, match="oci://"):
        keywords.require_install_config()


def test_uninstall_if_present_removes_only_an_installed_release():
    """An installed release is uninstalled as the SSH user; an absent one is left alone."""
    calls = []
    keywords = _keywords()
    keywords.helm_keywords = _helm(calls, [RELEASE_JSON])
    keywords.uninstall_if_present()
    assert ("helm.helm_uninstall", ("rel", "ns"), {"as_sudo": False}) in calls
    calls.clear()
    keywords.helm_keywords = _helm(calls, ["[]"])
    keywords.uninstall_if_present()
    assert "helm.helm_uninstall" not in [name for name, _, _ in calls]


@pytest.mark.parametrize("status, installs", [(None, True), ("failed", True), ("pending-upgrade", True), ("deployed", False)])
def test_install_if_not_deployed(status: str | None, installs: bool):
    """An absent or not-deployed release is installed or repaired; a deployed release is left as it is."""
    keywords = _keywords()
    release_json = "[]" if status is None else RELEASE_JSON.replace('"deployed"', f'"{status}"')
    calls = []
    keywords.helm_keywords = _helm(calls, [release_json])
    installs_made = []
    keywords.install = lambda *args, **kwargs: installs_made.append(1)
    keywords.install_if_not_deployed()
    assert len(installs_made) == (1 if installs else 0)
    assert "helm.helm_uninstall" not in [name for name, _, _ in calls]


def test_controller_pods_are_selected_by_the_chart_labels():
    """The controller pods are read as JSON with the release and component labels the chart sets."""
    keywords = _keywords()
    pods_keywords = NonCallableMagicMock()
    pods_keywords.get_pods_json.return_value.get_pods.return_value = [_pod("rel-controller-abc")]
    with patch(f"{MODULE}.KubectlGetPodsKeywords", return_value=pods_keywords):
        assert [pod.get_name() for pod in keywords.get_controller_pods()] == ["rel-controller-abc"]
    pods_keywords.get_pods_json.assert_called_once_with(namespace="ns", label="app.kubernetes.io/instance=rel,component=controller-manager")


def _wait_for_controller(keywords: MachineOperatorKeywords, pods: list[KubectlPodObject]) -> NonCallableMagicMock:
    """Run wait_for_controller_ready with stand-in rollout and pod keywords.

    Args:
        keywords (MachineOperatorKeywords): The keywords under test.
        pods (list[KubectlPodObject]): Controller pods the pod keyword returns.

    Returns:
        NonCallableMagicMock: The rollout keywords stand-in.
    """
    rollout = NonCallableMagicMock()
    keywords.get_controller_pods = lambda: pods
    with patch(f"{MODULE}.KubectlRolloutStatusKeywords", return_value=rollout):
        keywords.wait_for_controller_ready(timeout=30)
    return rollout


def test_wait_for_controller_ready_passes_for_a_rolled_out_ready_pod_with_no_restarts():
    """The rollout is awaited for the controller Deployment, then one ready pod with 0 restarts passes."""
    rollout = _wait_for_controller(_keywords(), [_pod("rel-controller-abc")])
    rollout.wait_for_deployment_rollout.assert_called_once_with("ns", "rel-controller", 30)


def test_wait_for_controller_ready_fails_on_restarts():
    """A ready pod that has restarted fails the check instead of passing."""
    with pytest.raises(Exception, match="Validation Failed"):
        _wait_for_controller(_keywords(), [_pod("rel-controller-abc", restarts=2)])


def test_controller_readiness_reports_each_pod_and_returns_the_pods():
    """The retry value is one readiness flag per pod, so a not-ready or extra terminating pod keeps the wait going."""
    keywords = _keywords()
    pods = [_pod("rel-controller-new"), _pod("rel-controller-old", ready="0/1")]
    keywords.get_controller_pods = lambda: pods
    response = keywords._read_controller_readiness()
    assert response.get_value_to_validate() == [True, False] and response.get_value_to_return() == pods


def test_a_kubectl_failure_is_not_turned_into_a_retry():
    """A failure reading the pods propagates at once instead of being retried as 'not ready yet'."""
    keywords = _keywords()

    def failing_read():
        raise AssertionError("Return code was 1")

    keywords.get_controller_pods = failing_read
    with patch(f"{MODULE}.KubectlRolloutStatusKeywords"):
        with pytest.raises(AssertionError, match="Return code was 1"):
            keywords.wait_for_controller_ready(timeout=30)


def _wait_for_agent(keywords: MachineOperatorKeywords, ready_pods: list[KubectlPodObject]) -> NonCallableMagicMock:
    """Run wait_for_agent_ready with a stand-in shared DaemonSet wait.

    Args:
        keywords (MachineOperatorKeywords): The keywords under test.
        ready_pods (list[KubectlPodObject]): Pods the DaemonSet wait reports ready, one per node.

    Returns:
        NonCallableMagicMock: The DaemonSet wait keywords stand-in.
    """
    wait = NonCallableMagicMock()
    wait.wait_for_daemonset_pods_ready.return_value = KubectlDaemonSetReadyPodsOutput(ready_pods)
    with patch(f"{MODULE}.KubectlWaitPodKeywords", return_value=wait):
        keywords.wait_for_agent_ready(timeout=30)
    return wait


def test_wait_for_agent_ready_uses_the_shared_daemonset_wait_and_passes_with_no_restarts():
    """The shared DaemonSet wait is used for the release's DaemonSet, and ready pods with no restarts pass."""
    wait = _wait_for_agent(_keywords(), [_pod("rel-daemon-a", node="controller-0"), _pod("rel-daemon-b", node="worker-0")])
    wait.wait_for_daemonset_pods_ready.assert_called_once_with("ns", "rel-daemon", timeout=30)


def test_wait_for_agent_ready_fails_on_restarts():
    """A ready agent pod that has restarted fails the check instead of passing."""
    with pytest.raises(Exception, match="Validation Failed"):
        _wait_for_agent(_keywords(), [_pod("rel-daemon-a", node="controller-0"), _pod("rel-daemon-b", node="worker-0", restarts=1)])


def test_daemonset_wait_failure_is_not_turned_into_a_pass():
    """A timeout or error from the shared DaemonSet wait propagates."""
    keywords = _keywords()
    wait = NonCallableMagicMock()
    wait.wait_for_daemonset_pods_ready.side_effect = TimeoutError("Timeout performing validation - DaemonSet pods ready on every eligible node")
    with patch(f"{MODULE}.KubectlWaitPodKeywords", return_value=wait):
        with pytest.raises(TimeoutError):
            keywords.wait_for_agent_ready(timeout=30)


def test_missing_crds_are_reported_and_fail_the_validation():
    """CRDs that are not registered are listed, and the validation fails until all are present."""
    keywords = _keywords()
    crds = NonCallableMagicMock()
    present = set(EXPECTED_CRDS) - {"tuningconfigs.starlingx.io"}
    crds.get_crds.return_value.is_crd_present = lambda name: name in present
    with patch(f"{MODULE}.KubectlGetCrdKeywords", return_value=crds):
        assert keywords.get_missing_crds() == ["tuningconfigs.starlingx.io"]
        with pytest.raises(Exception, match="Validation Failed"):
            keywords.validate_crds_registered()
        present.add("tuningconfigs.starlingx.io")
        keywords.validate_crds_registered()


def _wait_for_webhooks(keywords: MachineOperatorKeywords, validating: KubectlWebhookConfigurationObject | None, mutating: KubectlWebhookConfigurationObject | None) -> NonCallableMagicMock:
    """Run wait_for_webhooks_ready with stand-in rollout and webhook configuration keywords.

    Args:
        keywords (MachineOperatorKeywords): The keywords under test.
        validating (KubectlWebhookConfigurationObject | None): Validating configuration returned by name.
        mutating (KubectlWebhookConfigurationObject | None): Mutating configuration returned by name.

    Returns:
        NonCallableMagicMock: The rollout keywords stand-in.
    """
    rollout = NonCallableMagicMock()
    webhooks = NonCallableMagicMock()
    webhooks.get_validating_webhook_configurations.return_value.get_webhook_configuration = lambda name: validating if name == "rel-validating" else None
    webhooks.get_mutating_webhook_configurations.return_value.get_webhook_configuration = lambda name: mutating if name == "rel-mutating" else None
    with patch(f"{MODULE}.KubectlRolloutStatusKeywords", return_value=rollout), patch(f"{MODULE}.KubectlGetWebhookConfigurationsKeywords", return_value=webhooks):
        keywords.wait_for_webhooks_ready(timeout=30)
    return rollout


def _configuration(name: str, count: int) -> KubectlWebhookConfigurationObject:
    """Build a webhook configuration with a number of entries.

    Args:
        name (str): Configuration name.
        count (int): Number of webhook entries.

    Returns:
        KubectlWebhookConfigurationObject: The configuration.
    """
    return KubectlWebhookConfigurationObject(name, "", [f"entry-{index}" for index in range(count)])


def test_wait_for_webhooks_ready_passes_with_both_configurations():
    """The webhook server rollout is awaited, then 7 validating and 1 mutating entries pass."""
    rollout = _wait_for_webhooks(_keywords(), _configuration("rel-validating", 7), _configuration("rel-mutating", 1))
    rollout.wait_for_deployment_rollout.assert_called_once_with("ns", "rel-webhook", 30)


@pytest.mark.parametrize("validating_count, mutating_count", [(None, 1), (7, None), (6, 1), (7, 2)])
def test_wait_for_webhooks_ready_fails_on_a_missing_configuration_or_wrong_count(validating_count: int | None, mutating_count: int | None):
    """A missing configuration or a wrong number of entries fails the check."""
    validating = None if validating_count is None else _configuration("rel-validating", validating_count)
    mutating = None if mutating_count is None else _configuration("rel-mutating", mutating_count)
    with pytest.raises(Exception, match="Validation Failed"):
        _wait_for_webhooks(_keywords(), validating, mutating)
