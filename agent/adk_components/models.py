"""The model every component uses unless it is given another one."""

from google.adk.models import Gemini

DEFAULT_MODEL = "gemini-3.5-flash-lite"


def gemini(model: str = DEFAULT_MODEL, location: str = "global") -> Gemini:
    """A Gemini model served by Gemini Enterprise Agent Platform (not by an API key).

    The project comes from GOOGLE_CLOUD_PROJECT, the credentials from ADC. The default
    model is only served from the `global` endpoint (see docs/FINDINGS.md).
    """
    return Gemini(model=model, client_kwargs={"enterprise": True, "location": location})


# The default model as an object, for agents defined in YAML (Agent Config), where a
# plain `model: gemini-...` line would use GOOGLE_CLOUD_LOCATION, the agent's region:
#   model_code:
#     name: adk_components.models.default_model
default_model = gemini()
