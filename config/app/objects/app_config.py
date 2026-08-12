import json5


class AppConfig:
    """
    Class to hold App config.
    """

    def __init__(self, config: str):
        try:
            json_data = open(config)
        except FileNotFoundError:
            print(f"Could not find the app config file: {config}")
            raise

        app_dict = json5.load(json_data)
        self.auditd_test_options = app_dict.get("auditd_test_options", {})
        if not isinstance(self.auditd_test_options, dict):
            raise ValueError("auditd_test_options must be an object")
        self.base_application_path = app_dict["base_application_path"]
        self.platform_integ_app_tarball = app_dict["platform_integ_app_tarball"]
        self.metrics_server_app_tarball = app_dict["metrics_server_app_tarball"]
        self.metrics_server_app_tarball_n2 = "fake_path"

        self.dell_storage_app_tarball = "fake_path"
        if "dell_storage_app_tarball" in app_dict:
            self.dell_storage_app_tarball = app_dict["dell_storage_app_tarball"]

        self.dell_storage_app_tarball_rollback = "fake_path"
        if "dell_storage_app_tarball_rollback" in app_dict:
            self.dell_storage_app_tarball_rollback = app_dict["dell_storage_app_tarball_rollback"]

        if "metrics_server_app_tarball_n2" in app_dict:
            self.metrics_server_app_tarball_n2 = app_dict["metrics_server_app_tarball_n2"]

        self.istio_app_name = "istio"
        if "istio_app_name" in app_dict:
            self.istio_app_name = app_dict["istio_app_name"]

        self.metric_server_app_name = "metrics-server"
        if "metric_server_app_name" in app_dict:
            self.metric_server_app_name = app_dict["metric_server_app_name"]

        self.oidc_app_name = "oidc-auth-apps"
        if "oidc_app_name" in app_dict:
            self.oidc_app_name = app_dict["oidc_app_name"]

        self.power_metrics_app_name = "power-metrics"
        if "power_metrics_app_name" in app_dict:
            self.power_metrics_app_name = app_dict["power_metrics_app_name"]

        self.power_manager_app_name = "kubernetes-power-manager"
        if "power_manager_app_name" in app_dict:
            self.power_manager_app_name = app_dict["power_manager_app_name"]

        self.intel_device_plugins_app_name = "intel-device-plugins-operator"
        if "intel_device_plugins_app_name" in app_dict:
            self.intel_device_plugins_app_name = app_dict["intel_device_plugins_app_name"]

        self.node_feature_discovery_app_name = "node-feature-discovery"
        if "node_feature_discovery_app_name" in app_dict:
            self.node_feature_discovery_app_name = app_dict["node_feature_discovery_app_name"]

        self.node_interface_metrics_exporter_app_name = "node-interface-metrics-exporter"
        if "node_interface_metrics_exporter_app_name" in app_dict:
            self.node_interface_metrics_exporter_app_name = app_dict["node_interface_metrics_exporter_app_name"]

        self.platform_integ_apps_app_name = "platform-integ-apps"
        if "platform_integ_apps_app_name" in app_dict:
            self.platform_integ_apps_app_name = app_dict["platform_integ_apps_app_name"]

        self.dell_storage_app_name = "dell-storage"
        if "dell_storage_app_name" in app_dict:
            self.dell_storage_app_name = app_dict["dell_storage_app_name"]

        self.netapp_storage_app_name = "netapp-storage"
        if "netapp_storage_app_name" in app_dict:
            self.netapp_storage_app_name = app_dict["netapp_storage_app_name"]

        self.sriov_fec_operator_app_name = "sriov-fec-operator"
        if "sriov_fec_operator_app_name" in app_dict:
            self.sriov_fec_operator_app_name = app_dict["sriov_fec_operator_app_name"]

        self.deployment_manager_app_name = "deployment-manager"
        if "deployment_manager_app_name" in app_dict:
            self.deployment_manager_app_name = app_dict["deployment_manager_app_name"]

        self.rook_ceph_app_name = "rook-ceph"
        if "rook_ceph_app_name" in app_dict:
            self.rook_ceph_app_name = app_dict["rook_ceph_app_name"]

        self.rook_ceph_app_tarball = "fake_path"
        if "rook_ceph_app_tarball" in app_dict:
            self.rook_ceph_app_tarball = app_dict["rook_ceph_app_tarball"]

        self.openbao_app_tarball_n1 = "fake_path"
        if "openbao_app_tarball_n1" in app_dict:
            self.openbao_app_tarball_n1 = app_dict["openbao_app_tarball_n1"]

        self.oidc_test_app_tarball = "auditd"
        if "oidc_test_app_tarball" in app_dict:
            self.oidc_test_app_tarball = app_dict["oidc_test_app_tarball"]

        self.ptp_notification_app_name = "ptp-notification"
        if "ptp_notification_app_name" in app_dict:
            self.ptp_notification_app_name = app_dict["ptp_notification_app_name"]

        self.ptp_metrics_exporter_app_name = "ptp-metrics-exporter"
        if "ptp_metrics_exporter_app_name" in app_dict:
            self.ptp_metrics_exporter_app_name = app_dict["ptp_metrics_exporter_app_name"]

        self.cert_manager_name = "cert-manager"
        if "cert_manager_name" in app_dict:
            self.cert_manager_name = app_dict["cert_manager_name"]

        self.nginx_ingress_controller_name = "nginx-ingress-controller"
        if "nginx_ingress_controller_name" in app_dict:
            self.nginx_ingress_controller_name = app_dict["nginx_ingress_controller_name"]
        self.machine_operator_namespace = "machine-operator-system"
        if "machine_operator_namespace" in app_dict:
            self.machine_operator_namespace = app_dict["machine_operator_namespace"]
        self.machine_operator_release_name = "machine-operator"
        if "machine_operator_release_name" in app_dict:
            self.machine_operator_release_name = app_dict["machine_operator_release_name"]
        self.machine_operator_chart_ref = ""
        if "machine_operator_chart_ref" in app_dict:
            self.machine_operator_chart_ref = app_dict["machine_operator_chart_ref"]
        self.machine_operator_chart_version = ""
        if "machine_operator_chart_version" in app_dict:
            self.machine_operator_chart_version = app_dict["machine_operator_chart_version"]
        self.machine_operator_image_registry = ""
        if "machine_operator_image_registry" in app_dict:
            self.machine_operator_image_registry = app_dict["machine_operator_image_registry"]
        self.machine_operator_image_tag = ""
        if "machine_operator_image_tag" in app_dict:
            self.machine_operator_image_tag = app_dict["machine_operator_image_tag"]

        # KubeVirt VM image source: the file server the VM images are copied from. These are
        # environment-specific and MUST NOT be hardcoded in test code; they default to empty and are
        # provided via the local app config (same pattern as the other server credentials in this framework).
        self.kubevirt_image_server = app_dict.get("kubevirt_image_server", "")
        self.kubevirt_image_server_username = app_dict.get("kubevirt_image_server_username", "")
        self.kubevirt_image_server_password = app_dict.get("kubevirt_image_server_password", "")
        self.kubevirt_winserv_image_path = app_dict.get("kubevirt_winserv_image_path", "")
        self.kubevirt_jammy_image_path = app_dict.get("kubevirt_jammy_image_path", "")

    def get_base_application_path(self) -> str:
        """
        Getter for base application path

        Returns:
            str: the base application path

        """
        return self.base_application_path

    def get_istio_app_name(self) -> str:
        """
        Getter for istio app name

        Returns:
            str: the istio app name path

        """
        return self.istio_app_name

    def get_metric_server_app_name(self) -> str:
        """
        Getter for metric server app name

        Returns:
            str: the metric server app name

        """
        return self.metric_server_app_name

    def get_oidc_app_name(self) -> str:
        """
        Getter for oidc app name

        Returns:
            str: the oidc app name

        """
        return self.oidc_app_name

    def get_power_metrics_app_name(self) -> str:
        """
        Getter for power metrics app name

        Returns:
            str: the power metrics app name path

        """
        return self.power_metrics_app_name

    def get_power_manager_app_name(self) -> str:
        """
        Getter for power manager app name

        Returns:
            str: the power manager app name

        """
        return self.power_manager_app_name

    def get_intel_device_plugins_app_name(self) -> str:
        """
        Getter for Intel Device Plugin app name

        Returns:
            str: the intel device plugin app name

        """
        return self.intel_device_plugins_app_name

    def get_node_feature_discovery_app_name(self) -> str:
        """
        Getter for node feature discovery app name

        Returns:
            str: the node feature discovery app name

        """
        return self.node_feature_discovery_app_name

    def get_node_interface_metrics_exporter_app_name(self) -> str:
        """
        Getter for node interface metrics exporter app name

        Returns:
            str: the node interface metrics exporter app name

        """
        return self.node_interface_metrics_exporter_app_name

    def get_platform_integ_apps_app_name(self) -> str:
        """
        Getter for platform integ apps app name

        Returns:
            str: the platform integ apps app name path

        """
        return self.platform_integ_apps_app_name

    def get_platform_integ_app_tarball(self) -> str:
        """
        Getter for platform integ app tarball

        Returns:
            str: the platform integ app tarball

        """
        return self.platform_integ_app_tarball

    def get_netapp_storage_app_name(self) -> str:
        """
        Getter for netapp-storage app name

        Returns:
            str: the netapp-storage app name

        """
        return self.netapp_storage_app_name

    def get_dell_storage_app_name(self) -> str:
        """
        Getter for get_dell_storage_app_name

        Returns:
            str: the get_dell_storage_app_name

        """
        return self.dell_storage_app_name

    def get_dell_storage_app_tarball(self) -> str:
        """
        Getter for dell-storage app tarball

        Returns:
            str: the dell-storage app tarball

        """
        return self.dell_storage_app_tarball

    def get_dell_storage_app_tarball_rollback(self) -> str:
        """
        Getter for dell-storage app rollback tarball

        Returns:
            str: the dell-storage app rollback tarball

        """
        return self.dell_storage_app_tarball_rollback

    def get_metrics_server_app_tarball(self) -> str:
        """
        Getter for metrics server app tarball

        Returns:
            str: the metrics server app tarball

        """
        return self.metrics_server_app_tarball

    def get_metrics_server_app_tarball_n2(self) -> str:
        """
        Getter for metrics server N-2 app tarball

        Returns:
            str: the metrics server N-2 app tarball path

        """
        return self.metrics_server_app_tarball_n2

    def get_sriov_fec_operator_app_name(self) -> str:
        """
        Getter for SRIOV FEC operator name

        Returns:
            str: the sriov fec operator app name

        """
        return self.sriov_fec_operator_app_name

    def get_deployment_manager_app_name(self) -> str:
        """
        Getter for deployment manager app name

        Returns:
            str: the deployment manager app name

        """
        return self.deployment_manager_app_name

    def get_rook_ceph_app_name(self) -> str:
        """
        Getter for rook-ceph app name.

        Returns:
            str: the rook-ceph app name

        """
        return self.rook_ceph_app_name

    def get_rook_ceph_app_tarball(self) -> str:
        """
        Getter for rook-ceph app tarball.

        Returns:
            str: the rook-ceph app tarball path

        """
        return self.rook_ceph_app_tarball

    def get_openbao_app_tarball_n1(self) -> str:
        """
        Getter for the previous-version OpenBao app tarball used to exercise application-update.

        Returns:
            str: the OpenBao N-1 app tarball path, or "fake_path" when not configured

        """
        return self.openbao_app_tarball_n1

    def get_ptp_notification_app_name(self) -> str:
        """
        Getter for ptp notification app name

        Returns:
            str: the ptp notification app name

        """
        return self.ptp_notification_app_name

    def get_ptp_metrics_exporter_app_name(self) -> str:
        """
        Getter for ptp metrics exporter app name

        Returns:
            str: the ptp metrics exporter app name

        """
        return self.ptp_metrics_exporter_app_name

    def get_cert_manager_name(self) -> str:
        """
        Getter for cert manager app name

        Returns:
            str: the cert manager app name path

        """
        return self.cert_manager_name

    def get_nginx_ingress_controller_name(self) -> str:
        """
        Getter for nginx ingress controller app name

        Returns:
            str: the nginx ingress controller app name path

        """
        return self.nginx_ingress_controller_name

    def get_oidc_test_app_tarball(self) -> str:
        """Getter for OIDC test application tarball name.

        Returns the app name used for application-upload OIDC tests.
        The full path is constructed using base_application_path.

        Returns:
            str: the oidc test app tarball name (e.g. 'auditd')

        """
        return self.oidc_test_app_tarball

    def get_auditd_test_options(self) -> dict:
        """Get optional audit artifact paths and expected version for this lab.

        Returns:
            dict: Copy of the audit test options; empty for existing configurations.
        """
        return self.auditd_test_options.copy()

    def get_machine_operator_namespace(self) -> str:
        """
        Getter for the Machine Operator namespace

        Returns:
            str: the Machine Operator namespace
        """
        return self.machine_operator_namespace

    def get_machine_operator_release_name(self) -> str:
        """
        Getter for the Machine Operator Helm release name

        Returns:
            str: the Machine Operator Helm release name
        """
        return self.machine_operator_release_name

    def get_machine_operator_chart_ref(self) -> str:
        """
        Getter for the Machine Operator OCI chart reference (no default, set it in the lab's app config)

        Returns:
            str: the Machine Operator OCI chart reference, or "" if not set
        """
        return self.machine_operator_chart_ref

    def get_machine_operator_chart_version(self) -> str:
        """
        Getter for the Machine Operator chart version (no default, set it in the lab's app config)

        Returns:
            str: the Machine Operator chart version, or "" if not set
        """
        return self.machine_operator_chart_version

    def get_machine_operator_image_registry(self) -> str:
        """
        Getter for the registry path holding the Machine Operator images (no default, set it in the lab's app config)

        Returns:
            str: the registry path holding the Machine Operator images, or "" if not set
        """
        return self.machine_operator_image_registry

    def get_machine_operator_image_tag(self) -> str:
        """
        Getter for the Machine Operator image tag (no default, set it in the lab's app config)

        Returns:
            str: the Machine Operator image tag, or "" if not set
        """
        return self.machine_operator_image_tag

    def get_kubevirt_image_server(self) -> str:
        """Getter for the KubeVirt image file server hostname.

        Returns:
            str: the image server hostname (empty if not configured).
        """
        return self.kubevirt_image_server

    def get_kubevirt_image_server_username(self) -> str:
        """Getter for the KubeVirt image file server username.

        Returns:
            str: the image server username (empty if not configured).
        """
        return self.kubevirt_image_server_username

    def get_kubevirt_image_server_password(self) -> str:
        """Getter for the KubeVirt image file server password.

        Warning:
            Returns the password in plaintext. Treat the result as sensitive:
            never log it, echo it to the console, or include it in error
            messages. Pass it directly to the consumer (e.g. the rsync
            keyword's remote_password argument) and do not store copies.

        Returns:
            str: the image server password (empty if not configured).
        """
        return self.kubevirt_image_server_password

    def get_kubevirt_winserv_image_path(self) -> str:
        """Getter for the Windows VM image path on the file server.

        Returns:
            str: the Windows image path (empty if not configured).
        """
        return self.kubevirt_winserv_image_path

    def get_kubevirt_jammy_image_path(self) -> str:
        """Getter for the Ubuntu jammy VM image path on the file server.

        Returns:
            str: the jammy image path (empty if not configured).
        """
        return self.kubevirt_jammy_image_path
