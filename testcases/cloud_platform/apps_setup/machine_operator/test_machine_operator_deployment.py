from pytest import FixtureRequest, mark

from framework.logging.automation_logger import get_logger
from framework.validation.validation import validate_equals
from keywords.cloud_platform.applications.machine_operator.machine_operator_keywords import MachineOperatorKeywords
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords


@mark.p2
def test_machine_operator_helm_deployment(request: FixtureRequest):
    """
    Install (or upgrade) the Machine Operator with Helm from the OCI chart and verify the release is deployed.

    The chart reference, chart version, image registry and image tag must be set in the app config
    file. The chart and images are pulled anonymously, so the registry project must be public. If
    this test creates the release, it uninstalls it at the end; a release that was already installed
    is upgraded and left in place. The namespace and the CRDs are not removed.

    Steps:
        - Create the namespace if absent and run helm upgrade --install --wait.
        - Verify the Helm release is deployed.

    Args:
        request (FixtureRequest): pytest request, used to register the uninstall.

    Raises:
        KeywordException: If an install setting is missing.
    """
    machine_operator = MachineOperatorKeywords(LabConnectionKeywords().get_active_controller_ssh())

    if not machine_operator.is_installed():

        def uninstall() -> None:
            get_logger().log_teardown_step("Uninstall the Machine Operator release this test installed")
            machine_operator.uninstall_if_present()

        request.addfinalizer(uninstall)

    get_logger().log_test_case_step("Install the Machine Operator with Helm")
    release = machine_operator.install()

    get_logger().log_test_case_step("Verify the Helm release is deployed")
    validate_equals(release.get_status() if release else None, "deployed", "Machine Operator Helm release status")
