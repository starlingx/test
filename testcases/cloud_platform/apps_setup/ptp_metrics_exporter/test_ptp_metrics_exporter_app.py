"""PTP Metrics Exporter application lifecycle tests (install / uninstall).

This module covers only the application staging lifecycle for
ptp-metrics-exporter, matching the convention of other ``apps_setup`` app
directories (each holds exactly an install and an uninstall test). The
behaviour and metric tests live in
``testcases/cloud_platform/regression/ptp_metrics_exporter/``.

Prerequisites:
    - Active controller accessible (lab config).
    - ptp-metrics-exporter tarball present under
      ``app_config.get_base_application_path()``.

Run with:
    pytest testcases/cloud_platform/apps_setup/ptp_metrics_exporter/test_ptp_metrics_exporter_app.py -v

Markers:
    - @mark.p0: application lifecycle is a release-gating scenario.
    - @mark.lab_has_ptp: the apply only converges when at least one
      ``ptp4l-``/``phc2sys-``/``ts2phc-<name>.conf`` exists on a labelled host
      (as in the ptp_notification tests).

Behaviour notes:
    - The host label ``ptp-metrics-exporter=enabled`` is mandatory; without it
      the DaemonSet schedules no pods, so the label is assigned before apply
      and removed on uninstall.
    - ``application-apply`` does not reach ``applied`` while no PTP instance
      config exists on a labelled host (the pod stays ``Running`` but ``0/1``
      and ``/readyz`` returns 503). The apply therefore waits with a bounded
      timeout and, on timeout, inspects the declared instances and
      ``/var/run/`` sockets directly to report the cause instead of hanging or
      emitting an opaque timeout. This is done by
      ``PtpMetricsExporterKeywords.apply_exporter_app_with_diagnosis``.
    - ``application-remove`` and ``application-delete`` do not remove the host
      label, so the uninstall test removes it after the app is gone (a label
      change on an applied app triggers an automatic re-apply).
"""

from pytest import FixtureRequest, mark

from config.configuration_manager import ConfigurationManager
from framework.logging.automation_logger import get_logger
from framework.validation.validation import validate_equals
from keywords.cloud_platform.applications.ptp_metrics_exporter_keywords import APPLY_POLL_SECONDS, APPLY_TIMEOUT_SECONDS, NAMESPACE, POD_PREFIX, PODS_TIMEOUT_SECONDS, PtpMetricsExporterKeywords
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.application.object.system_application_delete_input import SystemApplicationDeleteInput
from keywords.cloud_platform.system.application.object.system_application_remove_input import SystemApplicationRemoveInput
from keywords.cloud_platform.system.application.object.system_application_status_enum import SystemApplicationStatusEnum
from keywords.cloud_platform.system.application.system_application_delete_keywords import SystemApplicationDeleteKeywords
from keywords.cloud_platform.system.application.system_application_list_keywords import SystemApplicationListKeywords
from keywords.cloud_platform.system.application.system_application_remove_keywords import SystemApplicationRemoveKeywords
from keywords.k8s.pods.kubectl_get_pods_keywords import KubectlGetPodsKeywords


@mark.p0
@mark.lab_has_ptp
def test_install_ptp_metrics_exporter_app(request: FixtureRequest):
    """Install the ptp-metrics-exporter application.

    Assigns the mandatory host label, uploads and applies the app, and
    verifies one Running pod per labelled host. The apply waits with a
    bounded timeout and, on timeout, reports whether the PTP sockets are
    present so a non-convergence is diagnosable rather than opaque.

    Preconditions:
        - Active controller accessible.
        - ptp-metrics-exporter tarball present under the base application path.

    Setup:
        - Connect to the active controller and determine the PTP hosts.
        - Record the application status, host labels, helm overrides and PTP instances.
        - Clean up any pre-existing ptp-metrics-exporter (repeatability).

    Test Steps:
        1. Verify the app is absent before the install.
        2. Label the PTP hosts, upload and apply the application, and wait for status applied (with diagnosis).
        3. Verify one Running pod per labelled host.

    Teardown:
        - Restore the recorded state and verify it: remove and delete the app if it was absent, reinstall it
          with its labels and user overrides if it was applied, unlabel the hosts the test labelled.
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    app_config = ConfigurationManager.get_app_config()
    app_name = app_config.get_ptp_metrics_exporter_app_name()
    exporter_keywords = PtpMetricsExporterKeywords(ssh_connection)

    get_logger().log_setup_step("Record the current state and clean up any pre-existing ptp-metrics-exporter application")
    host_names = exporter_keywords.get_ptp_hosts()
    exporter_keywords.take_snapshot_and_register_restore(request, app_name, app_config.get_base_application_path(), host_names)

    SystemApplicationRemoveKeywords(ssh_connection).cleanup_app_if_present(app_name, force_removal=True, force_deletion=True, timeout_in_seconds=APPLY_TIMEOUT_SECONDS, check_interval_in_seconds=APPLY_POLL_SECONDS, settle_in_progress=True)

    get_logger().log_test_case_step("Verify the application is absent before the install")
    system_applications = SystemApplicationListKeywords(ssh_connection).get_system_application_list()
    validate_equals(system_applications.is_in_application_list(app_name), False, f"{app_name} should be absent before install")

    get_logger().log_test_case_step("Label the PTP hosts, upload and apply the application, and wait for status applied")
    exporter_keywords.install_exporter_app(app_name, app_config.get_base_application_path(), host_names)

    get_logger().log_test_case_step("Verify one Running pod per labelled host")
    KubectlGetPodsKeywords(ssh_connection).wait_for_pods_to_reach_status("Running", pod_names=[POD_PREFIX], namespace=NAMESPACE, timeout=PODS_TIMEOUT_SECONDS)
    validate_equals(len(exporter_keywords.get_exporter_pods()), len(host_names), f"Expected {len(host_names)} exporter pods (one per labelled host)")


@mark.p0
@mark.lab_has_ptp
def test_uninstall_ptp_metrics_exporter_app(request: FixtureRequest):
    """Uninstall the ptp-metrics-exporter application.

    Ensures the app is installed on entry (installing it if absent so there
    is always something to uninstall), then removes it, confirms it returns
    to ``uploaded`` with no pods, deletes it, confirms it is gone from
    ``system application-list``, and removes the host label.

    Preconditions:
        - Active controller accessible.
        - ptp-metrics-exporter tarball present under the base application path.

    Setup:
        - Connect to the active controller and determine the PTP hosts.
        - Record the application status, host labels, helm overrides and PTP instances.
        - Install ptp-metrics-exporter if it is not already applied.

    Test Steps:
        1. Remove the application and verify it reaches status uploaded.
        2. Verify no pods remain in the namespace.
        3. Delete the application and verify it is absent from the app list.
        4. Remove the host label from every host.

    Teardown:
        - Restore the recorded state and verify it: install the app again with its labels and user overrides
          if it was applied, upload it again if it was uploaded, and label the hosts that were labelled.
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    app_config = ConfigurationManager.get_app_config()
    app_name = app_config.get_ptp_metrics_exporter_app_name()
    exporter_keywords = PtpMetricsExporterKeywords(ssh_connection)

    get_logger().log_setup_step("Record the current state and ensure ptp-metrics-exporter is applied before uninstall")
    host_names = exporter_keywords.get_ptp_hosts()
    exporter_keywords.take_snapshot_and_register_restore(request, app_name, app_config.get_base_application_path(), host_names)

    exporter_keywords.ensure_exporter_applied(app_name, app_config.get_base_application_path(), host_names)

    get_logger().log_test_case_step("Remove the application and verify it reaches status uploaded")
    remove_input = SystemApplicationRemoveInput()
    remove_input.set_app_name(app_name)
    remove_input.set_timeout_in_seconds(APPLY_TIMEOUT_SECONDS)
    remove_input.set_check_interval_in_seconds(APPLY_POLL_SECONDS)
    SystemApplicationRemoveKeywords(ssh_connection).system_application_remove(remove_input)
    system_applications = SystemApplicationListKeywords(ssh_connection).get_system_application_list()
    validate_equals(system_applications.get_application(app_name).get_status(), SystemApplicationStatusEnum.UPLOADED.value, f"{app_name} status after removal")

    get_logger().log_test_case_step("Verify no pods remain in the namespace")
    KubectlGetPodsKeywords(ssh_connection).wait_for_pods_to_be_deleted(namespace=NAMESPACE, timeout=PODS_TIMEOUT_SECONDS)

    get_logger().log_test_case_step("Delete the application and verify it is absent from the app list")
    delete_input = SystemApplicationDeleteInput()
    delete_input.set_app_name(app_name)
    SystemApplicationDeleteKeywords(ssh_connection).get_system_application_delete(delete_input)
    system_applications = SystemApplicationListKeywords(ssh_connection).get_system_application_list()
    validate_equals(system_applications.is_in_application_list(app_name), False, f"{app_name} should be absent after deletion")

    get_logger().log_test_case_step("Remove the host label from every host")
    exporter_keywords.remove_host_labels(host_names)
