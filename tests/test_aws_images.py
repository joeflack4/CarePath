"""The images from other people that run on AWS, and beside Temporal on one machine, are pinned by digest."""
import re
from pathlib import Path

ROOT = Path(__file__).parent.parent
FILES = [ROOT / "infra/terraform/modules/app/main.tf", ROOT / "infra/terraform/modules/agents/main.tf",
         ROOT / "infra/terraform/modules/workloads/variables.tf", ROOT / "docker-compose.temporal.yml",
         ROOT / "infra/terraform/modules/ingestion/main.tf", ROOT / "deploy/hub-service.jq"]


def test_every_image_of_other_people_is_pinned():
    found = [image for file in FILES for image in re.findall(r'"?((?:mongo|apache/kafka|postgres|temporalio/[\w-]+|public\.ecr\.aws/[\w./-]+):[\w.-]+(?:@sha256:\w+)?)',
                                                          file.read_text())
             # The Postgres beside Temporal on one machine is for that machine only
             if not (file.name == "docker-compose.temporal.yml" and image.startswith("postgres:"))]
    assert len(found) >= 12
    assert not [image for image in found if not re.search(r"@sha256:[0-9a-f]{64}$", image)]
    # One digest for each image, wherever it's named
    assert len({image.split("@")[0] for image in found}) == len(set(found))
