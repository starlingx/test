from pytest import FixtureRequest, mark

from framework.logging.automation_logger import get_logger
from keywords.cloud_platform.applications.machine_operator.machine_operator_keywords import MachineOperatorKeywords
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords


@mark.p2
def test_machine_operator_controller_deployment_ready(request: FixtureRequest):
    """
    Operator Health: the controller Deployment has rolled out, its pod is ready and has no restarts.

    The test does not depend on another test having run. If the Machine Operator is not installed,
    it installs it first and uninstalls the release at the end; an operator that is already installed
    is only checked and left in place.

    Args:
        request (FixtureRequest): pytest request, used to register the uninstall.

    Raises:
        KeywordException: If the operator has to be installed and an install setting is missing.
        TimeoutError: If the controller is not ready within the wait.
    """
    machine_operator = MachineOperatorKeywords(LabConnectionKeywords().get_active_controller_ssh())

    if not machine_operator.is_installed():
        get_logger().log_setup_step("Install the Machine Operator, which is not installed")

        def uninstall() -> None:
            get_logger().log_teardown_step("Uninstall the Machine Operator release this test installed")
            machine_operator.uninstall_if_present()

        request.addfinalizer(uninstall)
        machine_operator.install()

    get_logger().log_test_case_step("Verify the controller Deployment has rolled out and its pod is ready with no restarts")
    machine_operator.wait_for_controller_ready()
