"""node-feature-discovery platform-upgrade compatibility keywords.

node-feature-discovery (NFD) is an upstream application that is not part of the platform install
baseline, so the upgrade/rollback compatibility test must be able to install it first when it is
not already present. This keyword provides that install-if-missing step and the functional checks
the test uses to decide whether NFD is healthy before, during, and after the platform upgrade.

The application is updated in place by the platform during deploy activate; it is not removed
first. The functional signal verified here is what NFD exists to do: the nfd-master is ready, an
nfd-worker pod is ready on every node the worker DaemonSet is scheduled on, and every node still
advertises the feature.node.* labels it advertised at baseline. Labels are compared as a set (the
baseline keys must all still be present) rather than by count, because the number of labels differs
per node and a newer NFD may legitimately publish additional ones.
"""

from framework.exceptions.keyword_exception import KeywordException
from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from framework.validation.validation import validate_equals, validate_equals_with_retry, validate_not_equals
from keywords.base_keyword import BaseKeyword
from keywords.cloud_platform.system.application.object.system_application_remove_input import SystemApplicationRemoveInput
from keywords.cloud_platform.system.application.object.system_application_status_enum import SystemApplicationStatusEnum
from keywords.cloud_platform.system.application.system_application_ensure_applied_keywords import SystemApplicationEnsureAppliedKeywords
from keywords.cloud_platform.system.application.system_application_list_keywords import SystemApplicationListKeywords
from keywords.cloud_platform.system.application.system_application_remove_keywords import SystemApplicationRemoveKeywords
from keywords.cloud_platform.system.host.system_host_list_keywords import SystemHostListKeywords
from keywords.k8s.daemonsets.kubectl_get_daemonsets_keywords import KubectlGetDaemonsetsKeywords
from keywords.k8s.node.kubectl_nodes_keywords import KubectlNodesKeywords
from keywords.k8s.pods.kubectl_get_pods_keywords import KubectlGetPodsKeywords
from keywords.k8s.pods.kubectl_wait_pod_keywords import KubectlWaitPodKeywords


class NodeFeatureDiscoveryCompatCheckKeywords(BaseKeyword):
    """Install-if-missing, baseline restore and functional checks for the NFD upgrade/rollback test."""

    # The master/worker pods and the node labels are reconciled by NFD after the app reports
    # applied (and again after every host reboot during an upgrade), so the checks are retried.
    RECONCILE_TIMEOUT = 600
    RECONCILE_POLL_INTERVAL = 15

    # Removing NFD tears down its DaemonSet pods, which takes longer than the default remove
    # timeout of the remove keyword (the NFD regression test uses the same values).
    REMOVE_TIMEOUT = 360
    REMOVE_POLL_INTERVAL = 60

    # Statuses an application the test installed or updated can be left in, from which it has to be
    # removed before it can be deleted or returned to uploaded.
    REMOVE_FIRST_STATUSES = (
        SystemApplicationStatusEnum.APPLIED.value,
        SystemApplicationStatusEnum.APPLY_FAILED.value,
        SystemApplicationStatusEnum.UPDATE_FAILED.value,
        SystemApplicationStatusEnum.REMOVE_FAILED.value,
    )

    # Statuses of an operation that is still running: the platform rejects a remove or a delete
    # while one of them lasts, so the cleanup leaves the application alone and logs it.
    IN_PROGRESS_STATUSES = (
        SystemApplicationStatusEnum.UPLOADING.value,
        SystemApplicationStatusEnum.APPLYING.value,
        SystemApplicationStatusEnum.UPDATING.value,
        SystemApplicationStatusEnum.REMOVING.value,
        SystemApplicationStatusEnum.DELETING.value,
    )

    # Right after a controller reboot or swact the application API briefly rejects operations
    # ("Kubernetes endpoints are not accessible"), so it is waited for before touching the app.
    KUBERNETES_API_TIMEOUT = 600

    FEATURE_NODE_LABEL_PREFIX = "feature.node"

    # The only DaemonSet in the NFD namespace: the nfd-master and nfd-gc run as Deployments.
    WORKER_DAEMONSET = "node-feature-discovery-worker"

    # A kubectl read fails with a non-zero return code (an assertion on it) or with unreadable
    # output while the kube-apiserver restarts after a swact or a host reboot. The retried checks
    # treat that as "not ready yet", like the pod health wait of the application health keywords.
    TRANSIENT_READ_ERRORS = (AssertionError, KeywordException, ValueError)

    def __init__(self, ssh_connection: SSHConnection):
        """Instantiate the keyword.

        Args:
            ssh_connection(SSHConnection): active-controller SSH connection the system/kubectl
                commands run against.

        """
        self.ssh_connection = ssh_connection
        self.app_ensure_applied = SystemApplicationEnsureAppliedKeywords(ssh_connection)
        self.app_list = SystemApplicationListKeywords(ssh_connection)
        self.app_remove = SystemApplicationRemoveKeywords(ssh_connection)
        self.pods = KubectlGetPodsKeywords(ssh_connection)
        self.nodes = KubectlNodesKeywords(ssh_connection)
        self.hosts = SystemHostListKeywords(ssh_connection)
        self.daemonsets = KubectlGetDaemonsetsKeywords(ssh_connection)
        self.wait_pods = KubectlWaitPodKeywords(ssh_connection)

    def get_app_status(self, app_name: str) -> str | None:
        """Return the status the application has now, or None when it is not present.

        Args:
            app_name(str): the platform application name, e.g. "node-feature-discovery".

        Returns:
            str | None: the application status (for example "applied" or "uploaded"), or None
                when the application is not in the application list.

        """
        self.pods.wait_for_kubernetes_api_available(timeout=self.KUBERNETES_API_TIMEOUT)
        applications = self.app_list.get_system_application_list()
        if not applications.is_in_application_list(app_name):
            return None
        return applications.get_application(app_name).get_status()

    def ensure_applied(self, app_name: str, tar_file_path: str) -> None:
        """Ensure node-feature-discovery is applied, installing it first if it is absent.

        The step is idempotent so the test can run on a lab where NFD is already installed,
        already applied, or not present at all. The upload/apply decision itself is the shared
        ensure-applied keyword: applied -> nothing to do, present but not applied -> apply,
        absent -> upload the staged tarball, then apply.

        Args:
            app_name(str): the platform application name, e.g. "node-feature-discovery".
            tar_file_path(str): path (glob allowed) to the staged .tgz on the controller, used
                only when the application still has to be uploaded.

        """
        self.pods.wait_for_kubernetes_api_available(timeout=self.KUBERNETES_API_TIMEOUT)
        self.app_ensure_applied.ensure_application_applied(app_name, tar_file_path)

    def restore_baseline(self, app_name: str, baseline_status: str | None) -> None:
        """Return the application to the state it had before the test touched it.

        Works from the status read before the install and from the status the application has
        now, so it is safe to call on any exit path, including a test that stopped half-way
        through the install. An application that is applied, or stuck in apply-failed,
        update-failed or remove-failed, has to be removed first; one that is only uploaded (or
        upload-failed) is deleted without a remove.

          - it was applied -> left as it is.
          - it was present, not applied (uploaded) -> if it has to be removed first now it is
            removed again, so it is uploaded as found; otherwise there is nothing to undo.
          - it was absent -> if it is present now it is removed (when it has to be) and
            deleted; nothing otherwise.

        An application whose operation is still running (uploading, applying, updating, removing,
        deleting) is not touched and is logged, because the platform rejects a remove or a delete
        in those states; it stays on the lab for the caller to clear.

        Args:
            app_name(str): the platform application name, e.g. "node-feature-discovery".
            baseline_status(str | None): the status from get_app_status before the install, or
                None when the application was absent.

        """
        if baseline_status == SystemApplicationStatusEnum.APPLIED.value:
            get_logger().log_info(f"{app_name} was applied before the test; leaving it as found")
            return

        current_status = self.get_app_status(app_name)
        if current_status is None:
            get_logger().log_info(f"{app_name} is not present now; nothing to undo")
            return

        if current_status in self.IN_PROGRESS_STATUSES:
            get_logger().log_warning(f"{app_name} is {current_status} now, an operation still in progress; leaving it on the lab as it is")
            return

        needs_remove = current_status in self.REMOVE_FIRST_STATUSES

        if baseline_status is None:
            get_logger().log_info(f"{app_name} was absent before the test and is {current_status} now; removing what the test installed")
            if needs_remove:
                self.app_remove.system_application_remove_and_delete_app(app_name, force_removal=True, timeout_in_seconds=self.REMOVE_TIMEOUT, check_interval_in_seconds=self.REMOVE_POLL_INTERVAL)
            else:
                self.app_remove.cleanup_app_if_present(app_name, force_removal=True, timeout_in_seconds=self.REMOVE_TIMEOUT, check_interval_in_seconds=self.REMOVE_POLL_INTERVAL)
            return

        if not needs_remove:
            get_logger().log_info(f"{app_name} was {baseline_status} before the test and is {current_status} now; nothing to undo")
            return

        get_logger().log_info(f"{app_name} was {baseline_status} before the test and is {current_status} now; removing it")
        remove_input = SystemApplicationRemoveInput()
        remove_input.set_app_name(app_name)
        remove_input.set_force_removal(True)
        remove_input.set_timeout_in_seconds(self.REMOVE_TIMEOUT)
        remove_input.set_check_interval_in_seconds(self.REMOVE_POLL_INTERVAL)
        self.app_remove.system_application_remove(remove_input)

    def get_stable_feature_labels(self, host_names: list[str], ignored_labels: frozenset[str] = frozenset()) -> dict[str, set[str]]:
        """Return each node's feature.node label keys, without the ignored ones.

        Args:
            host_names(list[str]): the nodes to read.
            ignored_labels(frozenset[str]): label keys to leave out, because they are not stable
                across the change the caller is exercising.

        Returns:
            dict[str, set[str]]: host name -> set of stable feature.node label keys.

        """
        labels: dict[str, set[str]] = {}
        for host_name in host_names:
            keys = self.nodes.get_node_labels(host_name).get_keys_by_prefix(self.FEATURE_NODE_LABEL_PREFIX)
            labels[host_name] = set(keys) - ignored_labels
        return labels

    def wait_for_feature_labels(self, host_names: list[str], expected: dict[str, set[str]] | None = None, ignored_labels: frozenset[str] = frozenset()) -> dict[str, set[str]]:
        """Wait until every node advertises feature labels, and at least the expected ones.

        With no expected set (the baseline) the check is that every node advertises at least one
        stable feature label, and that set is returned so the caller can compare against it later.
        With an expected set, every baseline key must be present again on its node; extra keys are
        allowed because a different NFD version may publish more labels.

        Args:
            host_names(list[str]): the nodes to check.
            expected(dict[str, set[str]] | None): baseline label keys per node, or None to capture.
            ignored_labels(frozenset[str]): label keys left out of both the capture and the
                comparison, because they are not stable across the change being exercised.

        Returns:
            dict[str, set[str]]: the label keys read on the last (successful) poll.

        """
        last: dict[str, set[str]] = {}

        def labels_ok() -> bool:
            last.clear()
            try:
                last.update(self.get_stable_feature_labels(host_names, ignored_labels))
            except self.TRANSIENT_READ_ERRORS as error:
                get_logger().log_info(f"node labels could not be read, will retry: {error}")
                return False
            for host_name in host_names:
                current = last[host_name]
                required = expected[host_name] if expected is not None else set()
                missing = required - current
                if not current or missing:
                    get_logger().log_info(f"{host_name}: {len(current)} feature labels, missing {sorted(missing)}")
                    return False
            return True

        validate_equals_with_retry(
            labels_ok,
            True,
            "every node advertises its node-feature-discovery labels",
            timeout=self.RECONCILE_TIMEOUT,
            polling_sleep_time=self.RECONCILE_POLL_INTERVAL,
        )
        return dict(last)

    def wait_for_nfd_ready(self, namespace: str, required_nodes: list[str] | None = None) -> list[str]:
        """Wait until nfd-master is ready and an nfd-worker is ready on every node it is scheduled on.

        The nodes come from the nfd-worker DaemonSet's own scheduling, not from the host list: a
        host the DaemonSet does not schedule on (for example a locked host, which carries a taint
        the worker does not tolerate) is not expected to run a worker. The DaemonSet only exists
        once NFD is applied, so this check cannot run before the install.

        Args:
            namespace(str): the NFD namespace, e.g. "node-feature-discovery".
            required_nodes(list[str] | None): nodes that must be among the ready worker nodes, for
                the phases after the baseline; None at the baseline.

        Returns:
            list[str]: the sorted names of the nodes with a ready nfd-worker.

        """
        hosts = self.hosts.get_system_host_list().get_hosts()
        host_names = {host.get_host_name() for host in hosts}
        host_states = ", ".join(f"{host.get_host_name()}: {host.get_administrative()}/{host.get_operational()}/{host.get_availability()}" for host in hosts)
        scheduled_nodes = self.daemonsets.get_daemonset_workload(namespace, self.WORKER_DAEMONSET).get_matching_nodes()
        validate_not_equals(len(scheduled_nodes), 0, f"at least one node the nfd-worker is scheduled on; hosts seen (administrative/operational/availability): {host_states or 'none'}")

        def master_ready() -> bool:
            try:
                return self._ready_count(namespace, "role=master") >= 1
            except self.TRANSIENT_READ_ERRORS as error:
                get_logger().log_info(f"nfd pods could not be read, will retry: {error}")
                return False

        validate_equals_with_retry(master_ready, True, "nfd-master is ready", timeout=self.RECONCILE_TIMEOUT, polling_sleep_time=self.RECONCILE_POLL_INTERVAL)
        ready_pods = self.wait_pods.wait_for_daemonset_ready(namespace, self.WORKER_DAEMONSET, timeout=self.RECONCILE_TIMEOUT, polling_sleep_time=self.RECONCILE_POLL_INTERVAL)
        worker_nodes = sorted(ready_pods)

        validate_equals(set(worker_nodes) <= host_names, True, f"the nfd-worker nodes {worker_nodes} are all in the host list")
        validate_equals(set(required_nodes or []) <= set(worker_nodes), True, f"the nfd-worker is ready on the baseline nodes {required_nodes}, ready on {worker_nodes}")
        return worker_nodes

    def _ready_count(self, namespace: str, label: str) -> int:
        """Return how many pods matching the label are Ready in the namespace.

        Args:
            namespace(str): the NFD namespace.
            label(str): label selector, e.g. "role=master".

        Returns:
            int: the number of ready pods.

        """
        return sum(1 for pod in self.pods.get_pods(namespace=namespace, label=label).get_pods() if pod.is_ready())
