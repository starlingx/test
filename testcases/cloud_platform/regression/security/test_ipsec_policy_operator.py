"""IPsec policy-operator functional tests."""

from pytest import FixtureRequest, mark

from config.configuration_manager import ConfigurationManager
from framework.logging.automation_logger import get_logger
from framework.validation.validation import validate_equals, validate_greater_than, validate_str_contains
from keywords.cloud_platform.applications.ipsec_policy_keywords import APPLICATION_NAME, IPsecPolicyKeywords
from keywords.cloud_platform.applications.ipsec_policy_traffic_keywords import IPsecPolicyTrafficKeywords
from keywords.cloud_platform.applications.object.ipsec_policy_list_output import IPsecPolicyListOutput
from keywords.cloud_platform.applications.object.ipsec_policy_traffic_input import IPsecPolicyTrafficInput
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.application.system_application_list_keywords import SystemApplicationListKeywords

BUNDLED_APPLICATIONS_DIR = "/usr/local/share/applications/helm"


# --- Test Helpers ---
def verify_policy_rejected(traffic: IPsecPolicyTrafficKeywords, policy_keywords: IPsecPolicyKeywords, ports: str, suffix: str, service: str, expected_message: str, expected_policies: IPsecPolicyListOutput) -> None:
    """Apply one policy request, require the exact webhook rejection and unchanged policies.

    Args:
        traffic (IPsecPolicyTrafficKeywords): Owned policy and traffic fixture keywords.
        policy_keywords (IPsecPolicyKeywords): Policy readers.
        ports (str): Policy serviceports value to request.
        suffix (str): Owned policy name suffix. An existing suffix makes the request an update.
        service (str): Target Service name in the owned namespace.
        expected_message (str): Exact message the webhook must return.
        expected_policies (IPsecPolicyListOutput): Policies that must be unchanged after the rejection.
    """
    output = traffic.apply_service_policy_with_error(ports, suffix, service)
    validate_str_contains(output, f'admission webhook "vipsecpolicy.kb.io" denied the request: {expected_message}', f"Webhook rejected '{ports}' for '{service}'")
    validate_equals(policy_keywords.get_policies(), expected_policies, f"Policies unchanged after rejecting '{ports}'")


# --- Test Functions ---
@mark.p2
@mark.lab_has_standby_controller
def test_ipsec_policy_webhook_validation(request: FixtureRequest) -> None:
    """Verify the IPsecPolicy validating webhook rejects invalid requests.

    Verifies exact rejection of unsupported protocols, out-of-range ports, protocol
    and port mismatches against an existing Service, duplicate creation for a
    protected Service and invalid updates. Each rejection must leave every policy
    unchanged, and a valid policy is accepted between the rejections. Duplicate-on-update
    behavior and Services that do not exist yet are not covered.

    Preconditions:
        - Exclusively assigned disposable AIO-DX or Standard lab with at least two eligible nodes.
        - ipsec-policy-operator is uploaded or applied from the release bundle.
        - applications.ipsec-policy-operator.traffic_image is a reachable, digest-pinned
          Python-capable image in the app_upgrade_compat configuration.

    Setup:
        - Apply the uploaded ipsec-policy-operator from the release bundle if needed.
        - Capture baseline application and policy state with recovery registered.
        - Create an owned namespace, backend pod and Service with a ready endpoint.

    Test Steps:
        1. Reject invalid protocol and out-of-range ports on create.
        2. Reject a protocol and a port that the Service endpoint does not expose on create.
        3. Create a valid policy for the Service.
        4. Reject a second policy for the already protected Service.
        5. Reject invalid protocol, port and mismatches when updating the valid policy.
        6. Verify the valid policy is unchanged and the manager and agents are ready.

    Teardown:
        - Delete owned policies, Service, pod and namespace.
        - Return the application to its original uploaded state if setup applied it.
        - Preserve pre-existing policies.

    Args:
        request (FixtureRequest): Owner of ordered recovery finalizers.
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    policy_keywords = IPsecPolicyKeywords(ssh_connection)
    traffic = IPsecPolicyTrafficKeywords(ssh_connection)
    image = ConfigurationManager.get_app_upgrade_compat_config().get_ipsec_traffic_image()
    protocol = "tcp"
    port = 18080
    valid_ports = f"{protocol}/{port}"
    unexposed_protocol = "udp"
    unexposed_port = port + 1
    # The test creates and deletes policies of its own, which the policy fixtures only allow on a lab
    # held exclusively by this test.
    exclusive = True

    get_logger().log_setup_step("Apply the bundled application if it is only uploaded")
    applications = SystemApplicationListKeywords(ssh_connection).get_system_application_list()
    validate_equals(applications.application_exists(APPLICATION_NAME), True, f"{APPLICATION_NAME} is uploaded or applied")
    version = applications.get_application(APPLICATION_NAME).get_version()
    traffic.get_state_keywords().prepare_application(request.addfinalizer, f"{BUNDLED_APPLICATIONS_DIR}/{APPLICATION_NAME}-{version}.tgz", version, exclusive=exclusive)

    get_logger().log_setup_step("Capture baseline and create owned backend Service")
    traffic.capture_state(request.addfinalizer, exclusive=exclusive)
    baseline = policy_keywords.get_policies()
    nodes = policy_keywords.get_eligible_nodes().get_node_names()
    validate_greater_than(len(nodes), 1, "At least two eligible nodes")
    traffic.create_traffic_fixture(IPsecPolicyTrafficInput(image, nodes[0], nodes[1], protocol, port))
    run_id = traffic.get_state_keywords().get_run_id()
    service = f"{run_id}-service"
    absent_service = f"{run_id}-absent"

    get_logger().log_test_case_step("Reject invalid protocol and out-of-range ports on create")
    verify_policy_rejected(traffic, policy_keywords, f"icmp/{port}", "invalid-protocol", absent_service, f"{run_id} - Protocol not valid: icmp", baseline)
    verify_policy_rejected(traffic, policy_keywords, f"{protocol}/0", "port-zero", absent_service, f"{run_id} - Port not valid: 0", baseline)
    verify_policy_rejected(traffic, policy_keywords, f"{protocol}/65536", "port-high", absent_service, f"{run_id} - Port not valid: 65536", baseline)

    get_logger().log_test_case_step("Reject a protocol and a port the Service endpoint does not expose on create")
    verify_policy_rejected(traffic, policy_keywords, f"{unexposed_protocol}/{port}", "unexposed-protocol", service, f"service: {service} - is not running on Protocol: {unexposed_protocol}", baseline)
    verify_policy_rejected(traffic, policy_keywords, f"{protocol}/{unexposed_port}", "unexposed-port", service, f"service: {service} - is not running on Protocol/Port: {protocol}/{unexposed_port}", baseline)

    get_logger().log_test_case_step("Create a valid policy for the Service")
    traffic.create_service_policy()
    control = policy_keywords.get_policies()
    validate_equals(set(control.get_policy_names()) - set(baseline.get_policy_names()), {f"{run_id}-policy"}, "Only the valid policy was added")

    get_logger().log_test_case_step("Reject a second policy for the already protected Service")
    verify_policy_rejected(traffic, policy_keywords, valid_ports, "duplicate", service, f"an IPsecPolicy for this Service already exists: {run_id}", control)

    get_logger().log_test_case_step("Reject invalid updates of the valid policy")
    verify_policy_rejected(traffic, policy_keywords, f"icmp/{port}", "policy", service, f"{run_id} - Protocol not valid: icmp", control)
    verify_policy_rejected(traffic, policy_keywords, f"{protocol}/65536", "policy", service, f"{run_id} - Port not valid: 65536", control)
    verify_policy_rejected(traffic, policy_keywords, f"{unexposed_protocol}/{port}", "policy", service, f"service: {service} - is not running on Protocol: {unexposed_protocol}", control)
    verify_policy_rejected(traffic, policy_keywords, f"{protocol}/{unexposed_port}", "policy", service, f"service: {service} - is not running on Protocol/Port: {protocol}/{unexposed_port}", control)

    get_logger().log_test_case_step("Verify the valid policy is unchanged and the manager and agents are ready")
    validate_equals(policy_keywords.get_policies(), control, "Valid policy unchanged by the rejected requests")
    policy_keywords.wait_for_agents_ready()
    get_logger().log_info(f"Running images after the rejected requests: {policy_keywords.get_running_images().get_log_summary()}")
