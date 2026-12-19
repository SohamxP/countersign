from pydantic.json_schema import models_json_schema

from app.schemas.contracts import (
    EmailAnalysis,
    IncomingEmail,
    IngestAccepted,
    Interpretation,
    JobStatus,
    NegotiationContext,
    Proposal,
)


def shared_components():
    models = (
        IncomingEmail,
        IngestAccepted,
        JobStatus,
        EmailAnalysis,
        Interpretation,
        NegotiationContext,
        Proposal,
    )
    _, schema = models_json_schema(
        [(model, "validation") for model in models],
        ref_template="#/components/schemas/{model}",
    )
    return schema["$defs"]
