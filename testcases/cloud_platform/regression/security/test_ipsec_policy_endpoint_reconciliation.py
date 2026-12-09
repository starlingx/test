"""IPsec policy-operator EndpointSlice reconciliation tests."""

from pytest import FixtureRequest, mark

from config.configuration_manager import ConfigurationManager
from framework.logging.automation_logger import get_logger
from framework.validation.validation import validate_equals, validate_greater_than, validate_list_contains, validate_not_equals
from keywords.cloud_platform.applications.ipsec_policy_enforcement_keywords import IPsecPolicyEnforcementKeywords
from keywords.cloud_platform.applications.ipsec_policy_keywords import APPLICATION_NAME, IPsecPolicyKeywords
from keywords.cloud_platform.applications.ipsec_policy_state_keywords import IPsecPolicyStateKeywords
from keywords.cloud_platform.applications.object.ipsec_policy_traffic_input import IPsecPolicyTrafficInput
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.application.system_application_list_keywords import SystemApplicationListKeywords

BUNDLED_APPLICATIONS_DIR = "/usr/local/share/applications/helm"


@mark.p2
@mark.lab_has_standby_controller
def test_ipsec_policy_endpoint_reconciliation(request: FixtureRequest) -> None:
    """Verify a policy follows its backend endpoints through pod replacement and replica scaling.

    A policy selects a Service whose backend is a Deployment pinned to one node. After the backend
    pod is replaced, the EndpointSlice must publish a new pod UID and IP, and the node ConfigMaps,
    the generated configuration and the loaded connections of every policy node must select exactly
    the new endpoint and no longer the old one. The same must hold after the backend is scaled up
    and back down. After each change, traffic to the current endpoint must use an installed tunnel
    with advancing kernel counters. The policy and an unrelated policy and Service must remain.

    Preconditions:
        - Exclusively assigned disposable AIO-DX or Standard lab with at least two eligible nodes.
        - ipsec-policy-operator is uploaded or applied from the release bundle.
        - applications.ipsec-policy-operator.traffic_image is a reachable, digest-pinned
          Python-capable image in the app_upgrade_compat configuration.

    Setup:
        - Apply the uploaded ipsec-policy-operator from the release bundle if needed.
        - Wait for the policy agents, read the cluster-host IP family and resolve the eligible nodes.
        - Create an unrelated policy with an existing Service and wait for its selectors.
        - Create the backend Deployment with one replica on the server node, its Service and its policy.

    Test Steps:
        1. Verify every node selects exactly the backend endpoint and traffic to it uses an installed tunnel.
        2. Replace the backend pod and verify the EndpointSlice publishes a new pod UID and IP.
        3. Verify every node selects exactly the new endpoint and none selects the old one.
        4. Verify traffic to the new endpoint uses an installed tunnel.
        5. Scale the backend to two replicas and verify every node selects exactly both endpoints.
        6. Verify traffic to the added endpoint uses an installed tunnel.
        7. Scale the backend back to one replica and verify every node selects only the remaining endpoint.
        8. Verify traffic to the remaining endpoint uses an installed tunnel and the unrelated policy is unchanged.

    Teardown:
        - Delete owned policies, Services, Deployments, pods and namespaces of every scenario.
        - Return the application to its original uploaded state if setup applied it.
        - Preserve pre-existing policies.

    Args:
        request (FixtureRequest): Owner of ordered recovery finalizers.
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    policy_keywords = IPsecPolicyKeywords(ssh_connection)
    enforcement = IPsecPolicyEnforcementKeywords(ssh_connection)
    image = ConfigurationManager.get_app_upgrade_compat_config().get_ipsec_traffic_image()
    backend_port = 18080
    unrelated_port = backend_port + 1
    # The test creates and deletes policies of its own, which the policy fixtures only allow on a lab
    # held exclusively by this test.
    exclusive = True

    get_logger().log_setup_step("Apply the bundled application if it is only uploaded")
    applications = SystemApplicationListKeywords(ssh_connection).get_system_application_list()
    validate_equals(applications.application_exists(APPLICATION_NAME), True, f"{APPLICATION_NAME} is uploaded or applied")
    version = applications.get_application(APPLICATION_NAME).get_version()
    IPsecPolicyStateKeywords(ssh_connection).prepare_application(request.addfinalizer, f"{BUNDLED_APPLICATIONS_DIR}/{APPLICATION_NAME}-{version}.tgz", version, exclusive=exclusive)

    get_logger().log_setup_step("Wait for the policy agents, read the cluster-host IP family and resolve the eligible nodes")
    policy_keywords.wait_for_agents_ready()
    family = enforcement.get_cluster_host_family()
    nodes = policy_keywords.get_eligible_nodes(family).get_node_names()
    validate_greater_than(len(nodes), 1, f"At least two eligible nodes with an IPv{family} address")
    client_node, server_node = nodes[0], nodes[1]
    get_logger().log_info(f"IPv{family} flow from {client_node} to the backend on {server_node}, selectors read on {nodes}")
    node_connections = {node: LabConnectionKeywords().get_ssh_for_hostname(node) for node in nodes}
    client_connection = node_connections[client_node]
    server_connection = node_connections[server_node]

    get_logger().log_setup_step("Create an unrelated policy with an existing Service and wait for its selectors")
    unrelated = enforcement.create_scenario(request.addfinalizer, IPsecPolicyTrafficInput(image, client_node, server_node, "tcp", unrelated_port, family), True, exclusive)
    unrelated_address = unrelated.get_traffic().wait_for_endpoint()
    unrelated_before = enforcement.wait_for_selectors(unrelated, node_connections, [unrelated_address], [])

    get_logger().log_setup_step("Create the backend Deployment with one replica on the server node, its Service and its policy")
    backend = enforcement.create_scenario(request.addfinalizer, IPsecPolicyTrafficInput(image, client_node, server_node, "tcp", backend_port, family, server_replicas=1), True, exclusive)
    backend_traffic = backend.get_traffic()
    service = backend_traffic.get_service_name()
    # All backend endpoints run on the server node, so it receives the traffic and every other node sends it.
    expected_children = {node: [f"tcp_{service}_ingress"] if node == server_node else [f"tcp_{service}_egress"] for node in nodes}
    policies_before = policy_keywords.get_policy_snapshot()
    validate_equals(backend_traffic.get_policy_name() in policies_before, True, "The backend policy exists")

    get_logger().log_test_case_step("Verify every node selects exactly the backend endpoint and traffic to it uses an installed tunnel")
    first = backend_traffic.wait_for_server_endpoints(1)[0]
    get_logger().log_info(f"Backend endpoint: {first}")
    first_address = first.get_address()
    for node, reading in enforcement.wait_for_selectors(backend, node_connections, [first_address], []).items():
        get_logger().log_info(f"Selectors on {node} with the first backend pod: {reading}")
        validate_equals(reading.get_configmap_endpoints(), [backend_traffic.get_endpoint_selector(first_address)], f"ConfigMap endpoints of the backend on {node}")
        validate_equals(reading.get_configmap_child_names(), expected_children[node], f"ConfigMap children of the backend on {node}")
    first_evidence = enforcement.verify_selected_flow(backend, client_connection, server_connection, first_address)
    get_logger().log_info(f"First backend flow evidence: {first_evidence}")

    get_logger().log_test_case_step("Replace the backend pod and verify the EndpointSlice publishes a new pod UID and IP")
    backend_traffic.replace_server_pod(first.get_pod_name())
    replaced = backend_traffic.wait_for_server_endpoints(1)[0]
    get_logger().log_info(f"Replacement endpoint: {replaced}")
    replaced_address = replaced.get_address()
    validate_not_equals(replaced.get_pod_uid(), first.get_pod_uid(), "The replacement pod has a new UID")
    validate_not_equals(replaced_address, first_address, "The replacement pod has a new endpoint address")
    validate_equals(replaced.get_node_name(), server_node, "The replacement pod runs on the server node")

    get_logger().log_test_case_step("Verify every node selects exactly the new endpoint and none selects the old one")
    for node, reading in enforcement.wait_for_selectors(backend, node_connections, [replaced_address], [first_address]).items():
        get_logger().log_info(f"Selectors on {node} after the pod is replaced: {reading}")
        validate_equals(reading.get_configmap_endpoints(), [backend_traffic.get_endpoint_selector(replaced_address)], f"ConfigMap endpoints of the backend on {node} after the pod is replaced")
        validate_equals(reading.get_configmap_child_names(), expected_children[node], f"ConfigMap children of the backend on {node} after the pod is replaced")

    get_logger().log_test_case_step("Verify traffic to the new endpoint uses an installed tunnel")
    replaced_evidence = enforcement.verify_selected_flow(backend, client_connection, server_connection, replaced_address)
    get_logger().log_info(f"Replacement flow evidence: {replaced_evidence}")

    get_logger().log_test_case_step("Scale the backend to two replicas and verify every node selects exactly both endpoints")
    backend_traffic.scale_server(2)
    scaled = backend_traffic.wait_for_server_endpoints(2)
    get_logger().log_info(f"Scaled endpoints: {[str(endpoint) for endpoint in scaled]}")
    scaled_addresses = [endpoint.get_address() for endpoint in scaled]
    validate_list_contains(replaced_address, scaled_addresses, "The replacement pod's endpoint is kept after scaling up")
    for endpoint in scaled:
        validate_equals(endpoint.get_node_name(), server_node, f"Endpoint {endpoint.get_address()} runs on the server node")
    for node, reading in enforcement.wait_for_selectors(backend, node_connections, scaled_addresses, [first_address]).items():
        get_logger().log_info(f"Selectors on {node} after scaling up: {reading}")
        validate_equals(reading.get_configmap_endpoints(), sorted(backend_traffic.get_endpoint_selector(address) for address in scaled_addresses), f"ConfigMap endpoints of the backend on {node} after scaling up")
        validate_equals(reading.get_configmap_child_names(), expected_children[node], f"ConfigMap children of the backend on {node} after scaling up")

    get_logger().log_test_case_step("Verify traffic to the added endpoint uses an installed tunnel")
    added_address = next(address for address in scaled_addresses if address != replaced_address)
    added_evidence = enforcement.verify_selected_flow(backend, client_connection, server_connection, added_address)
    get_logger().log_info(f"Added endpoint flow evidence: {added_evidence}")

    get_logger().log_test_case_step("Scale the backend back to one replica and verify every node selects only the remaining endpoint")
    backend_traffic.scale_server(1)
    remaining = backend_traffic.wait_for_server_endpoints(1)[0]
    get_logger().log_info(f"Remaining endpoint: {remaining}")
    remaining_address = remaining.get_address()
    validate_list_contains(remaining_address, scaled_addresses, "The remaining endpoint is one of the scaled endpoints")
    validate_equals(remaining.get_node_name(), server_node, "The remaining pod runs on the server node")
    removed_addresses = [address for address in scaled_addresses if address != remaining_address]
    for node, reading in enforcement.wait_for_selectors(backend, node_connections, [remaining_address], removed_addresses + [first_address]).items():
        get_logger().log_info(f"Selectors on {node} after scaling down: {reading}")
        validate_equals(reading.get_configmap_endpoints(), [backend_traffic.get_endpoint_selector(remaining_address)], f"ConfigMap endpoints of the backend on {node} after scaling down")
        validate_equals(reading.get_configmap_child_names(), expected_children[node], f"ConfigMap children of the backend on {node} after scaling down")

    get_logger().log_test_case_step("Verify traffic to the remaining endpoint uses an installed tunnel and the unrelated policy is unchanged")
    remaining_evidence = enforcement.verify_selected_flow(backend, client_connection, server_connection, remaining_address)
    get_logger().log_info(f"Remaining endpoint flow evidence: {remaining_evidence}")
    validate_equals(unrelated.get_traffic().wait_for_endpoint(), unrelated_address, "The unrelated Service keeps its endpoint")
    for node, reading in enforcement.wait_for_selectors(unrelated, node_connections, [unrelated_address], []).items():
        validate_equals(reading.get_configmap_endpoints(), unrelated_before[node].get_configmap_endpoints(), f"ConfigMap endpoints of the unrelated Service on {node}")
        validate_equals(reading.get_configmap_child_names(), unrelated_before[node].get_configmap_child_names(), f"ConfigMap children of the unrelated Service on {node}")
    validate_equals(policy_keywords.get_policy_snapshot(), policies_before, "Both policies are unchanged after the endpoint changes")
