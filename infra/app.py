import os
from pathlib import Path

import aws_cdk as cdk

from yaquedo_stack import YaQuedoStack

app = cdk.App()
YaQuedoStack(
    app, "YaQuedo",
    codigo=str(Path(__file__).resolve().parent.parent / "build" / "lambda"),
    env=cdk.Environment(
        account=os.environ.get("CDK_DEFAULT_ACCOUNT"),
        region=os.environ.get("CDK_DEFAULT_REGION", "mx-central-1"),
    ),
)
app.synth()
