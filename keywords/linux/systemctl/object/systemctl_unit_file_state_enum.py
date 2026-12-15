from enum import Enum


class SystemCTLUnitFileState(Enum):
    """Unit file states printed by 'systemctl is-enabled' and listed by 'systemctl list-unit-files'.

    NOT_FOUND is printed by 'systemctl is-enabled' for a unit that does not exist.
    """

    ENABLED = "enabled"
    ENABLED_RUNTIME = "enabled-runtime"
    LINKED = "linked"
    LINKED_RUNTIME = "linked-runtime"
    MASKED = "masked"
    MASKED_RUNTIME = "masked-runtime"
    STATIC = "static"
    INDIRECT = "indirect"
    DISABLED = "disabled"
    GENERATED = "generated"
    TRANSIENT = "transient"
    ALIAS = "alias"
    BAD = "bad"
    NOT_FOUND = "not-found"
