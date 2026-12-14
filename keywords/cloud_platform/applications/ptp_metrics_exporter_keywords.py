"""Keywords for the ptp-metrics-exporter application."""

import re
import time
from typing import List, Optional

import yaml
from pytest import FixtureRequest

from config.configuration_manager import ConfigurationManager
from framework.exceptions.validation_failure_error import ValidationFailureError
from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from framework.validation.validation import fail, validate_equals, validate_equals_with_retry, validate_greater_than, validate_list_contains, validate_not_equals, validate_not_none
from keywords.base_keyword import BaseKeyword
from keywords.cloud_platform.applications.object.ptp_metrics_exporter_pod_object import PtpMetricsExporterPodObject
from keywords.cloud_platform.applications.object.ptp_metrics_exporter_snapshot_object import PtpMetricsExporterSnapshotObject
from keywords.cloud_platform.system.application.object.system_application_remove_input import SystemApplicationRemoveInput
from keywords.cloud_platform.system.application.object.system_application_status_enum import SystemApplicationStatusEnum
from keywords.cloud_platform.system.application.object.system_application_upload_input import SystemApplicationUploadInput
from keywords.cloud_platform.system.application.system_application_apply_keywords import SystemApplicationApplyKeywords
from keywords.cloud_platform.system.application.system_application_list_keywords import SystemApplicationListKeywords
from keywords.cloud_platform.system.application.system_application_remove_keywords import SystemApplicationRemoveKeywords
from keywords.cloud_platform.system.application.system_application_upload_keywords import SystemApplicationUploadKeywords
from keywords.cloud_platform.system.helm.system_helm_override_keywords import SystemHelmOverrideKeywords
from keywords.cloud_platform.system.host.system_host_label_keywords import SystemHostLabelKeywords
from keywords.cloud_platform.system.host.system_host_list_keywords import SystemHostListKeywords
from keywords.cloud_platform.system.host.system_host_show_keywords import SystemHostShowKeywords
from keywords.cloud_platform.system.ptp.objects.system_ptp_instance_list_object import SystemPTPInstanceListObject
from keywords.cloud_platform.system.ptp.system_ptp_instance_keywords import SystemPTPInstanceKeywords
from keywords.files.curl_keywords import CurlKeywords
from keywords.files.file_keywords import FileKeywords
from keywords.k8s.helm.kubectl_get_helm_release_keywords import KubectlGetHelmReleaseKeywords
from keywords.k8s.namespace.kubectl_get_namespaces_keywords import KubectlGetNamespacesKeywords
from keywords.k8s.patch.kubectl_apply_patch_keywords import KubectlApplyPatchKeywords
from keywords.k8s.pods.kubectl_get_pod_jsonpath_keywords import KubectlGetPodJsonpathKeywords
from keywords.k8s.pods.kubectl_get_pods_keywords import KubectlGetPodsKeywords
from keywords.k8s.pods.kubectl_wait_pod_keywords import KubectlWaitPodKeywords
from keywords.k8s.pods.object.kubectl_pod_object import KubectlPodObject
from keywords.k8s.telemetry.object.prometheus_metrics_output import PrometheusMetricsOutput
from keywords.k8s.telemetry.prometheus_metrics_keywords import PrometheusMetricsKeywords

NAMESPACE = "ptp-metrics-exporter"
POD_PREFIX = "ptp-metrics-exporter"
HOST_LABEL_KEY = "ptp-metrics-exporter"
HOST_LABEL = "ptp-metrics-exporter=enabled"
PORT_NAME = "metrics"
COLLECTION_INTERVAL_ENV = "COLLECTION_INTERVAL_PTP4L_S"

# PTP services whose instances the exporter reads; "clock" is excluded because
# clock-service instances never appear in the endpoint.
EXPORTER_PTP_SERVICES = ("ptp4l", "phc2sys", "ts2phc")

# Directory holding the linuxptp runtime sockets.
PTP_SOCKET_DIR = "/var/run"
# Substrings that mark a name as not an instance socket: ".pid" files are not
# sockets, and the exporter's own socket ("ptp-exporter-*") must not be taken
# for an instance socket.
SOCKET_EXCLUDE_SUBSTRINGS = (".pid", "ptp-exporter")

APPLY_TIMEOUT_SECONDS = 600
APPLY_POLL_SECONDS = 15
PODS_TIMEOUT_SECONDS = 300
SCRAPE_TIMEOUT_SECONDS = 30

# Statuses from which application-remove brings the application back to "uploaded".
REMOVABLE_STATUSES = (
    SystemApplicationStatusEnum.APPLIED.value,
    SystemApplicationStatusEnum.APPLY_FAILED.value,
    SystemApplicationStatusEnum.REMOVE_FAILED.value,
)
# A ptp4l collector that cannot connect becomes ready after about two collection
# intervals (source-derived, to be confirmed on a lab), so the wait for an
# instance series is derived from the interval the pod runs with, plus a margin.
COLLECTION_INTERVALS_TO_WAIT = 2
INSTANCE_PRESENT_MARGIN_SECONDS = 15
INSTANCE_PRESENT_POLL_SECONDS = 5
RAW_BODY_TRUNCATION_CHARS = 2000
# A namespace still Terminating after this long is stuck on an orphan finalizer.
NAMESPACE_TERMINATION_GRACE_SECONDS = 120
NAMESPACE_TERMINATION_POLL_SECONDS = 10
NAMESPACE_TERMINATING_STATUS = "Terminating"


class PtpMetricsExporterKeywords(BaseKeyword):
    """Keywords for installing, cleaning up and querying the ptp-metrics-exporter application.

    The exporter Service is headless (``clusterIP: None``), so its endpoints
    are reached on the pod IP, never on a ClusterIP.
    """

    def __init__(self, ssh_connection: SSHConnection):
        """Initialize the keywords.

        Args:
            ssh_connection (SSHConnection): SSH connection to the active controller.
        """
        self.ssh_connection = ssh_connection

    def get_ptp_hosts(self) -> List[str]:
        """Get the host names whose clock synchronization is ``ptp``.

        The exporter is a DaemonSet; only PTP hosts receive the label so pods are
        scheduled exactly on the hosts that have PTP configured. Labelling non-PTP
        hosts would mis-count the expected pods on a mixed lab.

        Returns:
            List[str]: Host names with ``clock_synchronization == "ptp"``.
        """
        host_show_keywords = SystemHostShowKeywords(self.ssh_connection)
        ptp_hosts = []
        for node in ConfigurationManager.get_lab_config().get_nodes():
            host_name = node.get_name()
            clock_sync = host_show_keywords.get_system_host_show_output(host_name).get_system_host_show_object().get_clock_synchronization()
            if clock_sync == "ptp":
                ptp_hosts.append(host_name)
                get_logger().log_info(f"Host {host_name} has clock_synchronization=ptp")
            else:
                get_logger().log_info(f"Host {host_name} has clock_synchronization={clock_sync}, not a PTP host")
        validate_greater_than(len(ptp_hosts), 0, "At least one host must have clock_synchronization=ptp")
        return ptp_hosts

    def assign_host_labels(self, host_names: List[str]) -> None:
        """Assign the mandatory exporter host label to each host that lacks it.

        Without the label the DaemonSet schedules no pods.

        Args:
            host_names (List[str]): Host names to label.
        """
        label_keywords = SystemHostLabelKeywords(self.ssh_connection)
        for host_name in host_names:
            if not label_keywords.get_system_host_label_list(host_name).get_label_value(HOST_LABEL_KEY):
                label_keywords.system_host_label_assign(host_name, HOST_LABEL)
                get_logger().log_info(f"Assigned {HOST_LABEL} to {host_name}")

    def remove_host_labels(self, host_names: List[str]) -> None:
        """Remove the exporter host label from each host that carries it.

        Args:
            host_names (List[str]): Host names to unlabel.
        """
        label_keywords = SystemHostLabelKeywords(self.ssh_connection)
        for host_name in host_names:
            if label_keywords.get_system_host_label_list(host_name).get_label_value(HOST_LABEL_KEY):
                label_keywords.system_host_label_remove(host_name, HOST_LABEL_KEY)
                get_logger().log_info(f"Removed label {HOST_LABEL_KEY} from {host_name}")

    def install_exporter_app(self, app_name: str, base_path: str, host_names: List[str]) -> None:
        """Install the exporter: label the hosts, upload if needed and apply.

        An absent or ``uploaded`` row is used as it is. Any other row (failed,
        in progress, applied) is settled, removed and deleted first. Labels are
        assigned before the apply because the DaemonSet schedules no pod without them.

        Args:
            app_name (str): The application name.
            base_path (str): Directory holding the application tarball.
            host_names (List[str]): Host names to label before the apply.
        """
        status = SystemApplicationRemoveKeywords(self.ssh_connection).settle_app_status(app_name, APPLY_TIMEOUT_SECONDS, APPLY_POLL_SECONDS)
        if status not in (None, SystemApplicationStatusEnum.UPLOADED.value):
            SystemApplicationRemoveKeywords(self.ssh_connection).cleanup_app_if_present(app_name, force_removal=True, force_deletion=True, timeout_in_seconds=APPLY_TIMEOUT_SECONDS, check_interval_in_seconds=APPLY_POLL_SECONDS, settle_in_progress=True)
            status = None

        self.assign_host_labels(host_names)

        if status is None:
            self._upload_app(app_name, base_path)

        self.apply_exporter_app_with_diagnosis(app_name)

    def ensure_exporter_applied(self, app_name: str, base_path: str, host_names: List[str]) -> None:
        """Install the exporter unless it is already applied.

        Args:
            app_name (str): The application name.
            base_path (str): Directory holding the application tarball.
            host_names (List[str]): Host names to label before the apply.
        """
        if self.get_app_status(app_name) == SystemApplicationStatusEnum.APPLIED.value:
            get_logger().log_info(f"{app_name} already applied")
            return
        get_logger().log_info(f"Installing {app_name} (not applied on entry)")
        self.install_exporter_app(app_name, base_path, host_names)

    def update_overrides_and_reapply(self, app_name: str, set_overrides: List[str]) -> None:
        """Update helm overrides with ``--set``, re-apply the app and wait until its pods are Ready.

        Args:
            app_name (str): The application name.
            set_overrides (List[str]): ``--set`` expressions, e.g. ``["exporter.logLevel=DEBUG"]``.
        """
        SystemHelmOverrideKeywords(self.ssh_connection).helm_override_update_with_list_of_values(app_name=app_name, chart_name=app_name, namespace=NAMESPACE, reuse_values=True, set_override=set_overrides)
        self.apply_exporter_app_with_diagnosis(app_name)
        KubectlWaitPodKeywords(self.ssh_connection).wait_for_all_pods_ready(NAMESPACE, timeout=PODS_TIMEOUT_SECONDS)

    def get_app_status(self, app_name: str) -> Optional[str]:
        """Get the status of the application row.

        Args:
            app_name (str): The application name.

        Returns:
            Optional[str]: The status, or None if the application is absent.
        """
        application_list = SystemApplicationListKeywords(self.ssh_connection).get_system_application_list()
        if not application_list.is_in_application_list(app_name):
            return None
        return application_list.get_application(app_name).get_status()

    def get_app_version(self, app_name: str) -> Optional[str]:
        """Get the version of the application row.

        Args:
            app_name (str): The application name.

        Returns:
            Optional[str]: The version, or None if the application is absent.
        """
        application_list = SystemApplicationListKeywords(self.ssh_connection).get_system_application_list()
        if not application_list.is_in_application_list(app_name):
            return None
        return application_list.get_application(app_name).get_version()

    def get_labelled_hosts(self, host_names: List[str]) -> List[str]:
        """Get the hosts among ``host_names`` that carry the exporter label.

        Args:
            host_names (List[str]): Host names to check.

        Returns:
            List[str]: The labelled hosts, in the order of ``host_names``.
        """
        label_keywords = SystemHostLabelKeywords(self.ssh_connection)
        return [host_name for host_name in host_names if label_keywords.get_system_host_label_list(host_name).get_label_value(HOST_LABEL_KEY)]

    def get_user_overrides(self, app_name: str) -> Optional[dict]:
        """Get the user helm overrides of the exporter chart as a dictionary.

        Args:
            app_name (str): The application name.

        Returns:
            Optional[dict]: The parsed user overrides (empty when none are set), or None if the application is absent.
        """
        if self.get_app_status(app_name) is None:
            return None
        return SystemHelmOverrideKeywords(self.ssh_connection).get_user_override_values(app_name, app_name, NAMESPACE)

    def get_ptp_instance_names(self) -> List[str]:
        """Get the names of all PTP instances.

        Returns:
            List[str]: PTP instance names, sorted.
        """
        return sorted(instance.get_name() for instance in SystemPTPInstanceKeywords(self.ssh_connection).get_system_ptp_instance_list().get_ptp_instance_list())

    def take_snapshot(self, app_name: str, host_names: List[str]) -> PtpMetricsExporterSnapshotObject:
        """Record the state a test is about to change.

        Args:
            app_name (str): The application name.
            host_names (List[str]): PTP host names to check for the exporter label.

        Returns:
            PtpMetricsExporterSnapshotObject: Application status and version, labelled hosts, user overrides of the chart and PTP instance names.
        """
        snapshot = PtpMetricsExporterSnapshotObject(self.get_app_status(app_name), self.get_app_version(app_name), self.get_labelled_hosts(host_names), self.get_user_overrides(app_name), self.get_ptp_instance_names())
        get_logger().log_info(f"Snapshot before the test: {snapshot}")
        return snapshot

    def take_snapshot_and_register_restore(self, request: FixtureRequest, app_name: str, base_path: str, host_names: List[str]) -> None:
        """Record the state a test is about to change and register its restoration.

        The finalizer is registered right after the snapshot and before the test
        changes anything, so a partial run is still undone.

        Args:
            request (FixtureRequest): The pytest request, used to register the finalizer.
            app_name (str): The application name.
            base_path (str): Directory holding the application tarball.
            host_names (List[str]): PTP host names to check for the exporter label.
        """
        snapshot = self.take_snapshot(app_name, host_names)

        def teardown() -> None:
            """Restore the application, host labels and helm overrides recorded in the snapshot."""
            get_logger().log_teardown_step("Restore the application, host labels and helm overrides recorded before the test")
            self.restore_snapshot(app_name, base_path, host_names, snapshot)

        request.addfinalizer(teardown)

    def restore_snapshot(self, app_name: str, base_path: str, host_names: List[str], snapshot: PtpMetricsExporterSnapshotObject) -> None:
        """Bring the lab back to the state recorded in the snapshot, then verify it.

        An application left in progress (for example ``applying`` after an apply
        that did not converge) is aborted or waited for first, because remove and
        delete are rejected in those states. Then only the difference is undone:

        - ``applied`` before: nothing to do if status, labels and overrides still
          match. If only the overrides differ, they are restored (reset with
          ``helm-override-delete`` when there were none) and the app is re-applied.
          Otherwise the app is brought to ``uploaded`` first (so that label changes
          do not trigger an automatic re-apply), the labels and overrides are
          restored, the app is applied and its pods are awaited Ready.
        - ``uploaded`` before: brought back to ``uploaded`` (removed, or uploaded
          again), then labels and overrides are restored.
        - absent before: removed and deleted, then labels are restored.
        - any other status before (failed or in progress): cannot be recreated, so
          the row is deleted and the expected end state is "absent". The platform
          may re-create the row of its shipped version as ``uploaded`` right after
          the delete, so that row is accepted as well.

        The final application status, the application version (when the app exists,
        so a different pre-existing version cannot come back unnoticed), the labelled
        hosts, the user overrides (when the app exists) and the PTP instances are
        validated against the snapshot.

        Args:
            app_name (str): The application name.
            base_path (str): Directory holding the application tarball.
            host_names (List[str]): PTP host names that may have been labelled or unlabelled.
            snapshot (PtpMetricsExporterSnapshotObject): State recorded before the test.
        """
        applied = SystemApplicationStatusEnum.APPLIED.value
        uploaded = SystemApplicationStatusEnum.UPLOADED.value
        status_before = snapshot.get_app_status()
        labelled_before = snapshot.get_labelled_host_names()
        status_now = SystemApplicationRemoveKeywords(self.ssh_connection).settle_app_status(app_name, APPLY_TIMEOUT_SECONDS, APPLY_POLL_SECONDS)

        if status_before == applied:
            if status_now == applied and self._labels_match(host_names, labelled_before) and self._overrides_match(app_name, snapshot):
                get_logger().log_info(f"{app_name} is applied with the recorded labels and overrides, nothing to restore")
            elif status_now == applied and self._labels_match(host_names, labelled_before):
                get_logger().log_info(f"{app_name} is applied with the recorded labels, restoring its user overrides and re-applying")
                self._restore_overrides(app_name, snapshot)
                self.apply_exporter_app_with_diagnosis(app_name)
                KubectlWaitPodKeywords(self.ssh_connection).wait_for_all_pods_ready(NAMESPACE, timeout=PODS_TIMEOUT_SECONDS)
            else:
                get_logger().log_info(f"{app_name} was applied before the test, restoring it")
                self._bring_to_uploaded(app_name, base_path)
                self._restore_labels(host_names, labelled_before)
                self._restore_overrides(app_name, snapshot)
                self.apply_exporter_app_with_diagnosis(app_name)
                KubectlWaitPodKeywords(self.ssh_connection).wait_for_all_pods_ready(NAMESPACE, timeout=PODS_TIMEOUT_SECONDS)
            expected_status = applied
        elif status_before == uploaded:
            self._bring_to_uploaded(app_name, base_path)
            self._restore_labels(host_names, labelled_before)
            self._restore_overrides(app_name, snapshot)
            expected_status = uploaded
        else:
            SystemApplicationRemoveKeywords(self.ssh_connection).cleanup_app_if_present(app_name, force_removal=True, force_deletion=True, timeout_in_seconds=APPLY_TIMEOUT_SECONDS, check_interval_in_seconds=APPLY_POLL_SECONDS, settle_in_progress=True)
            self.clear_orphan_helmrelease_finalizers()
            self._restore_labels(host_names, labelled_before)
            expected_status = None

        if expected_status is None:
            self._validate_absent_or_shipped(app_name, base_path)
        else:
            validate_equals(self.get_app_status(app_name), expected_status, f"{app_name} status matches the state before the test")
        validate_equals(self.get_labelled_hosts(host_names), [host_name for host_name in host_names if host_name in labelled_before], "Hosts carrying the exporter label match the state before the test")
        if expected_status is not None:
            validate_equals(self.get_app_version(app_name), snapshot.get_app_version(), f"{app_name} version matches the version before the test")
            validate_equals(self._overrides_match(app_name, snapshot), True, f"{app_name} user overrides match the state before the test")
        validate_equals(self.get_ptp_instance_names(), snapshot.get_ptp_instance_names(), "PTP instances are the same as before the test")

    def _validate_absent_or_shipped(self, app_name: str, base_path: str) -> None:
        """Validate that the application is absent or is the ``uploaded`` row of a shipped version.

        The platform audit re-creates a platform-managed application as ``uploaded``
        shortly after it is deleted, so the row may appear before or after this check.
        A transient ``uploading`` status is waited out first. Any other status, or an
        ``uploaded`` row of a version that is not shipped in ``base_path``, fails.

        Args:
            app_name (str): The application name.
            base_path (str): Directory holding the shipped application tarball.
        """
        SystemApplicationRemoveKeywords(self.ssh_connection).settle_app_status(app_name, APPLY_TIMEOUT_SECONDS, APPLY_POLL_SECONDS)
        application_list = SystemApplicationListKeywords(self.ssh_connection).get_system_application_list()
        if not application_list.is_in_application_list(app_name):
            return
        row = application_list.get_application(app_name)
        prefix = f"{app_name}-"
        shipped_versions = [name[len(prefix) : -len(".tgz")] for name in FileKeywords(self.ssh_connection).get_files_in_dir(base_path) if name.startswith(prefix) and name.endswith(".tgz")]
        validate_equals(row.get_status(), SystemApplicationStatusEnum.UPLOADED.value, f"{app_name} row left after the delete is uploaded")
        validate_list_contains(row.get_version(), shipped_versions, f"{app_name} uploaded row is a shipped version")

    def _bring_to_uploaded(self, app_name: str, base_path: str) -> None:
        """Bring the application to ``uploaded`` from any settled status.

        Args:
            app_name (str): The application name.
            base_path (str): Directory holding the application tarball.
        """
        status = SystemApplicationRemoveKeywords(self.ssh_connection).settle_app_status(app_name, APPLY_TIMEOUT_SECONDS, APPLY_POLL_SECONDS)
        if status == SystemApplicationStatusEnum.UPLOADED.value:
            return
        if status in REMOVABLE_STATUSES:
            self._remove_app(app_name)
            return
        if status is not None:
            SystemApplicationRemoveKeywords(self.ssh_connection).cleanup_app_if_present(app_name, force_removal=True, force_deletion=True, timeout_in_seconds=APPLY_TIMEOUT_SECONDS, check_interval_in_seconds=APPLY_POLL_SECONDS, settle_in_progress=True)
        self._upload_app(app_name, base_path)

    def _remove_app(self, app_name: str) -> None:
        """Force-remove the application and wait for ``uploaded``.

        Args:
            app_name (str): The application name.
        """
        remove_input = SystemApplicationRemoveInput()
        remove_input.set_app_name(app_name)
        remove_input.set_force_removal(True)
        remove_input.set_timeout_in_seconds(APPLY_TIMEOUT_SECONDS)
        remove_input.set_check_interval_in_seconds(APPLY_POLL_SECONDS)
        SystemApplicationRemoveKeywords(self.ssh_connection).system_application_remove(remove_input)

    def _labels_match(self, host_names: List[str], labelled_before: List[str]) -> bool:
        """Check whether the labelled hosts are the recorded ones.

        Args:
            host_names (List[str]): PTP host names.
            labelled_before (List[str]): Hosts labelled before the test.

        Returns:
            bool: True if exactly the recorded hosts carry the label.
        """
        return set(self.get_labelled_hosts(host_names)) == set(labelled_before)

    def _restore_labels(self, host_names: List[str], labelled_before: List[str]) -> None:
        """Unlabel the hosts the test labelled and label again the hosts that lost the label.

        Call this only when the application is not applied: a label change on an
        applied application triggers an automatic re-apply.

        Args:
            host_names (List[str]): PTP host names.
            labelled_before (List[str]): Hosts labelled before the test.
        """
        self.remove_host_labels([host_name for host_name in host_names if host_name not in labelled_before])
        self.assign_host_labels(labelled_before)

    def _overrides_match(self, app_name: str, snapshot: PtpMetricsExporterSnapshotObject) -> bool:
        """Check whether the user overrides equal the recorded ones (compared as parsed dictionaries).

        Args:
            app_name (str): The application name.
            snapshot (PtpMetricsExporterSnapshotObject): State recorded before the test.

        Returns:
            bool: True if the current user overrides match the snapshot.
        """
        return self.get_user_overrides(app_name) == snapshot.get_user_overrides()

    def _restore_overrides(self, app_name: str, snapshot: PtpMetricsExporterSnapshotObject) -> None:
        """Restore the recorded user overrides of the chart if they changed.

        No override before the test: the user overrides are reset with
        ``helm-override-delete`` (chart defaults apply again, nothing is written).
        Otherwise the recorded overrides replace the current ones, written as
        YAML to a temporary file that is removed even if the update fails.

        Args:
            app_name (str): The application name.
            snapshot (PtpMetricsExporterSnapshotObject): State recorded before the test.
        """
        if self._overrides_match(app_name, snapshot):
            return
        helm_keywords = SystemHelmOverrideKeywords(self.ssh_connection)
        recorded_overrides = snapshot.get_user_overrides()
        if not recorded_overrides:
            get_logger().log_info(f"{app_name} had no user overrides before the test, resetting them")
            helm_keywords.delete_system_helm_override(app_name, app_name, NAMESPACE)
            return
        get_logger().log_info(f"Restoring the user overrides of {app_name} recorded before the test")
        overrides_file = f"/tmp/{app_name}-restore-overrides-{int(time.time())}.yaml"
        file_keywords = FileKeywords(self.ssh_connection)
        file_keywords.create_file_with_heredoc(overrides_file, yaml.safe_dump(recorded_overrides, default_flow_style=False))
        try:
            helm_keywords.update_helm_override(overrides_file, app_name, app_name, NAMESPACE)
        finally:
            file_keywords.delete_file(overrides_file)

    def _upload_app(self, app_name: str, base_path: str) -> None:
        """Upload the application tarball and wait for ``uploaded``.

        Args:
            app_name (str): The application name.
            base_path (str): Directory holding the application tarball.
        """
        upload_input = SystemApplicationUploadInput()
        upload_input.set_app_name(app_name)
        upload_input.set_tar_file_path(f"{base_path}{app_name}*.tgz")
        SystemApplicationUploadKeywords(self.ssh_connection).system_application_upload(upload_input)

    def apply_exporter_app_with_diagnosis(self, app_name: str) -> None:
        """Apply the exporter and wait for ``applied`` with a bounded timeout.

        On a failed or timed-out apply the PTP sockets are inspected directly so
        the failure reports the real cause instead of an opaque timeout.

        Args:
            app_name (str): The application name.

        Raises:
            AssertionError: Through ``fail`` if the application does not reach ``applied``.
        """
        list_keywords = SystemApplicationListKeywords(self.ssh_connection)

        # Start the apply without blocking on convergence inside the keyword, so
        # this method owns the timeout and can diagnose the sockets on failure.
        SystemApplicationApplyKeywords(self.ssh_connection).system_application_apply(app_name, wait_for_applied=False)

        try:
            list_keywords.validate_app_status(
                app_name,
                SystemApplicationStatusEnum.APPLIED.value,
                timeout=APPLY_TIMEOUT_SECONDS,
                polling_sleep_time=APPLY_POLL_SECONDS,
                failure_values=[SystemApplicationStatusEnum.APPLY_FAILED.value],
            )
        except (TimeoutError, ValidationFailureError) as apply_error:
            diagnosis = self.diagnose_missing_sockets()
            observed = list_keywords.get_system_application_list().get_application(app_name).get_status()
            get_logger().log_error(f"{app_name} did not reach 'applied' within {APPLY_TIMEOUT_SECONDS}s (observed status '{observed}', apply error: {apply_error}). Socket diagnosis: {diagnosis}")
            fail(f"{app_name} did not converge to 'applied' (status '{observed}'); root cause from {PTP_SOCKET_DIR} inspection: {diagnosis}")

    def clear_orphan_helmrelease_finalizers(self) -> None:
        """Clear the finalizers of the HelmReleases left in a stuck exporter namespace.

        A failed apply can leave an orphan HelmRelease whose finalizer keeps the
        namespace in ``Terminating``. Clearing a finalizer skips the Flux cleanup, so
        it is done only when the namespace is still ``Terminating`` after a grace
        period. Each HelmRelease that is patched is logged. The JSON-Patch ``add`` sets
        ``/metadata/finalizers`` to an empty list whether or not the member exists
        (a ``replace`` or a ``remove`` fails when it is absent), so it is safe to repeat.
        """
        namespaces_keywords = KubectlGetNamespacesKeywords(self.ssh_connection)
        if not self._is_namespace_terminating(namespaces_keywords):
            get_logger().log_info(f"Namespace {NAMESPACE} is not Terminating, no HelmRelease finalizer to clear")
            return

        if namespaces_keywords.wait_for_namespace_deleted(NAMESPACE, timeout=NAMESPACE_TERMINATION_GRACE_SECONDS, interval=NAMESPACE_TERMINATION_POLL_SECONDS):
            get_logger().log_info(f"Namespace {NAMESPACE} finished terminating by itself, no HelmRelease finalizer to clear")
            return

        helm_releases = KubectlGetHelmReleaseKeywords(self.ssh_connection).get_helm_releases_by_namespace(NAMESPACE)
        patch_keywords = KubectlApplyPatchKeywords(self.ssh_connection)
        clear_finalizers_patch = '[{"op":"add","path":"/metadata/finalizers","value":[]}]'
        for helm_release in helm_releases.get_helm_releases():
            get_logger().log_warning(f"Namespace {NAMESPACE} is stuck Terminating after {NAMESPACE_TERMINATION_GRACE_SECONDS}s, clearing the finalizers of HelmRelease {helm_release.get_name()}")
            patch_keywords.patch_resource(
                resource_type="helmrelease",
                resource_name=helm_release.get_name(),
                namespace=NAMESPACE,
                patch_json=clear_finalizers_patch,
            )

    def _is_namespace_terminating(self, namespaces_keywords: KubectlGetNamespacesKeywords) -> bool:
        """Check whether the exporter namespace exists and is ``Terminating``.

        Args:
            namespaces_keywords (KubectlGetNamespacesKeywords): Keywords used to list the namespaces.

        Returns:
            bool: True if the namespace is present with status ``Terminating``.
        """
        for namespace in namespaces_keywords.get_namespaces().get_namespaces():
            if namespace.get_name() == NAMESPACE:
                return namespace.get_status() == NAMESPACE_TERMINATING_STATUS
        return False

    def get_exporter_pods(self) -> List[KubectlPodObject]:
        """Get the exporter pods in the exporter namespace.

        Returns:
            List[KubectlPodObject]: Pods whose name starts with the exporter prefix.
        """
        return KubectlGetPodsKeywords(self.ssh_connection).get_pods(namespace=NAMESPACE).get_pods_start_with(POD_PREFIX)

    def get_exporter_pod_on_active_controller(self) -> PtpMetricsExporterPodObject:
        """Resolve the exporter pod of the active controller, the host whose PTP sockets are read.

        Sockets under ``/var/run`` are read through the SSH connection, which is the
        active controller, so a test that matches them with the series of the exporter
        must scrape the pod of that host: a pod of another host exposes other instances.

        Returns:
            PtpMetricsExporterPodObject: Name, IP, metrics port and ptp4l collection interval of the pod.
        """
        return self.get_exporter_pod(SystemHostListKeywords(self.ssh_connection).get_active_controller().get_host_name())

    def get_exporter_pod(self, host_name: Optional[str] = None) -> PtpMetricsExporterPodObject:
        """Resolve an exporter pod: its IP, its metrics port and its collection interval.

        The port is read from the pod spec (``ports[name=metrics]``) because the chart
        lets an operator override it. The Service is headless, so the pod IP is the
        only address to scrape.

        Args:
            host_name (Optional[str]): Host the pod must be scheduled on. When None, the first exporter pod is used.

        Returns:
            PtpMetricsExporterPodObject: Name, IP, metrics port and ptp4l collection interval of the pod.
        """
        pods = self.get_exporter_pods()
        if host_name is not None:
            pods = [exporter_pod for exporter_pod in pods if exporter_pod.get_node() == host_name]
        validate_greater_than(len(pods), 0, f"At least one exporter pod must exist to scrape (host: {host_name or 'any'})")
        pod_name = pods[0].get_name()
        pod_ip = pods[0].get_ip()
        validate_not_none(pod_ip, f"Exporter pod {pod_name} must have a pod IP")
        validate_not_equals(pod_ip, "", f"Exporter pod {pod_name} pod IP must not be empty")
        validate_not_equals(pod_ip, "<none>", f"Exporter pod {pod_name} pod IP must be assigned")

        jsonpath_keywords = KubectlGetPodJsonpathKeywords(self.ssh_connection)
        port = jsonpath_keywords.get_pod_jsonpath_value(pod_name, f'{{.spec.containers[0].ports[?(@.name=="{PORT_NAME}")].containerPort}}', NAMESPACE)
        validate_not_equals(port, "", f"Exporter pod {pod_name} must declare a '{PORT_NAME}' port")
        interval = jsonpath_keywords.get_pod_jsonpath_value(pod_name, f'{{.spec.containers[0].env[?(@.name=="{COLLECTION_INTERVAL_ENV}")].value}}', NAMESPACE)
        validate_not_equals(interval, "", f"Exporter pod {pod_name} must define {COLLECTION_INTERVAL_ENV}")
        pod = PtpMetricsExporterPodObject(pod_name, pod_ip, int(port), int(interval))
        get_logger().log_info(f"Resolved exporter pod: {pod}")
        return pod

    def get_endpoint_status_code(self, pod: PtpMetricsExporterPodObject, path: str) -> int:
        """Get the HTTP status code an exporter endpoint answers with.

        Args:
            pod (PtpMetricsExporterPodObject): The exporter pod to probe.
            path (str): Endpoint path (e.g. ``/healthz``).

        Returns:
            int: The HTTP status code.
        """
        pod_ip = pod.get_pod_ip()
        status_code = int(CurlKeywords(self.ssh_connection).get_http_status_code(f"http://{pod.get_url_host()}:{pod.get_metrics_port()}{path}"))
        get_logger().log_info(f"Probe {path} on {pod_ip}: status={status_code}")
        return status_code

    def scrape_metrics(self, pod: PtpMetricsExporterPodObject) -> PrometheusMetricsOutput:
        """Scrape the /metrics endpoint of an exporter pod.

        Args:
            pod (PtpMetricsExporterPodObject): The exporter pod to scrape.

        Returns:
            PrometheusMetricsOutput: Parsed /metrics document.
        """
        metrics_url = f"http://{pod.get_url_host()}:{pod.get_metrics_port()}/metrics"
        return PrometheusMetricsKeywords(self.ssh_connection).scrape_metrics_from_url(metrics_url, timeout=SCRAPE_TIMEOUT_SECONDS, fail_on_error=True)

    def wait_for_instance_exposed(self, pod: PtpMetricsExporterPodObject, instance_name: str) -> None:
        """Wait until /metrics exposes a series labelled with the instance name.

        The window is derived from the collection interval the pod runs with. On
        every miss the truncated body is logged, so the failure can be diagnosed.

        Args:
            pod (PtpMetricsExporterPodObject): The exporter pod to scrape.
            instance_name (str): Value of the ``instance`` label to wait for.
        """

        def instance_present() -> bool:
            metrics = self.scrape_metrics(pod)
            present = metrics.has_metric_with_label("ptp_", "instance", instance_name)
            if not present:
                body = "\n".join(metrics.get_lines())
                get_logger().log_info(f"instance={instance_name} not present yet, /metrics body (truncated):\n{body[:RAW_BODY_TRUNCATION_CHARS]}")
            return present

        validate_equals_with_retry(
            instance_present,
            True,
            f'/metrics exposes instance="{instance_name}"',
            timeout=COLLECTION_INTERVALS_TO_WAIT * pod.get_collection_interval_seconds() + INSTANCE_PRESENT_MARGIN_SECONDS,
            polling_sleep_time=INSTANCE_PRESENT_POLL_SECONDS,
        )

    def verify_endpoints_and_series_present(self) -> None:
        """Verify the exporter is healthy and still exposes the series of its running instances.

        Health and presence only, no metric value is judged: the pods are Ready,
        /healthz, /readyz and /metrics return 200, and every declared instance that
        has a live socket is exposed on a fresh scrape.
        """
        KubectlWaitPodKeywords(self.ssh_connection).wait_for_all_pods_ready(NAMESPACE, timeout=PODS_TIMEOUT_SECONDS)
        pod = self.get_exporter_pod_on_active_controller()
        for path in ("/healthz", "/readyz", "/metrics"):
            validate_equals(self.get_endpoint_status_code(pod, path), 200, f"{path} returns 200")

        live_instances = self.get_instances_with_live_socket()
        validate_greater_than(len(live_instances), 0, f"at least one declared instance has a live socket under {PTP_SOCKET_DIR}")
        for instance in live_instances:
            self.wait_for_instance_exposed(pod, instance.get_name())

    def get_declared_ptp_instances(self) -> List[SystemPTPInstanceListObject]:
        """Get the declared PTP instances the exporter reads.

        ``service=clock`` instances are left out because they never appear in the endpoint.

        Returns:
            List[SystemPTPInstanceListObject]: Declared ptp4l, phc2sys and ts2phc instances.
        """
        instances = SystemPTPInstanceKeywords(self.ssh_connection).get_system_ptp_instance_list().get_ptp_instance_list()
        return [instance for instance in instances if instance.get_service() in EXPORTER_PTP_SERVICES]

    def get_ptp_socket_names(self) -> List[str]:
        """Get the PTP-related socket names under ``/var/run``.

        The non-socket ``.pid`` files and the exporter's own socket are left out.

        Returns:
            List[str]: Base names of the PTP-related sockets.
        """
        file_names = FileKeywords(self.ssh_connection).get_files_in_dir(PTP_SOCKET_DIR)
        return [name for name in file_names if not any(exclude in name for exclude in SOCKET_EXCLUDE_SUBSTRINGS) and any(service in name for service in EXPORTER_PTP_SERVICES)]

    def get_instances_with_live_socket(self) -> List[SystemPTPInstanceListObject]:
        """Get the declared PTP instances that have a live socket under ``/var/run``.

        A declared instance without a live socket (for example a broken HA phc2sys)
        is a platform condition, not an exporter defect. The socket is checked on the
        host, independently of the exporter. Sockets are matched by service and
        instance name because the platform may vary the prefix or infix (for example
        an optional ``-mon-``), so no exact file name is assumed.

        Returns:
            List[SystemPTPInstanceListObject]: Declared instances whose socket name contains both the service and the instance name.
        """
        socket_names = self.get_ptp_socket_names()
        live_instances = []
        for instance in self.get_declared_ptp_instances():
            if self._has_socket(socket_names, instance):
                live_instances.append(instance)
            else:
                get_logger().log_info(f"No {PTP_SOCKET_DIR} socket for instance '{instance.get_name()}' (service '{instance.get_service()}'), sockets present: {socket_names}. The instance is declared but has no live socket, so it is excluded.")
        return live_instances

    def diagnose_missing_sockets(self) -> str:
        """Build a human-readable diagnosis of the PTP socket availability.

        The exporter only converges once the PTP sockets exist. This inspects the
        declared instances and their sockets directly, independently of the app.

        Returns:
            str: Diagnosis describing which sockets are present or missing.
        """
        instances = self.get_declared_ptp_instances()
        if not instances:
            return "no ptp4l/phc2sys/ts2phc instances are configured, so the exporter has no raw material to become ready"

        socket_names = self.get_ptp_socket_names()
        findings = []
        for instance in instances:
            state = "present" if self._has_socket(socket_names, instance) else "MISSING"
            findings.append(f"instance '{instance.get_name()}' (service '{instance.get_service()}') socket {state}")
        return f"searched {PTP_SOCKET_DIR} for a socket name containing both the service and instance name. Sockets present: {socket_names}. Per-instance: {'; '.join(findings)}. If your lab names PTP sockets differently, that is why."

    def _has_socket(self, socket_names: List[str], instance: SystemPTPInstanceListObject) -> bool:
        """Check whether a socket name contains the service and the name of an instance as an exact token.

        The instance name must not be glued to other letters or digits, so ``ptp1`` does not match the socket of ``ptp10``.

        Args:
            socket_names (List[str]): Socket names under ``/var/run``.
            instance (SystemPTPInstanceListObject): The declared PTP instance.

        Returns:
            bool: True if a matching socket is present.
        """
        name_token = re.compile(rf"(?<![A-Za-z0-9]){re.escape(instance.get_name())}(?![A-Za-z0-9])")
        return any(instance.get_service() in socket_name and name_token.search(socket_name) is not None for socket_name in socket_names)
