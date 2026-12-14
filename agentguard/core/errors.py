class GuardError(ValueError):
    """A malformed request (HTTP 400). Not a policy decision."""


class ConfigError(ValueError):
    """A project, ontology or tool catalog that cannot be used as given."""
