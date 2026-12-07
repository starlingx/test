"""Scheduling and complete readiness checks without a live Kubernetes cluster."""

import json
from copy import deepcopy

import pytest

from keywords.k8s.pods.object.daemonset_workload_output import DaemonSetWorkloadOutput
from keywords.k8s.pods.object.kubectl_get_pods_output import KubectlGetPodsOutput


@pytest.fixture
def workload():
    """Provide one eligible worker and one node excluded by the rendered selector."""
    ds = {"metadata": {"uid": "ds", "generation": 1}, "status": {"observedGeneration": 1, "desiredNumberScheduled": 1, "currentNumberScheduled": 1, "updatedNumberScheduled": 1, "numberReady": 1, "numberAvailable": 1}, "spec": {"template": {"spec": {"nodeSelector": {"exporter": "true"}}}}}
    nodes = [{"metadata": {"name": "worker-0", "labels": {"exporter": "true"}}}, {"metadata": {"name": "controller-0"}}]
    return DaemonSetWorkloadOutput(ds, nodes)


@pytest.fixture
def pod():
    """Provide one ready pod owned by the expected DaemonSet."""
    return {"metadata": {"uid": "pod", "labels": {"controller-revision-hash": "revision-1"}, "ownerReferences": [{"uid": "ds", "controller": True}]}, "spec": {"nodeName": "worker-0", "containers": [{"name": "exporter"}]}, "status": {"phase": "Running", "conditions": [{"type": "Ready", "status": "True"}], "containerStatuses": [{"name": "exporter", "ready": True, "restartCount": 0, "state": {"running": {}}}]}}


def _pods_output(pods: list[dict]) -> KubectlGetPodsOutput:
    """Build the JSON pods output that get_pods_json returns for these records."""
    return KubectlGetPodsOutput(json.dumps({"items": pods}), source="json")


def test_exact_coverage(workload, pod):
    """Ready pods do not define expected coverage; scheduling does."""
    assert workload.get_eligible_nodes() == ("worker-0",)
    assert workload.get_ready_pods([pod]) == {"worker-0": pod}
    assert workload.get_ready_pods([]) == {}
    assert workload.get_ready_pods([pod, deepcopy(pod)]) == {}


def test_ready_pod_names_follow_the_ready_pod_checks(workload, pod):
    """get_ready_pod_names returns the names of exactly the pods get_ready_pods accepts."""
    pod["metadata"]["name"] = "exporter-abc"
    assert workload.get_ready_pod_names(_pods_output([pod])) == ["exporter-abc"]
    assert workload.get_ready_pod_names(_pods_output([])) == []
    assert workload.get_ready_pod_names(_pods_output([pod, deepcopy(pod)])) == []


@pytest.mark.parametrize("change", ["terminating", "missing_status", "not_ready", "wrong_owner", "wrong_node"])
def test_unready_pods(workload, pod, change):
    """Reject stale or incomplete readiness evidence."""
    if change == "terminating":
        pod["metadata"]["deletionTimestamp"] = "now"
    elif change == "missing_status":
        pod["status"]["containerStatuses"] = []
    elif change == "not_ready":
        pod["status"]["containerStatuses"][0]["ready"] = False
    elif change == "wrong_node":
        pod["spec"]["nodeName"] = "controller-0"
    else:
        pod["metadata"]["ownerReferences"] = []
        with pytest.raises(ValueError):
            workload.get_ready_pods([pod])
        with pytest.raises(ValueError):
            workload.get_ready_pod_names(_pods_output([pod]))
        return
    assert workload.get_ready_pods([pod]) == {}
    assert workload.get_ready_pod_names(_pods_output([pod])) == []


def test_no_eligible_nodes_and_unsupported_affinity(workload):
    """Unsupported/empty coverage fails explicitly instead of passing vacuously."""
    workload.daemonset["spec"]["template"]["spec"]["affinity"] = {"nodeAffinity": {"required": "unknown"}}
    with pytest.raises(ValueError):
        workload.get_eligible_nodes()
    workload.daemonset["spec"]["template"]["spec"] = {"nodeSelector": {"missing": "true"}}
    with pytest.raises(ValueError):
        workload.get_eligible_nodes()


def test_taint_toleration(workload):
    """Explicit NoSchedule taints require matching rendered tolerations."""
    workload.nodes[0]["spec"] = {"taints": [{"key": "dedicated", "value": "metrics", "effect": "NoSchedule"}]}
    with pytest.raises(ValueError):
        workload.get_eligible_nodes()
    workload.daemonset["spec"]["template"]["spec"]["tolerations"] = [{"key": "dedicated", "value": "metrics", "effect": "NoSchedule"}]
    assert workload.get_eligible_nodes() == ("worker-0",)


@pytest.mark.parametrize("change", ["image", "configuration"])
def test_previous_template_is_not_ready(workload, pod, change):
    """Ready old pods must not satisfy a new image or configuration rollout."""
    workload.daemonset["metadata"]["generation"] = 2
    workload.daemonset["spec"]["template"]["spec"]["containers"] = [{"name": "exporter", "image": "exporter:new" if change == "image" else "exporter:unchanged", "env": [{"name": "SETTING", "value": "new"}]}]
    workload.daemonset["status"]["updatedNumberScheduled"] = 0
    assert workload.get_ready_pods([pod]) == {}
    workload.daemonset["status"]["observedGeneration"] = 2
    assert workload.get_ready_pods([pod]) == {}
    workload.daemonset["status"]["updatedNumberScheduled"] = 1
    pod["metadata"]["labels"]["controller-revision-hash"] = "revision-2"
    assert workload.get_ready_pods([pod]) == {"worker-0": pod}


@pytest.mark.parametrize("field", ["desiredNumberScheduled", "currentNumberScheduled", "updatedNumberScheduled", "numberReady", "numberAvailable", "observedGeneration"])
def test_incomplete_controller_status_keeps_waiting(workload, pod, field):
    """Missing controller evidence must not count as a completed rollout."""
    workload.daemonset["status"].pop(field)
    assert workload.get_ready_pods([pod]) == {}


def test_mixed_pod_revisions_keep_waiting(workload, pod):
    """A mixed pod snapshot cannot establish readiness for the current template."""
    workload.nodes.append({"metadata": {"name": "worker-1", "labels": {"exporter": "true"}}})
    for field in ("desiredNumberScheduled", "currentNumberScheduled", "updatedNumberScheduled", "numberReady", "numberAvailable"):
        workload.daemonset["status"][field] = 2
    second_pod = deepcopy(pod)
    second_pod["metadata"].update(uid="pod-2", labels={"controller-revision-hash": "revision-2"})
    second_pod["spec"]["nodeName"] = "worker-1"
    assert workload.get_ready_pods([pod, second_pod]) == {}
    pod["metadata"]["labels"]["controller-revision-hash"] = "revision-2"
    assert set(workload.get_ready_pods([pod, second_pod])) == {"worker-0", "worker-1"}


def test_missing_pod_revision_keeps_waiting(workload, pod):
    """Ready and owned pods still require rollout identity."""
    pod["metadata"].pop("labels")
    assert workload.get_ready_pods([pod]) == {}


def test_matching_nodes_allows_pending_labels_without_changing_strict_api(workload):
    """Empty matching evidence is pending only for callers choosing that API."""
    workload.daemonset["spec"]["template"]["spec"]["nodeSelector"] = {"pending": "enabled"}
    assert workload.get_matching_nodes() == ()
    with pytest.raises(ValueError, match="No eligible"):
        workload.get_eligible_nodes()
    workload.daemonset["spec"]["template"]["spec"]["affinity"] = {"unsupported": True}
    with pytest.raises(ValueError, match="unsupported affinity"):
        workload.get_matching_nodes()
