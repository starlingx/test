from typing import List, Optional


class SwManagerSwDeployStrategyObject:
    """
    This class represents a sw-manager sw-deploy-strategy as an object.
    """

    def __init__(self) -> None:
        """Initializes a SwmanagerFwUpdateStrategyObject with default values."""
        self.strategy_uuid: Optional[str] = None
        self.release_id: Optional[str] = None
        self.controller_apply_type: Optional[str] = None
        self.storage_apply_type: Optional[str] = None
        self.worker_apply_type: Optional[str] = None
        self.default_instance_action: Optional[str] = None
        self.alarm_restrictions: Optional[str] = None
        self.current_phase: Optional[str] = None
        self.current_stage: Optional[str] = None
        self.current_step: Optional[str] = None
        self.entity_names: List[str] = []
        self.current_phase_completion: Optional[str] = None
        self.state: Optional[str] = None
        self.inprogress: Optional[str] = None
        self.build_reason: Optional[str] = None
        self.apply_result: Optional[str] = None
        self.apply_reason: Optional[str] = None
        self.abort_result: Optional[str] = None
        self.abort_reason: Optional[str] = None

    def set_strategy_uuid(self, strategy_uuid: str) -> None:
        """Sets the strategy_uuid of the sw-deploy-strategy."""
        self.strategy_uuid = strategy_uuid

    def get_strategy_uuid(self) -> Optional[str]:
        """Gets the strategy_uuid of the sw-deploy-strategy."""
        return self.strategy_uuid

    def set_release_id(self, release_id: str) -> None:
        """Sets the release_id of the sw-deploy-strategy."""
        self.release_id = release_id

    def get_release_id(self) -> Optional[str]:
        """Gets the release_id of the sw-deploy-strategy."""
        return self.release_id

    def set_controller_apply_type(self, controller_apply_type: str) -> None:
        """Sets the controller_apply_type of the sw-deploy-strategy."""
        self.controller_apply_type = controller_apply_type

    def get_controller_apply_type(self) -> Optional[str]:
        """Gets the controller_apply_type of the sw-deploy-strategy."""
        return self.controller_apply_type

    def set_storage_apply_type(self, storage_apply_type: str) -> None:
        """Sets the storage_apply_type of the sw-deploy-strategy."""
        self.storage_apply_type = storage_apply_type

    def get_storage_apply_type(self) -> Optional[str]:
        """Gets the storage_apply_type of the sw-deploy-strategy."""
        return self.storage_apply_type

    def set_worker_apply_type(self, worker_apply_type: str) -> None:
        """Sets the worker_apply_type of the sw-deploy-strategy."""
        self.worker_apply_type = worker_apply_type

    def get_worker_apply_type(self) -> Optional[str]:
        """Gets the worker_apply_type of the sw-deploy-strategy."""
        return self.worker_apply_type

    def set_default_instance_action(self, default_instance_action: str) -> None:
        """Sets the default_instance_action of the sw-deploy-strategy."""
        self.default_instance_action = default_instance_action

    def get_default_instance_action(self) -> Optional[str]:
        """Gets the default_instance_action of the sw-deploy-strategy."""
        return self.default_instance_action

    def set_alarm_restrictions(self, alarm_restrictions: str) -> None:
        """Sets the alarm_restrictions of the sw-deploy-strategy."""
        self.alarm_restrictions = alarm_restrictions

    def get_alarm_restrictions(self) -> Optional[str]:
        """Gets the alarm_restrictions of the sw-deploy-strategy."""
        return self.alarm_restrictions

    def set_current_phase(self, current_phase: str) -> None:
        """Sets the current_phase of the sw-deploy-strategy."""
        self.current_phase = current_phase

    def get_current_phase(self) -> Optional[str]:
        """Gets the current_phase of the sw-deploy-strategy."""
        return self.current_phase

    def set_current_stage(self, current_stage: str) -> None:
        """Sets the current_stage of the sw-deploy-strategy."""
        self.current_stage = current_stage

    def get_current_stage(self) -> Optional[str]:
        """Gets the current_stage of the sw-deploy-strategy."""
        return self.current_stage

    def set_current_step(self, current_step: str) -> None:
        """Sets the current_step of the sw-deploy-strategy."""
        self.current_step = current_step

    def get_current_step(self) -> Optional[str]:
        """Gets the current_step of the sw-deploy-strategy."""
        return self.current_step

    def set_entity_names(self, entity_names: Optional[List[str]]) -> None:
        """Sets the entity_names (hosts) the current step is acting on.

        Args:
            entity_names (Optional[List[str]]): The entity names, e.g. ['compute-0']. None is stored as an empty list.
        """
        self.entity_names = entity_names or []

    def get_entity_names(self) -> List[str]:
        """Gets the entity_names (hosts) the current step is acting on.

        Returns:
            List[str]: The entity names, e.g. ['compute-0']. Empty list when the step targets no specific host.
        """
        return self.entity_names

    def set_current_phase_completion(self, current_phase_completion: str) -> None:
        """Sets the current_phase_completion of the sw-deploy-strategy."""
        self.current_phase_completion = current_phase_completion

    def get_current_phase_completion(self) -> Optional[str]:
        """Gets the current_phase_completion of the sw-deploy-strategy."""
        return self.current_phase_completion

    def set_state(self, state: str) -> None:
        """Sets the state of the sw-deploy-strategy."""
        self.state = state

    def get_state(self) -> Optional[str]:
        """Gets the state of the sw-deploy-strategy."""
        return self.state

    def set_inprogress(self, inprogress: str) -> None:
        """Sets the inprogress of the sw-deploy-strategy."""
        self.inprogress = inprogress

    def get_inprogress(self) -> Optional[str]:
        """Gets the inprogress of the sw-deploy-strategy."""
        return self.inprogress

    def set_build_reason(self, build_reason: str) -> None:
        """Sets the build_reason of the sw-deploy-strategy."""
        self.build_reason = build_reason

    def get_build_reason(self) -> Optional[str]:
        """Gets the build_reason of the sw-deploy-strategy."""
        return self.build_reason

    def is_at_step(self, step_name: str) -> bool:
        """Checks whether the current-step contains step_name (substring match).

        A substring match tolerates trailing detail such as the Kubernetes version
        appended to ``kube-host-upgrade-control-plane <version>``.

        Args:
            step_name (str): The current-step value to match.

        Returns:
            bool: True if current-step contains step_name, False otherwise.
        """
        return self.current_step is not None and step_name in self.current_step

    def is_at_stage(self, stage_name: str) -> bool:
        """Checks whether the current-stage contains stage_name (substring match).

        Stage-level targets such as ``sw-upgrade-complete`` are reported as the
        ``current-stage`` while the ``current-step`` cycles through step names.

        Args:
            stage_name (str): The current-stage value to match.

        Returns:
            bool: True if current-stage contains stage_name, False otherwise.
        """
        return self.current_stage is not None and stage_name in self.current_stage

    def set_apply_result(self, apply_result: str) -> None:
        """Sets the apply_result of the sw-deploy-strategy."""
        self.apply_result = apply_result

    def get_apply_result(self) -> Optional[str]:
        """Gets the apply_result of the sw-deploy-strategy."""
        return self.apply_result

    def set_apply_reason(self, apply_reason: str) -> None:
        """Sets the apply_reason of the sw-deploy-strategy."""
        self.apply_reason = apply_reason

    def get_apply_reason(self) -> Optional[str]:
        """Gets the apply_reason of the sw-deploy-strategy."""
        return self.apply_reason

    def set_abort_result(self, abort_result: str) -> None:
        """Sets the abort_result of the sw-deploy-strategy."""
        self.abort_result = abort_result

    def get_abort_result(self) -> Optional[str]:
        """Gets the abort_result of the sw-deploy-strategy."""
        return self.abort_result

    def set_abort_reason(self, abort_reason: str) -> None:
        """Sets the abort_reason of the sw-deploy-strategy."""
        self.abort_reason = abort_reason

    def get_abort_reason(self) -> Optional[str]:
        """Gets the abort_reason of the sw-deploy-strategy."""
        return self.abort_reason

    def __str__(self) -> str:
        """Returns a human-readable representation of the sw-deploy-strategy.

        Returns:
            str: A concise summary of the strategy's identity, position, and result.
        """
        return f"SwManagerSwDeployStrategyObject(strategy-uuid={self.strategy_uuid}, state={self.state}, current-stage={self.current_stage}, current-step={self.current_step}, entity-names={self.entity_names}, apply-result={self.apply_result}, apply-reason={self.apply_reason}, abort-result={self.abort_result}, abort-reason={self.abort_reason}, build-reason={self.build_reason})"
