"""IPsec policy-operator late Service binding tests."""

from pytest import FixtureRequest, mark

from config.configuration_manager import ConfigurationManager
from framework.logging.automation_logger import get_logger
from framework.validation.validation import validate_equals, validate_greater_than, validate_not_equals, validate_str_contains
from keywords.cloud_platform.applications.ipsec_policy_enforcement_keywords import IPsecPolicyEnforcementKeywords
from keywords.cloud_platform.applications.ipsec_policy_keywords import APPLICATION_NAME, IPsecPolicyKeywords
from keywords.cloud_platform.applications.ipsec_policy_state_keywords import IPsecPolicyStateKeywords
from keywords.cloud_platform.applications.object.ipsec_policy_traffic_input import IPsecPolicyTrafficInput
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.application.system_application_list_keywords import SystemApplicationListKeywords

BUNDLED_APPLICATIONS_DIR = "/usr/local/share/applications/helm"


@mark.p2
@mark.lab_has_standby_controller
def test_ipsec_policy_service_late_binding(request: FixtureRequest) -> None:
    """Verify a policy accepts a Service that does not exist yet and follows it through removal and recreation.

    A policy is created before its Service. It must be accepted and publish nothing. Once the
    Service and its endpoint on another node exist, the node ConfigMaps, the generated
    configuration and the loaded connections must select exactly that endpoint, and traffic must
    use the installed tunnel. While the Service exists, the same policy with a port the Service
    does not expose must be rejected, which a Service that does not exist yet cannot be checked
    for. After the Service is deleted, the selectors must disappear while the
    policy and an unrelated policy remain. After the Service and a new endpoint are created, only
    the new endpoint must be selected and traffic must use the tunnel again.

    Preconditions:
        - Exclusively assigned disposable AIO-DX or Standard lab with at least two eligible nodes.
        - ipsec-policy-operator is uploaded or applied from the release bundle.
        - applications.ipsec-policy-operator.traffic_image is a reachable, digest-pinned
          Python-capable image in the app_upgrade_compat configuration.

    Setup:
        - Apply the uploaded ipsec-policy-operator from the release bundle if needed.
        - Wait for the policy agents, read the cluster-host IP family and resolve two eligible nodes.
        - Create an unrelated policy with an existing Service and wait for its selectors.

    Test Steps:
        1. Create a policy for a Service that does not exist and verify no node publishes it.
        2. Create the workloads and the Service and verify every node selects exactly its endpoint.
        3. Reject the policy with a port the existing Service does not expose and verify it is unchanged.
        4. Verify the traffic uses an installed tunnel with advancing kernel counters on both hosts.
        5. Delete the Service and verify the selectors disappear and both policies remain.
        6. Create the Service with a new endpoint and verify only the new endpoint is selected.
        7. Verify the traffic uses an installed tunnel again and the unrelated selectors are unchanged.

    Teardown:
        - Delete owned policies, Services, pods and namespaces of every scenario.
        - Return the application to its original uploaded state if setup applied it.
        - Preserve pre-existing policies.

    Args:
        request (FixtureRequest): Owner of ordered recovery finalizers.
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    policy_keywords = IPsecPolicyKeywords(ssh_connection)
    enforcement = IPsecPolicyEnforcementKeywords(ssh_connection)
    image = ConfigurationManager.get_app_upgrade_compat_config().get_ipsec_traffic_image()
    late_port = 18080
    unrelated_port = late_port + 1
    unexposed_port = late_port + 2
    # The test creates and deletes policies of its own, which the policy fixtures only allow on a lab
    # held exclusively by this test.
    exclusive = True

    get_logger().log_setup_step("Apply the bundled application if it is only uploaded")
    applications = SystemApplicationListKeywords(ssh_connection).get_system_application_list()
    validate_equals(applications.application_exists(APPLICATION_NAME), True, f"{APPLICATION_NAME} is uploaded or applied")
    version = applications.get_application(APPLICATION_NAME).get_version()
    IPsecPolicyStateKeywords(ssh_connection).prepare_application(request.addfinalizer, f"{BUNDLED_APPLICATIONS_DIR}/{APPLICATION_NAME}-{version}.tgz", version, exclusive=exclusive)

    get_logger().log_setup_step("Wait for the policy agents, read the cluster-host IP family and resolve two eligible nodes")
    policy_keywords.wait_for_agents_ready()
    family = enforcement.get_cluster_host_family()
    nodes = policy_keywords.get_eligible_nodes(family).get_node_names()
    validate_greater_than(len(nodes), 1, f"At least two eligible nodes with an IPv{family} address")
    client_node, server_node = nodes[0], nodes[1]
    get_logger().log_info(f"IPv{family} flow from {client_node} to {server_node}")
    client_connection = LabConnectionKeywords().get_ssh_for_hostname(client_node)
    server_connection = LabConnectionKeywords().get_ssh_for_hostname(server_node)
    node_connections = {client_node: client_connection, server_node: server_connection}

    get_logger().log_setup_step("Create an unrelated policy with an existing Service and wait for its selectors")
    unrelated = enforcement.create_scenario(request.addfinalizer, IPsecPolicyTrafficInput(image, client_node, server_node, "tcp", unrelated_port, family), True, exclusive)
    unrelated_address = unrelated.get_traffic().wait_for_endpoint()
    unrelated_before = enforcement.wait_for_selectors(unrelated, node_connections, [unrelated_address], [])

    get_logger().log_test_case_step("Create a policy for a Service that does not exist and verify no node publishes it")
    late = enforcement.create_deferred_scenario(request.addfinalizer, IPsecPolicyTrafficInput(image, client_node, server_node, "tcp", late_port, family), exclusive)
    late_traffic = late.get_traffic()
    validate_equals(late_traffic.get_policy_name() in policy_keywords.get_policy_snapshot(), True, "The policy of the absent Service was accepted")
    for node, reading in enforcement.wait_for_selectors(late, node_connections, [], []).items():
        get_logger().log_info(f"Selectors on {node} before the Service exists: {reading}")
        validate_equals(reading.get_configmap_child_names(), [], f"ConfigMap children of the absent Service on {node}")
        validate_equals(reading.has_child_in_file(), False, f"Generated configuration child of the absent Service on {node}")
        validate_equals(reading.has_child_loaded(), False, f"Loaded connection child of the absent Service on {node}")

    get_logger().log_test_case_step("Create the workloads and the Service and verify every node selects exactly its endpoint")
    first_address = enforcement.bind_service(late)
    first_selector = late_traffic.get_endpoint_selector(first_address)
    for node, reading in enforcement.wait_for_selectors(late, node_connections, [first_address], []).items():
        get_logger().log_info(f"Selectors on {node} after the Service exists: {reading}")
        validate_equals(reading.get_configmap_endpoints(), [first_selector], f"ConfigMap endpoints of the Service on {node}")

    get_logger().log_test_case_step("Reject the policy with a port the existing Service does not expose and verify it is unchanged")
    service = late_traffic.get_service_name()
    policies_with_service = policy_keywords.get_policy_snapshot()
    # The same name updates the policy of the absent Service, so the webhook checks the port against the
    # Service's endpoint instead of reporting a duplicate policy for the Service.
    output = late_traffic.apply_service_policy_with_error(f"tcp/{unexposed_port}", "policy", service)
    validate_str_contains(output, f'admission webhook "vipsecpolicy.kb.io" denied the request: service: {service} - is not running on Protocol/Port: tcp/{unexposed_port}', "Policy with a port the existing Service does not expose is rejected")
    validate_equals(policy_keywords.get_policy_snapshot(), policies_with_service, "Policies unchanged after the rejected port")

    get_logger().log_test_case_step("Verify the traffic uses an installed tunnel with advancing kernel counters on both hosts")
    first_evidence = enforcement.verify_selected_flow(late, client_connection, server_connection)
    get_logger().log_info(f"Late-bound flow evidence: {first_evidence}")

    get_logger().log_test_case_step("Delete the Service and verify the selectors disappear and both policies remain")
    policies_before = policy_keywords.get_policy_snapshot()
    late_traffic.delete_service()
    for node, reading in enforcement.wait_for_selectors(late, node_connections, [], [first_address]).items():
        get_logger().log_info(f"Selectors on {node} after the Service is deleted: {reading}")
        validate_equals(reading.get_configmap_child_names(), [], f"ConfigMap children of the deleted Service on {node}")
    validate_equals(policy_keywords.get_policy_snapshot(), policies_before, "Both policies are unchanged after the Service is deleted")

    get_logger().log_test_case_step("Create the Service with a new endpoint and verify only the new endpoint is selected")
    late_traffic.recreate_server()
    second_address = late_traffic.create_service()
    validate_not_equals(second_address, first_address, "The recreated server has a new endpoint address")
    second_selector = late_traffic.get_endpoint_selector(second_address)
    for node, reading in enforcement.wait_for_selectors(late, node_connections, [second_address], [first_address]).items():
        get_logger().log_info(f"Selectors on {node} after the endpoint is recreated: {reading}")
        validate_equals(reading.get_configmap_endpoints(), [second_selector], f"ConfigMap endpoints of the recreated Service on {node}")

    get_logger().log_test_case_step("Verify the traffic uses an installed tunnel again and the unrelated selectors are unchanged")
    second_evidence = enforcement.verify_selected_flow(late, client_connection, server_connection)
    get_logger().log_info(f"Recreated flow evidence: {second_evidence}")
    for node, reading in enforcement.wait_for_selectors(unrelated, node_connections, [unrelated_address], []).items():
        validate_equals(reading.get_configmap_endpoints(), unrelated_before[node].get_configmap_endpoints(), f"ConfigMap endpoints of the unrelated Service on {node}")
        validate_equals(reading.get_configmap_child_names(), unrelated_before[node].get_configmap_child_names(), f"ConfigMap children of the unrelated Service on {node}")
    validate_equals(policy_keywords.get_policy_snapshot(), policies_before, "Both policies are unchanged after the Service is recreated")
