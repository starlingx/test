from pytest import mark

from framework.logging.automation_logger import get_logger
from framework.validation.validation import validate_equals
from keywords.cloud_platform.applications.machine_operator.machine_operator_keywords import MachineOperatorKeywords
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords


@mark.p2
def test_machine_operator_helm_uninstall():
    """
    Uninstall the Machine Operator Helm release and verify it is removed.

    The namespace and the CRDs the chart installed are left in place.

    Steps:
        - Verify the Helm release is installed.
        - Uninstall the release.
        - Verify the release is no longer listed.

    Raises:
        Exception: If the release is not installed before the uninstall or is still listed after it.
    """
    machine_operator = MachineOperatorKeywords(LabConnectionKeywords().get_active_controller_ssh())

    get_logger().log_test_case_step("Verify the Machine Operator Helm release is installed")
    validate_equals(machine_operator.is_installed(), True, "The Machine Operator Helm release should be installed")

    get_logger().log_test_case_step("Uninstall the Machine Operator Helm release")
    machine_operator.uninstall_if_present()

    get_logger().log_test_case_step("Verify the Helm release is removed")
    validate_equals(machine_operator.is_installed(), False, "The Machine Operator Helm release should be removed")
