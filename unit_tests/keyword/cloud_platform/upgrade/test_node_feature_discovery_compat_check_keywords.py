"""Unit tests for the node-feature-discovery compatibility keywords.

The real keyword code runs against stand-ins placed at the boundary only (the application, pod and
node keywords that talk to the lab over SSH). The pod tables and the node labels are the real Output
objects, so the readiness and label rules are exercised, not re-implemented here:

  - the application status read and the install-if-missing step,
  - returning the application to the state it was found in (applied, uploaded, absent),
  - the stable feature-label capture and the comparison against the baseline,
  - the nfd-master readiness and the nfd-worker DaemonSet readiness check, with the host list
    cross-check and the failure when no node is scheduled.
"""

from typing import Iterator
from unittest.mock import MagicMock, NonCallableMagicMock, patch

import pytest

from keywords.cloud_platform.upgrade.node_feature_discovery_compat_check_keywords import NodeFeatureDiscoveryCompatCheckKeywords
from keywords.k8s.node.object.kubectl_node_labels_output import KubectlNodeLabelsOutput
from keywords.k8s.pods.object.kubectl_get_pods_output import KubectlGetPodsOutput

MODULE = "keywords.cloud_platform.upgrade.node_feature_discovery_compat_check_keywords"
APP_NAME = "node-feature-discovery"
NAMESPACE = "node-feature-discovery"
PREFIX = "feature.node.kubernetes.io/"


def build_pods_output(pods: list[tuple[str, str, str]]) -> KubectlGetPodsOutput:
    """Return a KubectlGetPodsOutput built from (name, ready, status) tuples.

    Args:
        pods (list[tuple[str, str, str]]): tuples such as ("nfd-worker-abc", "1/1", "Running").

    Returns:
        KubectlGetPodsOutput: output object holding the described pods.
    """
    widths = (30, 10, 24, 12)
    columns = ("NAME", "READY", "STATUS", "RESTARTS")
    lines = ["".join(name.ljust(width) for name, width in zip(columns, widths)) + "AGE\n"]
    for name, ready, status in pods:
        values = (name, ready, status, "0")
        lines.append("".join(value.ljust(width) for value, width in zip(values, widths)) + "10m\n")
    return KubectlGetPodsOutput(lines, source="table")


def applications_listing(status_by_name: dict[str, str]) -> MagicMock:
    """Return a stand-in application list holding the given applications.

    Args:
        status_by_name (dict[str, str]): application name -> status.

    Returns:
        MagicMock: object answering is_in_application_list and get_application(...).get_status().
    """
    listing = MagicMock()
    listing.is_in_application_list.side_effect = lambda name: name in status_by_name
    listing.get_application.side_effect = lambda name: MagicMock(get_status=MagicMock(return_value=status_by_name[name]))
    return listing


@pytest.fixture
def keywords() -> Iterator[NodeFeatureDiscoveryCompatCheckKeywords]:
    """Build the keyword with its SSH-facing collaborators replaced and short retry timings.

    Yields:
        NodeFeatureDiscoveryCompatCheckKeywords: the keyword under test.
    """
    names = ["SystemApplicationEnsureAppliedKeywords", "SystemApplicationListKeywords", "SystemApplicationRemoveKeywords", "KubectlGetPodsKeywords", "KubectlNodesKeywords", "SystemHostListKeywords", "KubectlGetDaemonsetsKeywords", "KubectlWaitPodKeywords"]
    # BaseKeyword wraps every callable attribute of a keyword in its logging hook, so the stand-ins
    # are non-callable objects: they stay plain attributes and keep their mock assertions.
    patchers = [patch(f"{MODULE}.{name}", new=MagicMock(return_value=NonCallableMagicMock())) for name in names]
    patchers += [patch(f"{MODULE}.get_logger"), patch("keywords.base_keyword.get_logger"), patch("framework.validation.validation.get_logger"), patch("framework.validation.validation.time.sleep")]
    patchers += [patch.object(NodeFeatureDiscoveryCompatCheckKeywords, "RECONCILE_TIMEOUT", 0.2), patch.object(NodeFeatureDiscoveryCompatCheckKeywords, "RECONCILE_POLL_INTERVAL", 0)]
    for patcher in patchers:
        patcher.start()
    try:
        yield NodeFeatureDiscoveryCompatCheckKeywords(MagicMock())
    finally:
        for patcher in reversed(patchers):
            patcher.stop()


def test_get_app_status_is_none_when_the_application_is_absent(keywords: NodeFeatureDiscoveryCompatCheckKeywords) -> None:
    """An application missing from the list has no status, and the Kubernetes API is waited for first."""
    keywords.app_list.get_system_application_list.return_value = applications_listing({"other-app": "applied"})
    assert keywords.get_app_status(APP_NAME) is None
    keywords.pods.wait_for_kubernetes_api_available.assert_called_once_with(timeout=600)


def test_get_app_status_returns_the_listed_status(keywords: NodeFeatureDiscoveryCompatCheckKeywords) -> None:
    """A present application reports the status the list shows."""
    keywords.app_list.get_system_application_list.return_value = applications_listing({APP_NAME: "uploaded"})
    assert keywords.get_app_status(APP_NAME) == "uploaded"


def test_ensure_applied_waits_for_the_api_then_uses_the_shared_install_step(keywords: NodeFeatureDiscoveryCompatCheckKeywords) -> None:
    """The upload/apply decision belongs to the shared ensure-applied keyword; this one only adds the API wait."""
    calls = []
    keywords.pods.wait_for_kubernetes_api_available.side_effect = lambda timeout: calls.append("api")
    keywords.app_ensure_applied.ensure_application_applied.side_effect = lambda name, path: calls.append(("ensure", name, path))

    keywords.ensure_applied(APP_NAME, "/helm/node-feature-discovery*.tgz")

    assert calls == ["api", ("ensure", APP_NAME, "/helm/node-feature-discovery*.tgz")]


def test_restore_leaves_an_application_that_was_applied(keywords: NodeFeatureDiscoveryCompatCheckKeywords) -> None:
    """An application applied before the test is not touched, even though it is still applied now."""
    keywords.app_list.get_system_application_list.return_value = applications_listing({APP_NAME: "applied"})
    keywords.restore_baseline(APP_NAME, "applied")
    keywords.app_remove.cleanup_app_if_present.assert_not_called()
    keywords.app_remove.system_application_remove.assert_not_called()


@pytest.mark.parametrize("current_status", ["applied", "apply-failed", "update-failed", "remove-failed"])
def test_restore_removes_then_deletes_what_was_absent_and_is_applied_or_apply_failed(keywords: NodeFeatureDiscoveryCompatCheckKeywords, current_status: str) -> None:
    """An app absent before the test and applied or stuck in apply-failed now is removed, then deleted.

    The timeouts are long enough for the DaemonSet teardown.

    Args:
        keywords (NodeFeatureDiscoveryCompatCheckKeywords): the keyword under test.
        current_status (str): the status the app is left in.
    """
    keywords.app_list.get_system_application_list.return_value = applications_listing({APP_NAME: current_status})

    keywords.restore_baseline(APP_NAME, None)

    keywords.app_remove.system_application_remove_and_delete_app.assert_called_once_with(APP_NAME, force_removal=True, timeout_in_seconds=360, check_interval_in_seconds=60)
    keywords.app_remove.cleanup_app_if_present.assert_not_called()


@pytest.mark.parametrize("current_status", ["uploaded", "upload-failed"])
def test_restore_only_deletes_what_was_absent_and_is_not_applied(keywords: NodeFeatureDiscoveryCompatCheckKeywords, current_status: str) -> None:
    """An app absent before the test that is only uploaded (the apply never ran) is deleted, with no remove first.

    Args:
        keywords (NodeFeatureDiscoveryCompatCheckKeywords): the keyword under test.
        current_status (str): the status the app is left in.
    """
    keywords.app_list.get_system_application_list.return_value = applications_listing({APP_NAME: current_status})

    keywords.restore_baseline(APP_NAME, None)

    keywords.app_remove.cleanup_app_if_present.assert_called_once_with(APP_NAME, force_removal=True, timeout_in_seconds=360, check_interval_in_seconds=60)
    keywords.app_remove.system_application_remove_and_delete_app.assert_not_called()


def test_restore_does_nothing_when_an_absent_baseline_app_is_not_there_now(keywords: NodeFeatureDiscoveryCompatCheckKeywords) -> None:
    """An install that failed at the upload leaves nothing to remove."""
    keywords.app_list.get_system_application_list.return_value = applications_listing({})
    keywords.restore_baseline(APP_NAME, None)
    keywords.app_remove.cleanup_app_if_present.assert_not_called()
    keywords.app_remove.system_application_remove_and_delete_app.assert_not_called()
    keywords.app_remove.system_application_remove.assert_not_called()


@pytest.mark.parametrize("current_status", ["applied", "apply-failed", "update-failed", "remove-failed"])
def test_restore_removes_an_uploaded_baseline_app_that_is_applied_or_apply_failed(keywords: NodeFeatureDiscoveryCompatCheckKeywords, current_status: str) -> None:
    """An uploaded app the test applied, or failed to apply, is removed (not deleted) so it is uploaded as found.

    Args:
        keywords (NodeFeatureDiscoveryCompatCheckKeywords): the keyword under test.
        current_status (str): the status the app is left in.
    """
    keywords.app_list.get_system_application_list.return_value = applications_listing({APP_NAME: current_status})

    keywords.restore_baseline(APP_NAME, "uploaded")

    keywords.app_remove.cleanup_app_if_present.assert_not_called()
    keywords.app_remove.system_application_remove_and_delete_app.assert_not_called()
    (remove_input,) = keywords.app_remove.system_application_remove.call_args.args
    assert remove_input.get_app_name() == APP_NAME
    assert remove_input.get_force_removal() is True
    assert remove_input.get_timeout_in_seconds() == 360
    assert remove_input.get_check_interval_in_seconds() == 60


@pytest.mark.parametrize("current", [{APP_NAME: "uploaded"}, {}])
def test_restore_does_nothing_for_an_uploaded_baseline_that_is_uploaded_or_gone_now(keywords: NodeFeatureDiscoveryCompatCheckKeywords, current: dict[str, str]) -> None:
    """If the test stopped before the apply (or the app is gone), there is nothing to undo.


    Args:
        keywords (NodeFeatureDiscoveryCompatCheckKeywords): the keyword under test.
        current (dict[str, str]): the application list as the teardown finds it.
    """
    keywords.app_list.get_system_application_list.return_value = applications_listing(current)
    keywords.restore_baseline(APP_NAME, "uploaded")
    keywords.app_remove.system_application_remove.assert_not_called()
    keywords.app_remove.cleanup_app_if_present.assert_not_called()
    keywords.app_remove.system_application_remove_and_delete_app.assert_not_called()


@pytest.mark.parametrize("baseline_status", [None, "uploaded"])
@pytest.mark.parametrize("current_status", ["uploading", "applying", "updating", "removing", "deleting"])
def test_restore_leaves_an_application_whose_operation_is_still_running(keywords: NodeFeatureDiscoveryCompatCheckKeywords, baseline_status: str | None, current_status: str) -> None:
    """The platform rejects a remove or a delete while an operation runs, so nothing is sent.

    Args:
        keywords (NodeFeatureDiscoveryCompatCheckKeywords): the keyword under test.
        baseline_status (str | None): the status before the test (absent or uploaded).
        current_status (str): the in-progress status the app is in at teardown.
    """
    keywords.app_list.get_system_application_list.return_value = applications_listing({APP_NAME: current_status})

    keywords.restore_baseline(APP_NAME, baseline_status)

    keywords.app_remove.system_application_remove.assert_not_called()
    keywords.app_remove.system_application_remove_and_delete_app.assert_not_called()
    keywords.app_remove.cleanup_app_if_present.assert_not_called()


def set_node_labels(keywords: NodeFeatureDiscoveryCompatCheckKeywords, labels_by_host: dict[str, dict[str, str]]) -> None:
    """Make the node keyword return the given labels per host.

    Args:
        keywords (NodeFeatureDiscoveryCompatCheckKeywords): the keyword under test.
        labels_by_host (dict[str, dict[str, str]]): host name -> label key/value pairs.
    """
    keywords.nodes.get_node_labels.side_effect = lambda host: KubectlNodeLabelsOutput(labels_by_host[host])


def test_stable_labels_keep_only_feature_node_keys_without_the_ignored_ones(keywords: NodeFeatureDiscoveryCompatCheckKeywords) -> None:
    """Only feature.node labels are kept and the ignored keys are dropped."""
    set_node_labels(keywords, {"controller-0": {f"{PREFIX}cpu-model.family": "6", f"{PREFIX}rdma.available": "true", "kubernetes.io/hostname": "controller-0"}})
    stable = keywords.get_stable_feature_labels(["controller-0"], frozenset({f"{PREFIX}rdma.available"}))
    assert stable == {"controller-0": {f"{PREFIX}cpu-model.family"}}


def test_baseline_capture_returns_the_labels_of_every_node(keywords: NodeFeatureDiscoveryCompatCheckKeywords) -> None:
    """With no expectation, every node having a label is enough, and the captured set is returned."""
    set_node_labels(keywords, {"controller-0": {f"{PREFIX}a": "1"}, "controller-1": {f"{PREFIX}b": "1", f"{PREFIX}c": "1"}})
    captured = keywords.wait_for_feature_labels(["controller-0", "controller-1"])
    assert captured == {"controller-0": {f"{PREFIX}a"}, "controller-1": {f"{PREFIX}b", f"{PREFIX}c"}}


def test_baseline_capture_fails_when_a_node_has_no_feature_label(keywords: NodeFeatureDiscoveryCompatCheckKeywords) -> None:
    """A node with no stable feature label cannot be captured as a baseline."""
    set_node_labels(keywords, {"controller-0": {f"{PREFIX}a": "1"}, "controller-1": {"kubernetes.io/hostname": "controller-1"}})
    with pytest.raises(TimeoutError):
        keywords.wait_for_feature_labels(["controller-0", "controller-1"])


def test_comparison_accepts_extra_labels_and_ignores_the_excluded_ones(keywords: NodeFeatureDiscoveryCompatCheckKeywords) -> None:
    """Extra keys are fine, and an ignored key missing afterwards is not a failure."""
    ignored = frozenset({f"{PREFIX}rdma.available"})
    expected = {"controller-0": {f"{PREFIX}a"}}
    set_node_labels(keywords, {"controller-0": {f"{PREFIX}a": "1", f"{PREFIX}new-in-newer-nfd": "1"}})
    assert keywords.wait_for_feature_labels(["controller-0"], expected=expected, ignored_labels=ignored) == {"controller-0": {f"{PREFIX}a", f"{PREFIX}new-in-newer-nfd"}}


def test_comparison_fails_when_a_baseline_label_is_not_advertised_again(keywords: NodeFeatureDiscoveryCompatCheckKeywords) -> None:
    """A baseline key that never comes back fails the check."""
    expected = {"controller-0": {f"{PREFIX}a", f"{PREFIX}b"}}
    set_node_labels(keywords, {"controller-0": {f"{PREFIX}a": "1"}})
    with pytest.raises(TimeoutError):
        keywords.wait_for_feature_labels(["controller-0"], expected=expected)


def test_comparison_retries_until_the_missing_label_is_republished(keywords: NodeFeatureDiscoveryCompatCheckKeywords) -> None:
    """NFD republishes a label some time after the worker starts, so a late label passes."""
    expected = {"controller-0": {f"{PREFIX}a", f"{PREFIX}b"}}
    reads = [{f"{PREFIX}a": "1"}, {f"{PREFIX}a": "1", f"{PREFIX}b": "1"}]
    keywords.nodes.get_node_labels.side_effect = lambda host: KubectlNodeLabelsOutput(reads.pop(0) if len(reads) > 1 else reads[0])
    assert keywords.wait_for_feature_labels(["controller-0"], expected=expected) == {"controller-0": {f"{PREFIX}a", f"{PREFIX}b"}}


def set_nfd(keywords: NodeFeatureDiscoveryCompatCheckKeywords, master: list[tuple[str, str, str]], scheduled: tuple[str, ...], ready: dict[str, dict], hosts: dict[str, str]) -> None:
    """Make the master pod read, the DaemonSet scheduling, its readiness wait and the host list answer.

    Args:
        keywords (NodeFeatureDiscoveryCompatCheckKeywords): the keyword under test.
        master (list[tuple[str, str, str]]): (name, ready, status) of the nfd-master pods.
        scheduled (tuple[str, ...]): the nodes the worker DaemonSet is scheduled on.
        ready (dict[str, dict]): the ready worker pods by node, as the DaemonSet wait returns them.
        hosts (dict[str, str]): host name -> "administrative/operational/availability".
    """
    keywords.pods.get_pods.side_effect = lambda namespace, label: build_pods_output(master)
    keywords.daemonsets.get_daemonset_workload.return_value = MagicMock(get_matching_nodes=MagicMock(return_value=scheduled))
    keywords.wait_pods.wait_for_daemonset_ready.return_value = ready
    states = {name: state.split("/") for name, state in hosts.items()}
    host_objects = [MagicMock(get_host_name=MagicMock(return_value=name), get_administrative=MagicMock(return_value=s[0]), get_operational=MagicMock(return_value=s[1]), get_availability=MagicMock(return_value=s[2])) for name, s in states.items()]
    keywords.hosts.get_system_host_list.return_value.get_hosts.return_value = host_objects


UNLOCKED = "unlocked/enabled/available"
LOCKED = "locked/disabled/online"
MASTER_READY = [("nfd-master-1", "1/1", "Running")]


def test_nfd_is_ready_with_a_master_and_a_worker_on_every_scheduled_node(keywords: NodeFeatureDiscoveryCompatCheckKeywords) -> None:
    """The worker DaemonSet is waited for by name in the NFD namespace and its ready nodes are returned."""
    set_nfd(keywords, MASTER_READY, ("controller-0", "controller-1"), {"controller-1": {}, "controller-0": {}}, {"controller-0": UNLOCKED, "controller-1": UNLOCKED})
    assert keywords.wait_for_nfd_ready(NAMESPACE) == ["controller-0", "controller-1"]
    assert keywords.wait_pods.wait_for_daemonset_ready.call_args.args == (NAMESPACE, "node-feature-discovery-worker")
    assert {call.kwargs["namespace"] for call in keywords.pods.get_pods.call_args_list} == {NAMESPACE}


def test_a_locked_host_that_the_daemonset_does_not_schedule_on_is_not_waited_for(keywords: NodeFeatureDiscoveryCompatCheckKeywords) -> None:
    """A host that is in the host list but not among the ready worker nodes does not fail the wait."""
    set_nfd(keywords, MASTER_READY, ("controller-0",), {"controller-0": {}}, {"controller-0": UNLOCKED, "controller-1": LOCKED})
    assert keywords.wait_for_nfd_ready(NAMESPACE) == ["controller-0"]


def test_nfd_is_not_ready_without_a_ready_master(keywords: NodeFeatureDiscoveryCompatCheckKeywords) -> None:
    """No ready nfd-master fails even when the workers are ready."""
    set_nfd(keywords, [("nfd-master-1", "0/1", "Running")], ("controller-0",), {"controller-0": {}}, {"controller-0": UNLOCKED})
    with pytest.raises(TimeoutError):
        keywords.wait_for_nfd_ready(NAMESPACE)
    keywords.wait_pods.wait_for_daemonset_ready.assert_not_called()


def test_nfd_ready_fails_when_no_node_is_scheduled_and_names_the_host_states(keywords: NodeFeatureDiscoveryCompatCheckKeywords) -> None:
    """With no node the worker is scheduled on, the failure names the state of every host and nothing is waited for."""
    set_nfd(keywords, MASTER_READY, (), {}, {"controller-0": LOCKED, "controller-1": "unlocked/disabled/degraded"})
    with patch("framework.validation.validation.get_logger") as validation_logger, pytest.raises(Exception, match="Validation Failed"):
        keywords.wait_for_nfd_ready(NAMESPACE)
    logged = " ".join(str(call.args[0]) for call in validation_logger.return_value.log_error.call_args_list)
    assert "controller-0: locked/disabled/online, controller-1: unlocked/disabled/degraded" in logged
    keywords.wait_pods.wait_for_daemonset_ready.assert_not_called()


def test_nfd_ready_failure_reads_none_for_an_empty_host_list(keywords: NodeFeatureDiscoveryCompatCheckKeywords) -> None:
    """With no host listed at all the failure says that no host was seen."""
    set_nfd(keywords, MASTER_READY, (), {}, {})
    with patch("framework.validation.validation.get_logger") as validation_logger, pytest.raises(Exception, match="Validation Failed"):
        keywords.wait_for_nfd_ready(NAMESPACE)
    assert "hosts seen (administrative/operational/availability): none" in " ".join(str(call.args[0]) for call in validation_logger.return_value.log_error.call_args_list)


def test_nfd_ready_fails_when_a_worker_node_is_not_in_the_host_list(keywords: NodeFeatureDiscoveryCompatCheckKeywords) -> None:
    """The returned nodes must be a subset of the host list names."""
    set_nfd(keywords, MASTER_READY, ("controller-0", "stranger"), {"controller-0": {}, "stranger": {}}, {"controller-0": UNLOCKED})
    with pytest.raises(Exception, match="Validation Failed"):
        keywords.wait_for_nfd_ready(NAMESPACE)


def test_nfd_ready_requires_the_baseline_nodes_among_the_ready_nodes(keywords: NodeFeatureDiscoveryCompatCheckKeywords) -> None:
    """A baseline node that has no ready worker any more fails, an extra node does not."""
    hosts = {"controller-0": UNLOCKED, "controller-1": UNLOCKED}
    set_nfd(keywords, MASTER_READY, ("controller-0",), {"controller-0": {}}, hosts)
    with pytest.raises(Exception, match="Validation Failed"):
        keywords.wait_for_nfd_ready(NAMESPACE, required_nodes=["controller-0", "controller-1"])
    set_nfd(keywords, MASTER_READY, ("controller-0", "controller-1"), {"controller-0": {}, "controller-1": {}}, hosts)
    assert keywords.wait_for_nfd_ready(NAMESPACE, required_nodes=["controller-0"]) == ["controller-0", "controller-1"]


def test_label_wait_survives_a_failed_kubectl_read(keywords: NodeFeatureDiscoveryCompatCheckKeywords) -> None:
    """A kubectl read that fails while the API restarts is retried, and the next good read passes."""
    good = KubectlNodeLabelsOutput({f"{PREFIX}a": "1"})
    reads = [AssertionError("Return code was 1"), ValueError("not json"), good]
    keywords.nodes.get_node_labels.side_effect = lambda host: (_ for _ in ()).throw(reads.pop(0)) if len(reads) > 1 else reads[0]
    assert keywords.wait_for_feature_labels(["controller-0"]) == {"controller-0": {f"{PREFIX}a"}}


def test_nfd_ready_wait_survives_a_failed_kubectl_read(keywords: NodeFeatureDiscoveryCompatCheckKeywords) -> None:
    """A master pod read that fails while the API restarts is retried, and the next good read passes."""
    set_nfd(keywords, MASTER_READY, ("controller-0",), {"controller-0": {}}, {"controller-0": UNLOCKED})
    failures = [AssertionError("Return code was 1")]

    def get_pods(namespace: str, label: str) -> KubectlGetPodsOutput:
        if failures:
            raise failures.pop(0)
        return build_pods_output(MASTER_READY)

    keywords.pods.get_pods.side_effect = get_pods
    assert keywords.wait_for_nfd_ready(NAMESPACE) == ["controller-0"]
    assert not failures
