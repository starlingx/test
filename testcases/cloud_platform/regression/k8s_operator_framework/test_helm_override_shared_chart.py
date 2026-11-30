from pytest import FixtureRequest, mark

from framework.logging.automation_logger import get_logger
from framework.ssh.ssh_connection import SSHConnection
from framework.validation.validation import validate_equals
from keywords.cloud_platform.ssh.lab_connection_keywords import LabConnectionKeywords
from keywords.cloud_platform.system.application.system_application_apply_keywords import SystemApplicationApplyKeywords
from keywords.cloud_platform.system.helm.system_helm_override_keywords import SystemHelmOverrideKeywords
from testcases.cloud_platform.regression.k8s_operator_framework.helper_k8s_operator_framework import (
    cleanup_app,
    download_docker_images_to_local_registry,
    refresh_ostree_and_sysinv,
    setup_input_object_and_upload,
    transfer_app_file_to_active_controller,
)

RESOURCE_SUBDIR = "shared_helm_chart"


def validate_listed_namespaces(ssh_connection: SSHConnection, app_name: str, chart_name: str, expected_namespace: str, stage: str) -> None:
    """Validate that 'system helm-override-list' lists a chart of an app with only the expected namespace.

    Args:
        ssh_connection (SSHConnection): ssh connection to the active controller.
        app_name (str): Application name.
        chart_name (str): Chart name to look for in the list.
        expected_namespace (str): The only namespace expected for the chart.
        stage (str): Description of the moment of the check, used in the validation message.
    """
    charts = SystemHelmOverrideKeywords(ssh_connection).get_system_helm_override_list(app_name).get_charts()

    listed_namespaces = []
    for chart in charts:
        if chart.get_name() == chart_name:
            listed_namespaces = chart.get_namespaces()

    validate_equals(listed_namespaces, [expected_namespace], f"helm-override-list of {app_name} for chart {chart_name} {stage}")


@mark.p3
def test_helm_override_list_shared_chart(request: FixtureRequest):
    """Test that helm-override-list keeps each app's namespace when two apps share a chart name.

    Two apps ship plugins that register the same chart name ("adminer"), one for the
    namespace "shared-chart" and the other for "shared-chart-2". After both apps are applied,
    the first app used to be listed with an empty namespace list.

    Setup:
        - Download the docker image required by the apps
        - Copy both apps to the active controller
        - Upload both apps

    Test Steps:
        - Validate helm-override-list of each app after upload
        - Apply both apps
        - Validate helm-override-list of each app after apply, each one with only its own namespace

    Teardown:
        - Remove and delete both apps

    Args:
        request (FixtureRequest): pytest fixture for managing test setup and teardown.
    """
    chart_name = "adminer"

    app_1_name = "shared-chart-app"
    app_1_version = "1.0-1"
    app_1_namespace = "shared-chart"

    app_2_name = "shared-chart-app-2"
    app_2_version = "1.0-2"
    app_2_namespace = "shared-chart-2"

    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()

    get_logger().log_setup_step("Download the docker image required by the apps")
    download_docker_images_to_local_registry(request, ssh_connection, namespaces=[app_1_namespace, app_2_namespace])

    def remove_apps():
        get_logger().log_teardown_step("Remove and delete both apps")
        cleanup_app(app_1_name, ssh_connection)
        cleanup_app(app_2_name, ssh_connection)
        refresh_ostree_and_sysinv(ssh_connection)

    request.addfinalizer(remove_apps)

    get_logger().log_setup_step("Copy both apps to active controller")
    transfer_app_file_to_active_controller(app_1_name, app_1_version, ssh_connection, resource_subdir=RESOURCE_SUBDIR)
    transfer_app_file_to_active_controller(app_2_name, app_2_version, ssh_connection, resource_subdir=RESOURCE_SUBDIR)
    refresh_ostree_and_sysinv(ssh_connection)

    get_logger().log_setup_step("Upload both apps")
    setup_input_object_and_upload(app_1_name, app_1_version, ssh_connection)
    setup_input_object_and_upload(app_2_name, app_2_version, ssh_connection)

    get_logger().log_test_case_step("Validate helm-override-list of each app after upload")
    validate_listed_namespaces(ssh_connection, app_1_name, chart_name, app_1_namespace, "after upload")
    validate_listed_namespaces(ssh_connection, app_2_name, chart_name, app_2_namespace, "after upload")

    get_logger().log_test_case_step("Apply both apps")
    SystemApplicationApplyKeywords(ssh_connection).system_application_apply(app_1_name)
    SystemApplicationApplyKeywords(ssh_connection).system_application_apply(app_2_name)

    get_logger().log_test_case_step("Validate helm-override-list of each app after apply")
    validate_listed_namespaces(ssh_connection, app_1_name, chart_name, app_1_namespace, "after apply")
    validate_listed_namespaces(ssh_connection, app_2_name, chart_name, app_2_namespace, "after apply")


@mark.p3
def test_helm_override_update_show_delete_shared_chart(request: FixtureRequest):
    """Test that helm-override update, show and delete act on the right app when two apps share a chart name.

    Each app gets its own user override for the shared chart. The test checks that an update
    of one app is not visible in the other app, and that deleting the override of one app
    leaves the other app's override untouched.

    Setup:
        - Download the docker image required by the apps
        - Copy both apps to the active controller
        - Upload both apps
        - Apply both apps

    Test Steps:
        - Validate helm-override-list of each app after apply
        - Update the helm override of each app
        - Validate that each app shows only its own user override
        - Delete the helm override of the first app
        - Validate that the first app has no user override and the second app keeps its own
        - Validate helm-override-list of each app after delete

    Teardown:
        - Remove and delete both apps

    Args:
        request (FixtureRequest): pytest fixture for managing test setup and teardown.
    """
    chart_name = "adminer"

    app_1_name = "shared-chart-app"
    app_1_version = "1.0-1"
    app_1_namespace = "shared-chart"
    app_1_override = "app1_marker=one"
    app_1_override_values = {"app1_marker": "one"}

    app_2_name = "shared-chart-app-2"
    app_2_version = "1.0-2"
    app_2_namespace = "shared-chart-2"
    app_2_override = "app2_marker=two"
    app_2_override_values = {"app2_marker": "two"}

    ssh_connection = LabConnectionKeywords().get_active_controller_ssh()
    helm_override_keywords = SystemHelmOverrideKeywords(ssh_connection)

    get_logger().log_setup_step("Download the docker image required by the apps")
    download_docker_images_to_local_registry(request, ssh_connection, namespaces=[app_1_namespace, app_2_namespace])

    def remove_apps():
        get_logger().log_teardown_step("Remove and delete both apps")
        cleanup_app(app_1_name, ssh_connection)
        cleanup_app(app_2_name, ssh_connection)
        refresh_ostree_and_sysinv(ssh_connection)

    request.addfinalizer(remove_apps)

    get_logger().log_setup_step("Copy both apps to active controller")
    transfer_app_file_to_active_controller(app_1_name, app_1_version, ssh_connection, resource_subdir=RESOURCE_SUBDIR)
    transfer_app_file_to_active_controller(app_2_name, app_2_version, ssh_connection, resource_subdir=RESOURCE_SUBDIR)
    refresh_ostree_and_sysinv(ssh_connection)

    get_logger().log_setup_step("Upload both apps")
    setup_input_object_and_upload(app_1_name, app_1_version, ssh_connection)
    setup_input_object_and_upload(app_2_name, app_2_version, ssh_connection)

    get_logger().log_setup_step("Apply both apps")
    SystemApplicationApplyKeywords(ssh_connection).system_application_apply(app_1_name)
    SystemApplicationApplyKeywords(ssh_connection).system_application_apply(app_2_name)

    get_logger().log_test_case_step("Validate helm-override-list of each app after apply")
    validate_listed_namespaces(ssh_connection, app_1_name, chart_name, app_1_namespace, "after apply")
    validate_listed_namespaces(ssh_connection, app_2_name, chart_name, app_2_namespace, "after apply")

    get_logger().log_test_case_step("Update the helm override of each app")
    helm_override_keywords.update_helm_override_via_set(app_1_override, app_1_name, chart_name, app_1_namespace, reuse_values=True)
    helm_override_keywords.update_helm_override_via_set(app_2_override, app_2_name, chart_name, app_2_namespace, reuse_values=True)

    get_logger().log_test_case_step("Validate that each app shows only its own user override")
    app_1_overrides = helm_override_keywords.get_user_override_values(app_1_name, chart_name, app_1_namespace)
    app_2_overrides = helm_override_keywords.get_user_override_values(app_2_name, chart_name, app_2_namespace)
    validate_equals(app_1_overrides, app_1_override_values, f"User overrides of {app_1_name}")
    validate_equals(app_2_overrides, app_2_override_values, f"User overrides of {app_2_name}")

    get_logger().log_test_case_step("Delete the helm override of the first app")
    helm_override_keywords.delete_system_helm_override(app_1_name, chart_name, app_1_namespace)

    get_logger().log_test_case_step("Validate that the first app has no user override and the second app keeps its own")
    app_1_overrides = helm_override_keywords.get_user_override_values(app_1_name, chart_name, app_1_namespace)
    app_2_overrides = helm_override_keywords.get_user_override_values(app_2_name, chart_name, app_2_namespace)
    validate_equals(app_1_overrides, {}, f"User overrides of {app_1_name} after delete")
    validate_equals(app_2_overrides, app_2_override_values, f"User overrides of {app_2_name} after deleting the override of {app_1_name}")

    get_logger().log_test_case_step("Validate helm-override-list of each app after delete")
    validate_listed_namespaces(ssh_connection, app_1_name, chart_name, app_1_namespace, "after delete")
    validate_listed_namespaces(ssh_connection, app_2_name, chart_name, app_2_namespace, "after delete")
