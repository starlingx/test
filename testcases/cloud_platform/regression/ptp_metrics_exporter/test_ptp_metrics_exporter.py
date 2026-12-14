"""PTP Metrics Exporter behaviour and metric regression tests.

Covers the deployed exporter at the system level: endpoint reachability and
content type, the HTTP attack surface, and confirmation that each declared PTP
instance is reflected in the exporter's ``/metrics`` endpoint. Application
lifecycle (install/uninstall) lives separately under
``apps_setup/ptp_metrics_exporter/``.

The reusable operations (install and restore, PTP socket inspection, pod
resolution and endpoint probes, the ``/metrics`` scrape) live in
``PtpMetricsExporterKeywords``, ``PrometheusMetricsKeywords`` and
``PrometheusMetricsOutput``. The headless Service has no ClusterIP, so the
endpoints are scraped from the pod IP, on the port read from the pod spec.

PTP sockets are located under /var/run/ by matching the service and instance
name; the exact prefix/infix may vary by platform/operator.

Prerequisites:
    - ptp-metrics-exporter installable/applied on the lab.
    - A physical lab with PTP running (real sockets and metrics): the
      ``lab_has_ptp`` capability marker gates where the tests run.

Run with:
    pytest testcases/cloud_platform/regression/ptp_metrics_exporter/test_ptp_metrics_exporter.py -v

Markers:
    - @mark.p0: the endpoint, attack-surface and instance-mapping tests are
      release-gating scenarios.
    - @mark.p1: the helm-override / re-apply convergence test.
    - @mark.lab_has_ptp: every test needs a lab with PTP configured. The
      application only reaches ``applied`` when at least one
      ``ptp4l-``/``phc2sys-``/``ts2phc-<name>.conf`` exists on a host labelled
      ``ptp-metrics-exporter=enabled``; without one ``/readyz`` returns 503
      and the pod never becomes Ready.
"""

from pytest import FixtureRequest, mark

from config.configuration_manager import ConfigurationManager
from framework.logging.automation_logger import get_logger
from framework.validation.validation import validate_equals, validate_greater_than
from keywords.cloud_platform.applications.ptp_metrics_exporter_keywords import NAMESPACE, POD_PREFIX, PODS_TIMEOUT_SECONDS, PTP_SOCKET_DIR, PtpMetricsExporterKeywords
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.k8s.pods.kubectl_get_pods_keywords import KubectlGetPodsKeywords
from keywords.k8s.pods.kubectl_wait_pod_keywords import KubectlWaitPodKeywords

# Client-facing helm knobs exercised by the override / re-apply test, with the
# non-default value used during the test. The teardown restores the user
# overrides recorded before the test.
OVERRIDE_LOG_LEVEL = "exporter.logLevel=DEBUG"
OVERRIDE_COLLECTION_INTERVAL = "exporter.collectionIntervalPtp4lSeconds=30"

# Metric families declared per service: each must have a # TYPE line.
FAMILIES_BY_SERVICE = {
    "ptp4l": ("ptp_port_state", "ptp_offset_from_master_ns", "ptp_sync_state", "ptp_grandmaster_clock_class"),
    "phc2sys": ("ptp_phc_adjustment_ns",),
    "ts2phc": ("ptp_ts2phc_offset_ns",),
}

# Families the exporter emits for EVERY instance of a service, with or without PTP data (a family
# without data carries NaN, never an absent sample), so each instance must have a sample in them:
# ptp4l yields its per-instance gauges on every collection (ptp4l.py collect() -> _build_gm_metrics
# and _build_sync_metrics), and every collector yields the self-monitoring gauge
# ptp_exporter_collection_duration_seconds (ptp4l.py, phc2sys.py, ts2phc.py). The other families are
# conditional (per-port series need a fetched port, the phc2sys/ts2phc offsets need a publishable
# monitoring socket), so only their # TYPE line is checked.
ALWAYS_EMITTED_FAMILIES_BY_SERVICE = {
    "ptp4l": ("ptp_sync_state", "ptp_offset_from_master_ns", "ptp_grandmaster_clock_class"),
    "phc2sys": ("ptp_exporter_collection_duration_seconds",),
    "ts2phc": ("ptp_exporter_collection_duration_seconds",),
}


@mark.p0
@mark.lab_has_ptp
def test_ptp_metrics_exporter_endpoints(request: FixtureRequest) -> None:
    """The exporter serves its documented endpoints correctly.

    Verifies /healthz and /readyz return 200 once the pod is ready and that
    /metrics returns 200 on the exporter port, scraped from the pod IP because
    the Service is headless. The body must end with ``# EOF`` and contain
    ``# HELP``/``# TYPE`` lines.

    Preconditions:
        - Lab has PTP configured (lab_has_ptp).

    Setup:
        - Connect to the lab, record the application state and ensure ptp-metrics-exporter is applied.

    Test Steps:
        1. Wait for the exporter pods to be Ready.
        2. Verify /healthz, /readyz and /metrics return 200.
        3. Verify the /metrics body is a valid OpenMetrics document.

    Teardown:
        - Restore the application status, host labels and user overrides recorded at setup, and verify them.
    """
    get_logger().log_setup_step("Connect to the lab, determine the PTP hosts and record the current state")
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    app_name = ConfigurationManager.get_app_config().get_ptp_metrics_exporter_app_name()
    base_path = ConfigurationManager.get_app_config().get_base_application_path()
    exporter_keywords = PtpMetricsExporterKeywords(ssh_connection)
    host_names = exporter_keywords.get_ptp_hosts()
    exporter_keywords.take_snapshot_and_register_restore(request, app_name, base_path, host_names)

    get_logger().log_setup_step("Ensure ptp-metrics-exporter is applied")
    exporter_keywords.ensure_exporter_applied(app_name, base_path, host_names)

    get_logger().log_test_case_step("Wait for the exporter pods to be Ready")
    KubectlWaitPodKeywords(ssh_connection).wait_for_all_pods_ready(NAMESPACE, timeout=PODS_TIMEOUT_SECONDS)
    pod = exporter_keywords.get_exporter_pod()

    get_logger().log_test_case_step("Verify /healthz, /readyz and /metrics return 200")
    validate_equals(exporter_keywords.get_endpoint_status_code(pod, "/healthz"), 200, "/healthz returns 200")
    validate_equals(exporter_keywords.get_endpoint_status_code(pod, "/readyz"), 200, "/readyz returns 200 once ready")
    validate_equals(exporter_keywords.get_endpoint_status_code(pod, "/metrics"), 200, "/metrics returns 200")

    get_logger().log_test_case_step("Verify the /metrics body is a valid OpenMetrics document")
    metrics = exporter_keywords.scrape_metrics(pod)
    validate_equals(metrics.ends_with_eof_marker(), True, "/metrics body ends with the OpenMetrics terminator # EOF")
    validate_greater_than(metrics.get_help_line_count(), 0, "/metrics body contains # HELP lines")
    validate_greater_than(metrics.get_type_line_count(), 0, "/metrics body contains # TYPE lines")


@mark.p0
@mark.lab_has_ptp
def test_ptp_metrics_exporter_attack_surface(request: FixtureRequest) -> None:
    """Only the three documented endpoints respond; others return 404.

    Confirms /metrics, /healthz and /readyz are served while unknown paths
    (/admin, /debug, /) return 404. Holds regardless of PTP data, so readiness
    is not required (/readyz may legitimately be 503 while no collector is
    ready). The application still has to be applied, which needs a PTP
    instance on a labelled host (lab_has_ptp).

    Preconditions:
        - Lab has PTP configured (lab_has_ptp); the app is installed on entry if absent.

    Setup:
        - Connect to the lab, record the application state and ensure ptp-metrics-exporter is applied.

    Test Steps:
        1. Wait for the exporter pods to be Running.
        2. Verify /healthz and /metrics return 200 and /readyz returns 200 or 503.
        3. Verify unknown paths return 404.

    Teardown:
        - Restore the application status, host labels and user overrides recorded at setup, and verify them.
    """
    get_logger().log_setup_step("Connect to the lab, determine the PTP hosts and record the current state")
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    app_name = ConfigurationManager.get_app_config().get_ptp_metrics_exporter_app_name()
    base_path = ConfigurationManager.get_app_config().get_base_application_path()
    exporter_keywords = PtpMetricsExporterKeywords(ssh_connection)
    host_names = exporter_keywords.get_ptp_hosts()
    exporter_keywords.take_snapshot_and_register_restore(request, app_name, base_path, host_names)

    get_logger().log_setup_step("Ensure ptp-metrics-exporter is applied")
    exporter_keywords.ensure_exporter_applied(app_name, base_path, host_names)

    get_logger().log_test_case_step("Wait for the exporter pods to be Running")
    KubectlGetPodsKeywords(ssh_connection).wait_for_pods_to_reach_status("Running", pod_names=[POD_PREFIX], namespace=NAMESPACE, timeout=PODS_TIMEOUT_SECONDS)
    pod = exporter_keywords.get_exporter_pod()

    get_logger().log_test_case_step("Verify the documented endpoints are served")
    validate_equals(exporter_keywords.get_endpoint_status_code(pod, "/healthz"), 200, "/healthz returns 200")
    validate_equals(exporter_keywords.get_endpoint_status_code(pod, "/metrics"), 200, "/metrics returns 200")
    readyz_status = exporter_keywords.get_endpoint_status_code(pod, "/readyz")
    validate_equals(readyz_status in (200, 503), True, "/readyz returns 200 or 503 (a documented endpoint, never 404)")

    get_logger().log_test_case_step("Verify unknown paths return 404")
    for path in ("/admin", "/debug", "/"):
        validate_equals(exporter_keywords.get_endpoint_status_code(pod, path), 404, f"Unknown path {path} returns 404")


@mark.p0
@mark.lab_has_ptp
def test_ptp_metrics_exporter_instance_metric_mapping(request: FixtureRequest) -> None:
    """Each declared PTP instance is reflected in the exporter's /metrics.

    Keeps the declared ptp4l/phc2sys/ts2phc instances whose socket exists under
    /var/run/ (a declared instance with no live socket is a platform condition,
    not an exporter defect, so it is excluded rather than failed), and for each
    remaining instance verifies /metrics declares the ``# TYPE`` line of each
    metric family of the service and, for each family the exporter always emits
    for that service, exposes at least one sample with ``instance="<name>"`` (the
    bare instance name). Every such sample must carry a non-empty ``node`` label.
    This checks presence only and never judges the numeric value, so an instance
    that has no PTP data (NaN) passes.

    Preconditions:
        - Lab has PTP configured (lab_has_ptp) with real sockets.

    Setup:
        - Connect to the lab, record the application state and ensure ptp-metrics-exporter is applied.

    Test Steps:
        1. Wait for the exporter pods to be Ready and /readyz to return 200.
        2. Determine the declared instances that have a live socket on the active controller.
        3. Verify each of those instances maps to its endpoint metrics on the exporter pod of that controller.

    Teardown:
        - Restore the application status, host labels and user overrides recorded at setup, and verify them.
    """
    get_logger().log_setup_step("Connect to the lab, determine the PTP hosts and record the current state")
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    app_name = ConfigurationManager.get_app_config().get_ptp_metrics_exporter_app_name()
    base_path = ConfigurationManager.get_app_config().get_base_application_path()
    exporter_keywords = PtpMetricsExporterKeywords(ssh_connection)
    host_names = exporter_keywords.get_ptp_hosts()
    exporter_keywords.take_snapshot_and_register_restore(request, app_name, base_path, host_names)

    get_logger().log_setup_step("Ensure ptp-metrics-exporter is applied")
    exporter_keywords.ensure_exporter_applied(app_name, base_path, host_names)

    get_logger().log_test_case_step("Wait for the exporter pods to be Ready and /readyz to return 200")
    KubectlWaitPodKeywords(ssh_connection).wait_for_all_pods_ready(NAMESPACE, timeout=PODS_TIMEOUT_SECONDS)
    pod = exporter_keywords.get_exporter_pod_on_active_controller()
    validate_equals(exporter_keywords.get_endpoint_status_code(pod, "/readyz"), 200, "/readyz returns 200 before checking the metric mapping")

    get_logger().log_test_case_step("Determine the declared instances that have a live socket")
    declared_instances = exporter_keywords.get_declared_ptp_instances()
    validate_greater_than(len(declared_instances), 0, "At least one ptp4l/phc2sys/ts2phc instance is declared")
    live_instances = exporter_keywords.get_instances_with_live_socket()
    # The app is applied, so at least one socket exists by construction (the apply would have failed otherwise).
    validate_greater_than(len(live_instances), 0, f"at least one declared instance has a live socket under {PTP_SOCKET_DIR} (the app is applied, so this must hold)")

    get_logger().log_test_case_step("Verify each running instance maps to its endpoint metrics")
    for instance in live_instances:
        service = instance.get_service()
        # This exporter build labels each series by the bare instance name (e.g. instance="ptpinst0"), with no service prefix.
        instance_name = instance.get_name()
        exporter_keywords.wait_for_instance_exposed(pod, instance_name)

        metrics = exporter_keywords.scrape_metrics(pod)
        declared_families = metrics.get_declared_type_families()
        for family in FAMILIES_BY_SERVICE[service]:
            validate_equals(family in declared_families, True, f"# TYPE line present for {family} ({service})")
        for family in ALWAYS_EMITTED_FAMILIES_BY_SERVICE[service]:
            # The # TYPE lines are global, so an always-emitted family must also have a sample of this very instance.
            instance_labels = [labels for labels in metrics.get_label_sets_for_metric(family) if labels.get("instance") == instance_name]
            validate_greater_than(len(instance_labels), 0, f"{family} has at least one sample with instance={instance_name} ({service})")
            for labels in instance_labels:
                validate_equals(bool(labels.get("node")), True, f"{family} sample for {instance_name} carries a node label")


@mark.p1
@mark.lab_has_ptp
def test_ptp_metrics_exporter_helm_override_reapply(request: FixtureRequest) -> None:
    """The helm-override-update then re-apply cycle converges on a running app.

    The install/uninstall tests cover the initial apply and remove, but not the
    ``helm-override-update -> application-apply`` cycle on an already-running
    app. That cycle is exactly the path an app upversion exercises, so this test
    is a compatibility probe: it proves the exporter's override + apply
    mechanism converges against the Kubernetes of the lab it runs on, and that
    the app comes back healthy with its running metric series intact.

    Scope limitation (do not over-read): this proves convergence against the
    CURRENT lab only. It does NOT by itself guarantee that a future upversion
    keeps Kubernetes compatibility — that assurance comes from RE-RUNNING this
    test on each upversion. It validates presence/health only and never a
    metric value.

    Two client-facing overrides are exercised in sequence (log level, then the
    ptp4l collection interval); neither changes any metric value.

    Preconditions:
        - Lab has PTP configured (lab_has_ptp) with real sockets, so the pod can
          reach Ready and /readyz can return 200.

    Setup:
        - Connect to the lab, record the application state and ensure ptp-metrics-exporter is applied.

    Test Steps:
        1. Confirm the exporter is healthy and its series are present at entry.
        2. Apply the log-level override, re-apply, and confirm convergence:
           app applied, pod Ready, endpoints 200, series still present.
        3. Apply the collection-interval override, re-apply, and confirm
           convergence again.

    Teardown:
        - Restore the application status, host labels and user overrides recorded
          at setup (re-applying when the app was applied), and verify them.
    """
    get_logger().log_setup_step("Connect to the lab, determine the PTP hosts and record the current state")
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    app_name = ConfigurationManager.get_app_config().get_ptp_metrics_exporter_app_name()
    base_path = ConfigurationManager.get_app_config().get_base_application_path()
    exporter_keywords = PtpMetricsExporterKeywords(ssh_connection)
    host_names = exporter_keywords.get_ptp_hosts()
    exporter_keywords.take_snapshot_and_register_restore(request, app_name, base_path, host_names)

    get_logger().log_setup_step("Ensure ptp-metrics-exporter is applied")
    exporter_keywords.ensure_exporter_applied(app_name, base_path, host_names)

    get_logger().log_test_case_step("Confirm the exporter is healthy and its series are present at entry")
    exporter_keywords.verify_endpoints_and_series_present()

    get_logger().log_test_case_step("Apply the log-level override, re-apply, and confirm convergence")
    exporter_keywords.update_overrides_and_reapply(app_name, [OVERRIDE_LOG_LEVEL])
    exporter_keywords.verify_endpoints_and_series_present()

    get_logger().log_test_case_step("Apply the collection-interval override, re-apply, and confirm convergence")
    exporter_keywords.update_overrides_and_reapply(app_name, [OVERRIDE_COLLECTION_INTERVAL])
    exporter_keywords.verify_endpoints_and_series_present()
