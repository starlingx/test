from framework.exceptions.keyword_exception import KeywordException
from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from keywords.base_keyword import BaseKeyword
from keywords.k8s.pods.kubectl_get_pods_keywords import KubectlGetPodsKeywords
from keywords.kpi.object.running_pod_snapshot_object import RunningPodSnapshotObject
from keywords.system_test.robustness_pod_keywords import RobustnessPodKeywords


class RunningPodRecoveryKeywords(BaseKeyword):
    """Keywords that compare Running pods before and after a disruptive operation, such as a Dead Office Recovery.

    Grouping by owner and the wait for the Running count use RobustnessPodKeywords, so this class only adds
    the per-owner snapshot and the logging of owners that changed.
    """

    def __init__(self, ssh_connection: SSHConnection):
        """Constructor.

        Args:
            ssh_connection (SSHConnection): SSH connection to the active controller.
        """
        self.ssh_connection = ssh_connection
        self.robustness_pod_keywords = RobustnessPodKeywords(ssh_connection)

    def get_running_pod_snapshot(self) -> RunningPodSnapshotObject:
        """Take a snapshot of the pods in Running status, in all namespaces, grouped by owner.

        Pods are grouped by "<namespace>/<owner prefix>" with RobustnessPodKeywords.get_pod_owner_prefix(). That
        prefix can be coarse, for example "calico-node-x" and "calico-kube-controllers-y" may both group under
        "kube-system/calico", so comparing two snapshots shows where the Running count changed, not the exact pod.

        Returns:
            RunningPodSnapshotObject: Running pod count per owner.
        """
        pods = KubectlGetPodsKeywords(self.ssh_connection).get_pods_all_namespaces().get_pods()
        owner_counts = {}
        for pod in pods:
            if pod.get_status() != "Running":
                continue
            owner = f"{pod.get_namespace()}/{self.robustness_pod_keywords.get_pod_owner_prefix(pod.get_name())}"
            owner_counts[owner] = owner_counts.get(owner, 0) + 1
        return RunningPodSnapshotObject(owner_counts)

    def wait_for_running_pods_restored_and_log_differences(self, baseline: RunningPodSnapshotObject, timeout: int = 3600, check_interval: int = 15) -> RunningPodSnapshotObject:
        """Wait until the Running pod count reaches a baseline snapshot, then log which owners changed.

        Uses RobustnessPodKeywords.wait_for_running_pod_count_restored() for the wait. Whether the wait passes or
        times out, the owners that have fewer or more Running pods than in the baseline are logged.

        Args:
            baseline (RunningPodSnapshotObject): Snapshot taken before the operation.
            timeout (int): Maximum time to wait in seconds.
            check_interval (int): Seconds between polls.

        Returns:
            RunningPodSnapshotObject: Snapshot taken once the baseline count was restored.

        Raises:
            KeywordException: If the baseline is not restored within timeout.
        """
        try:
            self.robustness_pod_keywords.wait_for_running_pod_count_restored(baseline.get_running_count(), timeout=timeout, check_interval=check_interval)
        except KeywordException:
            self._log_running_pod_differences(baseline, self.get_running_pod_snapshot())
            raise

        current = self.get_running_pod_snapshot()
        self._log_running_pod_differences(baseline, current)
        return current

    def _log_running_pod_differences(self, baseline: RunningPodSnapshotObject, current: RunningPodSnapshotObject) -> None:
        """Log the owners that gained or lost Running pods compared to the baseline.

        Args:
            baseline (RunningPodSnapshotObject): Snapshot taken before the operation.
            current (RunningPodSnapshotObject): Latest snapshot.
        """
        get_logger().log_info(f"Pod owners with fewer Running pods than the baseline: {current.get_missing_owners_versus(baseline)}")
        get_logger().log_info(f"Pod owners with more Running pods than the baseline: {current.get_added_owners_versus(baseline)}")
