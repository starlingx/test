"""IPsec policy-operator traffic enforcement tests."""

from pytest import FixtureRequest, mark

from config.configuration_manager import ConfigurationManager
from framework.logging.automation_logger import get_logger
from framework.validation.validation import validate_equals, validate_greater_than
from keywords.cloud_platform.applications.ipsec_policy_enforcement_keywords import IPsecPolicyEnforcementKeywords
from keywords.cloud_platform.applications.ipsec_policy_keywords import APPLICATION_NAME, IPsecPolicyKeywords
from keywords.cloud_platform.applications.ipsec_policy_state_keywords import IPsecPolicyStateKeywords
from keywords.cloud_platform.applications.object.ipsec_policy_traffic_input import IPsecPolicyTrafficInput
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.application.system_application_list_keywords import SystemApplicationListKeywords

BUNDLED_APPLICATIONS_DIR = "/usr/local/share/applications/helm"


@mark.p2
@mark.lab_has_standby_controller
def test_ipsec_policy_traffic_enforcement(request: FixtureRequest) -> None:
    """Verify policy-selected pod traffic uses its tunnel and other traffic does not.

    For TCP and UDP, in the primary IP family of the cluster-host network, a policy selects one Service port
    between two nodes. The selected flow must succeed through an installed tunnel
    whose kernel counters advance on both hosts. A different port and a different
    protocol, both to the selected backend pod and to another backend, and traffic
    between pods on the same host must succeed without any installed tunnel
    covering them and without changing the selected tunnel's counters. A capture of
    what the client node emits on the cluster-host interface shows the selected
    flow leaving as ESP of the selected tunnel and never in clear, and shows the
    flow of the different port leaving in clear, which proves that the capture can
    see cleartext.

    Preconditions:
        - Exclusively assigned disposable AIO-DX or Standard lab with at least two eligible nodes.
        - ipsec-policy-operator is uploaded or applied from the release bundle.
        - applications.ipsec-policy-operator.traffic_image is a reachable, digest-pinned
          Python-capable image in the app_upgrade_compat configuration.
        - tcpdump is installed on the policy nodes.

    Setup:
        - Apply the uploaded ipsec-policy-operator from the release bundle if needed.
        - Wait for the policy agents, read the cluster-host IP family and resolve two eligible nodes.

    Test Steps:
        For each of TCP and UDP:
        1. Create the selected flow, whose backend also answers on a non-selected port and protocol, a
           non-selected port, a non-selected protocol and a same-host scenario.
        2. Verify the selected flow uses an installed tunnel with advancing kernel counters on both hosts.
        3. Capture what the client emits and verify the selected flow leaves as ESP of the selected tunnel and never in clear.
        4. Verify each control flow works, is covered by no installed tunnel and leaves the selected counters unchanged.
        5. Capture what the client emits for the non-selected port and verify it leaves in clear and not in the selected tunnel.
        6. Remove the scenarios before the next protocol.

    Teardown:
        - Delete owned policies, Services, pods and namespaces of every scenario.
        - Stop and delete the packet captures.
        - Return the application to its original uploaded state if setup applied it.
        - Preserve pre-existing policies.

    Args:
        request (FixtureRequest): Owner of ordered recovery finalizers.
    """
    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    policy_keywords = IPsecPolicyKeywords(ssh_connection)
    enforcement = IPsecPolicyEnforcementKeywords(ssh_connection)
    image = ConfigurationManager.get_app_upgrade_compat_config().get_ipsec_traffic_image()
    selected_port = 18080
    control_port = selected_port + 1
    other_protocols = {"tcp": "udp", "udp": "tcp"}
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

    for protocol, other_protocol in other_protocols.items():
        get_logger().log_test_case_step(f"Create the selected flow and the control flow scenarios for {protocol.upper()}")
        selected_backend_listeners = [(protocol, control_port), (other_protocol, selected_port)]
        selected = enforcement.create_scenario(request.addfinalizer, IPsecPolicyTrafficInput(image, client_node, server_node, protocol, selected_port, family, additional_listeners=selected_backend_listeners), True, exclusive)
        other_port = enforcement.create_scenario(request.addfinalizer, IPsecPolicyTrafficInput(image, client_node, server_node, protocol, control_port, family), False, exclusive)
        other_protocol_scenario = enforcement.create_scenario(request.addfinalizer, IPsecPolicyTrafficInput(image, client_node, server_node, other_protocol, selected_port, family), False, exclusive)
        same_host = enforcement.create_scenario(request.addfinalizer, IPsecPolicyTrafficInput(image, client_node, client_node, protocol, selected_port, family, same_node=True), True, exclusive)

        get_logger().log_test_case_step("Verify the selected flow uses an installed tunnel with advancing kernel counters on both hosts")
        evidence = enforcement.verify_selected_flow(selected, client_connection, server_connection)
        get_logger().log_info(f"Selected {protocol.upper()} flow evidence: {evidence}")

        get_logger().log_test_case_step("Capture what the client emits and verify the selected flow leaves as ESP of the selected tunnel and never in clear")
        selected_wire = enforcement.capture_flow(request.addfinalizer, selected, evidence.get_spis(), client_connection)
        get_logger().log_info(f"Selected {protocol.upper()} flow wire evidence: {selected_wire}")
        validate_greater_than(selected_wire.get_selected_esp_count(), 0, f"ESP packets the client {client_node} sent on the selected tunnel on {selected_wire.get_interface()}")
        validate_equals(selected_wire.get_flow_packet_count(), 0, f"Cleartext packets the client {client_node} sent for the selected {protocol} port {selected_port} flow on {selected_wire.get_interface()}")

        get_logger().log_test_case_step("Verify each control flow works, is covered by no installed tunnel and leaves the selected counters unchanged")
        controls = (
            (f"{protocol} port {control_port} to the selected backend", selected, client_connection, server_connection, protocol, control_port),
            (f"{other_protocol} port {selected_port} to the selected backend", selected, client_connection, server_connection, other_protocol, selected_port),
            (f"{protocol} port {control_port} to another backend", other_port, client_connection, server_connection, None, None),
            (f"{other_protocol} port {selected_port} to another backend", other_protocol_scenario, client_connection, server_connection, None, None),
            (f"same-host {protocol} port {selected_port}", same_host, client_connection, client_connection, None, None),
        )
        for description, scenario, control_client, control_server, control_protocol, control_port_number in controls:
            observed = enforcement.observe_control_flow(scenario, evidence, control_client, control_server, control_protocol, control_port_number)
            get_logger().log_info(f"Control flow evidence for {description}: {observed}")
            validate_equals(observed.get_matching_tunnels(), [], f"No installed policy tunnel covers {description}")
            validate_equals(observed.get_client_after(), observed.get_client_before(), f"Selected tunnel counters on {client_node} unchanged by {description}")
            validate_equals(observed.get_server_after(), observed.get_server_before(), f"Selected tunnel counters on {server_node} unchanged by {description}")

        get_logger().log_test_case_step("Capture what the client emits for the non-selected port and verify it leaves in clear and not in the selected tunnel")
        control_wire = enforcement.capture_flow(request.addfinalizer, other_port, evidence.get_spis(), client_connection)
        get_logger().log_info(f"Non-selected {protocol.upper()} port wire evidence: {control_wire}")
        validate_greater_than(control_wire.get_flow_packet_count(), 0, f"Cleartext packets the client {client_node} sent for the non-selected {protocol} port {control_port} flow on {control_wire.get_interface()}, the positive control")
        validate_equals(control_wire.get_selected_esp_count(), 0, f"ESP packets of the selected tunnel while the client {client_node} sent the non-selected {protocol} port {control_port} flow")

        get_logger().log_test_case_step(f"Remove the {protocol.upper()} scenarios")
        for scenario in (same_host, other_protocol_scenario, other_port, selected):
            enforcement.restore_scenario(scenario)
