"""IPsec policy-operator application lifecycle tests."""

from pytest import FixtureRequest, mark

from framework.logging.automation_logger import get_logger
from framework.validation.validation import validate_equals, validate_str_contains
from keywords.cloud_platform.applications.ipsec_policy_keywords import APPLICATION_NAME
from keywords.cloud_platform.applications.ipsec_policy_state_keywords import IPsecPolicyStateKeywords
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.application.system_application_apply_keywords import SystemApplicationApplyKeywords
from keywords.cloud_platform.system.application.system_application_list_keywords import SystemApplicationListKeywords
from keywords.cloud_platform.system.show.system_show_keywords import SystemShowKeywords
from keywords.k8s.get_resource.kubectl_get_resource_keywords import KubectlGetResourceKeywords


@mark.p2
@mark.lab_is_simplex
def test_ipsec_policy_operator_rejects_simplex(request: FixtureRequest) -> None:
    """Verify applying the ipsec-policy-operator application is rejected on an AIO-SX lab.

    The application protects traffic between hosts, so its lifecycle semantic check
    refuses the apply on a single-node system. The test requires that exact rejection,
    which tells it apart from a CLI, transport or chart failure, and that the
    application stays uploaded with no workload deployed. No policy traffic is tested.

    Preconditions:
        - AIO-SX lab.
        - ipsec-policy-operator is uploaded and not applied.

    Setup:
        - Verify the system mode is simplex.
        - Record the uploaded application and register its restoration.

    Test Steps:
        1. Attempt to apply the application and require the multi-node-only rejection.
        2. Verify the application is still uploaded in the same version.
        3. Verify no workload was deployed in the application namespace.

    Teardown:
        - Return the application to the uploaded state if the apply was accepted.

    Args:
        request (FixtureRequest): Owner of the recovery finalizer.
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    applications = SystemApplicationListKeywords(ssh_connection)
    expected_rejection = "Cannot apply application: the app is only for multiple nodes system."

    get_logger().log_setup_step("Verify the lab is simplex and register the application recovery")
    validate_equals(SystemShowKeywords(ssh_connection).system_show().get_system_show_object().get_system_mode(), "simplex", "System mode of the lab")
    baseline = applications.get_application_state(APPLICATION_NAME)
    state = IPsecPolicyStateKeywords(ssh_connection)
    state.record_uploaded_application()
    request.addfinalizer(state.restore_application)
    get_logger().log_info(f"Application {APPLICATION_NAME} before the apply attempt: {baseline}")

    get_logger().log_test_case_step("Attempt to apply the application and require the rejection")
    output = SystemApplicationApplyKeywords(ssh_connection).system_application_apply_with_error(APPLICATION_NAME)
    validate_str_contains(output, expected_rejection, "Apply rejected by the multi-node-only semantic check")

    get_logger().log_test_case_step("Verify the application is still uploaded")
    validate_equals(applications.get_application_state(APPLICATION_NAME), baseline, "Application version and status after the rejected apply")

    get_logger().log_test_case_step("Verify no workload was deployed")
    validate_equals(KubectlGetResourceKeywords(ssh_connection).is_namespace_empty(APPLICATION_NAME), True, f"No workload in the {APPLICATION_NAME} namespace")
