"""Pod Security Admission tests for the istio application.

The istio application labels its istio-system namespace with the privileged Pod Security level
(enforce, warn and audit). The level cannot be lower: istio-cni-node adds network and system
capabilities and mounts host paths to configure pod networking, so the baseline and restricted
levels reject it. Without the labels the namespace falls back to the cluster default, and a
stricter default would stop istio-cni from running.
"""

from pytest import FixtureRequest, mark

from config.configuration_manager import ConfigurationManager
from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from framework.validation.validation import validate_equals, validate_greater_than
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.application.system_application_apply_keywords import SystemApplicationApplyKeywords
from keywords.cloud_platform.system.application.system_application_ensure_applied_keywords import SystemApplicationEnsureAppliedKeywords
from keywords.cloud_platform.system.application.system_application_remove_keywords import SystemApplicationRemoveKeywords
from keywords.cloud_platform.version_info.cloud_platform_software_version import CloudPlatformSoftwareVersion
from keywords.cloud_platform.version_info.cloud_platform_version_manager import CloudPlatformVersionManager
from keywords.k8s.namespace.kubectl_get_namespaces_keywords import KubectlGetNamespacesKeywords
from keywords.k8s.namespace.kubectl_label_namespace_keywords import KubectlLabelNamespaceKeywords
from keywords.k8s.pods.kubectl_get_pods_keywords import KubectlGetPodsKeywords

NAMESPACE = "istio-system"
# istio-cni-node and istiod pull no new image here, but they can restart after an apply.
POD_READY_TIMEOUT = 300
PSA_MODES = ("enforce", "warn", "audit")
PSA_PREFIX = "pod-security.kubernetes.io"


def _enforce_label(ssh_connection: SSHConnection) -> str:
    """Read the enforce label of the istio-system namespace.

    Args:
        ssh_connection (SSHConnection): SSH connection to the active controller.

    Returns:
        str: the label value, or an empty string when the label is not set.
    """
    return KubectlGetNamespacesKeywords(ssh_connection).get_namespace(NAMESPACE).get_namespace().get_label(f"{PSA_PREFIX}/enforce")


def _ensure_istio_applied(request: FixtureRequest, ssh_connection: SSHConnection) -> None:
    """Check the release carries the labels, and apply istio when it is not applied yet.

    The labels ship with the istio application from release 27.03 on, so an earlier release is a
    failed precondition; the test plan selects the releases. When this test has to
    upload and apply istio itself, it removes and deletes it again in teardown, which also
    deletes the istio-system namespace; a system where istio was already applied is left as is.

    Args:
        request (FixtureRequest): pytest request, used to register the teardown.
        ssh_connection (SSHConnection): SSH connection to the active controller.
    """
    sw_version = CloudPlatformVersionManager.get_sw_version()
    validate_equals(sw_version.is_after_or_equal_to(CloudPlatformSoftwareVersion.STARLINGX_13_0), True, f"release {sw_version} carries the istio-system Pod Security labels (27.03 or later)")

    app_config = ConfigurationManager.get_app_config()
    istio_name = app_config.get_istio_app_name()
    if SystemApplicationApplyKeywords(ssh_connection).is_already_applied(istio_name):
        return

    def teardown() -> None:
        """Remove and delete the istio application this test applied."""
        ssh = LabConnectionKeywords().get_active_controller_ssh()
        SystemApplicationRemoveKeywords(ssh).system_application_remove_and_delete_app(istio_name)

    request.addfinalizer(teardown)
    SystemApplicationEnsureAppliedKeywords(ssh_connection).ensure_application_applied(istio_name, f"{app_config.get_base_application_path()}{istio_name}*.tgz")


@mark.p2
def test_istio_namespace_enforces_privileged_psa(request: FixtureRequest) -> None:
    """Verify the istio-system namespace carries the privileged Pod Security labels.

    Test Steps:
        - Check the release is 27.03 or later, and apply istio if it is not applied
        - Read the enforce, warn and audit labels and their versions on istio-system
        - Expect all three modes at privileged with version latest
        - Expect every pod in istio-system to reach Running (or Completed for job pods)
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    get_logger().log_test_case_step("Apply istio if it is not applied")
    _ensure_istio_applied(request, ssh_connection)

    get_logger().log_test_case_step(f"Read the Pod Security labels on {NAMESPACE}")
    namespace = KubectlGetNamespacesKeywords(ssh_connection).get_namespace(NAMESPACE).get_namespace()
    for mode in PSA_MODES:
        validate_equals(namespace.get_label(f"{PSA_PREFIX}/{mode}"), "privileged", f"{NAMESPACE} {PSA_PREFIX}/{mode}")
        validate_equals(namespace.get_label(f"{PSA_PREFIX}/{mode}-version"), "latest", f"{NAMESPACE} {PSA_PREFIX}/{mode}-version")

    get_logger().log_test_case_step(f"Wait for every pod in {NAMESPACE} to reach Running or Completed under enforce=privileged")
    pods_keywords = KubectlGetPodsKeywords(ssh_connection)
    pods = pods_keywords.get_pods(namespace=NAMESPACE).get_pods()
    validate_greater_than(len(pods), 0, f"{NAMESPACE} has pods")
    pods_keywords.wait_for_pods_to_reach_status(["Running", "Completed"], namespace=NAMESPACE, timeout=POD_READY_TIMEOUT)


@mark.p2
def test_istio_cni_requires_privileged_psa(request: FixtureRequest) -> None:
    """Verify istio-cni-node would be rejected below the privileged level.

    A server-side dry run of enforce=baseline on istio-system lists the pods the API server would
    reject. istio-cni-node must be among them, which is why the namespace is labelled privileged.
    The dry run changes nothing, and the enforce label must still be privileged afterwards.

    Test Steps:
        - Check the release is 27.03 or later, and apply istio if it is not applied
        - Dry-run enforce=baseline on istio-system and expect a violation naming istio-cni-node
        - Expect the live enforce label to be unchanged by the dry run
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    get_logger().log_test_case_step("Apply istio if it is not applied")
    _ensure_istio_applied(request, ssh_connection)

    enforce_before = _enforce_label(ssh_connection)

    def restore_enforce_label() -> None:
        """Put the enforce label back to its value before the test if the dry run ever wrote it."""
        ssh = LabConnectionKeywords().get_active_controller_ssh()
        if _enforce_label(ssh) == enforce_before:
            return
        label_keywords = KubectlLabelNamespaceKeywords(ssh)
        if enforce_before:
            label_keywords.label_namespace(NAMESPACE, f"{PSA_PREFIX}/enforce", enforce_before)
        else:
            label_keywords.remove_label(NAMESPACE, f"{PSA_PREFIX}/enforce")

    request.addfinalizer(restore_enforce_label)

    get_logger().log_test_case_step(f"Dry-run enforce=baseline on {NAMESPACE}")
    output = KubectlLabelNamespaceKeywords(ssh_connection).dry_run_label_namespace(NAMESPACE, f"{PSA_PREFIX}/enforce", "baseline")
    validate_equals(output.has_violation_for_pod_prefix("istio-cni-node"), True, f"baseline must report istio-cni-node as violating in {NAMESPACE}")

    get_logger().log_test_case_step("Check the dry run left the enforce label unchanged")
    validate_equals(_enforce_label(ssh_connection), enforce_before, "the dry run must not change the enforce label")
