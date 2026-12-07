from pytest import mark

from framework.logging.automation_logger import get_logger
from framework.validation.validation import validate_equals
from keywords.cloud_platform.applications.machine_operator.machine_operator_keywords import MachineOperatorKeywords
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords


@mark.p2
def test_machine_operator_helm_deployment():
    """
    Install (or upgrade) the Machine Operator with Helm from the OCI chart and verify the release is deployed.

    The chart reference, chart version, image registry and image tag must be set in the app config
    file. The chart and images are pulled anonymously, so the registry project must be public. The
    operator is left installed for the health and functional tests; test_machine_operator_helm_uninstall
    in test_machine_operator_uninstall.py removes it. A release that is already installed is upgraded.

    Steps:
        - Create the namespace if absent and run helm upgrade --install --wait.
        - Verify the Helm release is deployed.

    Raises:
        KeywordException: If an install setting is missing.
    """
    machine_operator = MachineOperatorKeywords(LabConnectionKeywords().get_active_controller_ssh())

    get_logger().log_test_case_step("Install the Machine Operator with Helm")
    release = machine_operator.install()

    get_logger().log_test_case_step("Verify the Helm release is deployed")
    validate_equals(release.get_status() if release else None, "deployed", "Machine Operator Helm release status")
