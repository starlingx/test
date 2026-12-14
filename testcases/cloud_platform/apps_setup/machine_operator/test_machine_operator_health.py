from pytest import FixtureRequest, mark

from framework.logging.automation_logger import get_logger
from keywords.cloud_platform.applications.machine_operator.machine_operator_keywords import MachineOperatorKeywords
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords


def _get_installed_machine_operator(request: FixtureRequest) -> MachineOperatorKeywords:
    """Connect to the active controller and make sure the Machine Operator is installed and deployed.

    The health tests do not depend on another test having run. If the Machine Operator is not
    installed, it is installed here and the release is uninstalled when the test ends; a release
    that is already present is left in place, and repaired first if it is not deployed.

    Args:
        request (FixtureRequest): pytest request, used to register the uninstall.

    Returns:
        MachineOperatorKeywords: Keywords bound to the active controller.
    """
    machine_operator = MachineOperatorKeywords(LabConnectionKeywords().get_active_controller_ssh())
    if not machine_operator.is_installed():
        get_logger().log_setup_step("Install the Machine Operator, which is not installed")

        def uninstall() -> None:
            get_logger().log_teardown_step("Uninstall the Machine Operator release this test installed")
            machine_operator.uninstall_if_present()

        request.addfinalizer(uninstall)
    machine_operator.install_if_not_deployed()
    return machine_operator


@mark.p2
def test_machine_operator_controller_deployment_ready(request: FixtureRequest):
    """
    Operator Health: the controller Deployment has rolled out, its pod is ready and has no restarts.

    Args:
        request (FixtureRequest): pytest request, used to register the uninstall.

    Raises:
        KeywordException: If the operator has to be installed and an install setting is missing.
        TimeoutError: If the controller is not ready within the wait.
    """
    machine_operator = _get_installed_machine_operator(request)
    get_logger().log_test_case_step("Verify the controller Deployment has rolled out and its pod is ready with no restarts")
    machine_operator.wait_for_controller_ready()


@mark.p2
def test_machine_operator_agent_daemonset_ready(request: FixtureRequest):
    """
    Operator Health: the agent DaemonSet has rolled out with one ready pod on each node, and no pod has restarted.

    Args:
        request (FixtureRequest): pytest request, used to register the uninstall.

    Raises:
        KeywordException: If the operator has to be installed and an install setting is missing.
        TimeoutError: If the agent pods are not ready within the wait.
    """
    machine_operator = _get_installed_machine_operator(request)
    get_logger().log_test_case_step("Verify the agent DaemonSet has one ready pod on each node with no restarts")
    machine_operator.wait_for_agent_ready()


@mark.p2
def test_machine_operator_crds_registered(request: FixtureRequest):
    """
    Operator Health: the Machine Operator CRDs are registered in the starlingx.io group.

    Args:
        request (FixtureRequest): pytest request, used to register the uninstall.

    Raises:
        KeywordException: If the operator has to be installed and an install setting is missing.
    """
    machine_operator = _get_installed_machine_operator(request)
    get_logger().log_test_case_step("Verify the Machine Operator CRDs are registered")
    machine_operator.validate_crds_registered()


@mark.p2
def test_machine_operator_webhooks_active(request: FixtureRequest):
    """
    Operator Health: the webhook server Deployment has rolled out and the validating and mutating webhook configurations have their entries.

    Args:
        request (FixtureRequest): pytest request, used to register the uninstall.

    Raises:
        KeywordException: If the operator has to be installed and an install setting is missing.
        TimeoutError: If the webhook server does not roll out within the wait.
    """
    machine_operator = _get_installed_machine_operator(request)
    get_logger().log_test_case_step("Verify the webhook server has rolled out and both webhook configurations have their entries")
    machine_operator.wait_for_webhooks_ready()
