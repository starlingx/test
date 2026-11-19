from config.configuration_file_locations_manager import ConfigurationFileLocationsManager
from config.configuration_manager import ConfigurationManagerClass
from framework.resources.resource_finder import get_stx_resource_path


def test_default_app_config():
    """
    Tests that the default app configuration is as expected.

    """
    configuration_manager = ConfigurationManagerClass()
    config_file_locations = ConfigurationFileLocationsManager()
    configuration_manager.load_configs(config_file_locations)
    default_config = configuration_manager.get_app_config()
    assert default_config is not None, "Default app config wasn't loaded successfully"
    assert default_config.get_base_application_path() == "/usr/local/share/applications/helm/", "default base path was incorrect"
    assert default_config.get_istio_app_name() == "istio", "istio default app name was incorrect"
    assert default_config.get_metric_server_app_name() == "metrics-server", "metric server default name was incorrect"
    assert default_config.get_oidc_app_name() == "oidc-auth-apps", "oidc default app name was incorrect"
    assert default_config.get_power_metrics_app_name() == "power-metrics", "power metrics default app name was incorrect"
    assert default_config.get_power_manager_app_name() == "kubernetes-power-manager", "power manager default app name was incorrect"
    assert default_config.get_node_feature_discovery_app_name() == "node-feature-discovery", "node feature discovery default app name was incorrect"
    assert default_config.get_node_interface_metrics_exporter_app_name() == "node-interface-metrics-exporter", "node interface metrics exporter default app name was incorrect"
    assert default_config.get_platform_integ_apps_app_name() == "platform-integ-apps", "platform integ apps default app name was incorrect"
    assert default_config.get_platform_integ_app_tarball() == "fake_path", "platform integ app tarball default was incorrect"
    assert default_config.get_metrics_server_app_tarball() == "fake_path", "metrics server app tarball default was incorrect"
    assert default_config.get_rook_ceph_app_name() == "rook-ceph", "rook-ceph default app name was incorrect"
    assert default_config.get_rook_ceph_app_tarball() == "fake_path", "rook-ceph app tarball default was incorrect"
    assert default_config.get_cert_manager_name() == "cert-manager", "cert manager default app name was incorrect"
    assert default_config.get_nginx_ingress_controller_name() == "nginx-ingress-controller", "nginx ingress controller default app name was incorrect"
    assert default_config.get_machine_operator_namespace() == "machine-operator-system", "machine operator namespace default was incorrect"
    assert default_config.get_machine_operator_release_name() == "machine-operator", "machine operator release_name default was incorrect"
    assert default_config.get_machine_operator_chart_ref() == "", "machine operator chart_ref should have no default"
    assert default_config.get_machine_operator_chart_version() == "", "machine operator chart_version should have no default"
    assert default_config.get_machine_operator_image_registry() == "", "machine operator image_registry should have no default"
    assert default_config.get_machine_operator_image_tag() == "", "machine operator image_tag should have no default"
    assert default_config.get_kubevirt_image_server() == "", "kubevirt image server default should be blank"
    assert default_config.get_kubevirt_image_server_username() == "", "kubevirt image server username default should be blank"
    assert default_config.get_kubevirt_image_server_password() == "", "kubevirt image server password default should be blank"
    assert default_config.get_kubevirt_winserv_image_path() == "", "kubevirt winserv image path default should be blank"
    assert default_config.get_kubevirt_jammy_image_path() == "", "kubevirt jammy image path default should be blank"


def test_custom_app_config():
    """
    Tests that we can load a custom app configuration.
    """
    custom_file = get_stx_resource_path("unit_tests/config/app/custom_app_config.json5")
    configuration_manager = ConfigurationManagerClass()
    config_file_locations = ConfigurationFileLocationsManager()
    config_file_locations.set_app_config_file(custom_file)
    configuration_manager.load_configs(config_file_locations)

    custom_config = configuration_manager.get_app_config()
    assert custom_config is not None, "Default app config wasn't loaded successfully"
    assert custom_config.get_base_application_path() == "fake_path", "custom base path was incorrect"
    assert custom_config.get_istio_app_name() == "istio_custom", "istio custom app name was incorrect"
    assert custom_config.get_metric_server_app_name() == "metrics-server_custom", "metric server custom name was incorrect"
    assert custom_config.get_oidc_app_name() == "oidc-auth-apps_custom", "oidc custom app name was incorrect"
    assert custom_config.get_power_metrics_app_name() == "power-metrics_custom", "power metrics custom name was incorrect"
    assert custom_config.get_power_manager_app_name() == "kubernetes-power-manager_custom", "power manager custom name was incorrect"
    assert custom_config.get_node_feature_discovery_app_name() == "node-feature-discovery_custom", "node feature discovery custom name was incorrect"
    assert custom_config.get_node_interface_metrics_exporter_app_name() == "node-interface-metrics-exporter_custom", "node interface metrics exporter custom name was incorrect"
    assert custom_config.get_platform_integ_apps_app_name() == "platform-integ-apps_custom", "platform integ apps custom name was incorrect"
    assert custom_config.get_platform_integ_app_tarball() == "fake_path", "platform integ app tarball custom was incorrect"
    assert custom_config.get_metrics_server_app_tarball() == "fake_path", "metrics server app tarball custom was incorrect"
    assert custom_config.get_rook_ceph_app_name() == "rook-ceph_custom", "rook-ceph custom app name was incorrect"
    assert custom_config.get_rook_ceph_app_tarball() == "fake_rook_ceph_path", "rook-ceph app tarball custom was incorrect"
    assert custom_config.get_cert_manager_name() == "cert-manager_custom", "cert manager custom app name was incorrect"
    assert custom_config.get_nginx_ingress_controller_name() == "nginx-ingress-controller_custom", "nginx ingress controller custom app name was incorrect"
    assert custom_config.get_machine_operator_namespace() == "machine-operator-system_custom", "machine operator namespace custom was incorrect"
    assert custom_config.get_machine_operator_release_name() == "machine-operator_custom", "machine operator release_name custom was incorrect"
    assert custom_config.get_machine_operator_chart_ref() == "oci://registry.example.com/project/charts/machine-operator_custom", "machine operator chart_ref custom was incorrect"
    assert custom_config.get_machine_operator_chart_version() == "1.0.0_custom", "machine operator chart_version custom was incorrect"
    assert custom_config.get_machine_operator_image_registry() == "registry.example.com/project_custom", "machine operator image_registry custom was incorrect"
    assert custom_config.get_machine_operator_image_tag() == "tag_custom", "machine operator image_tag custom was incorrect"
    assert custom_config.get_kubevirt_image_server() == "image-server_custom", "kubevirt image server custom was incorrect"
    assert custom_config.get_kubevirt_image_server_username() == "kubevirt-user_custom", "kubevirt image server username custom was incorrect"
    assert custom_config.get_kubevirt_image_server_password() == "kubevirt-pass_custom", "kubevirt image server password custom was incorrect"
    assert custom_config.get_kubevirt_winserv_image_path() == "/custom/path/winserv.qcow2.tar.gz", "kubevirt winserv image path custom was incorrect"
    assert custom_config.get_kubevirt_jammy_image_path() == "/custom/path/jammy.img", "kubevirt jammy image path custom was incorrect"
