"""AWS refuses some characters in what security groups say about themselves, and "terraform validate" doesn't notice."""
import re
from pathlib import Path

MODULES = Path(__file__).parent.parent / "infra" / "terraform" / "modules"
BLOCK = re.compile(r'^resource "(aws_security_group|aws_vpc_security_group_\w+_rule)" "\w+" \{.*?^\}', re.M | re.S)


def test_aws_takes_the_descriptions():
    blocks = [block.group() for file in MODULES.glob("*/main.tf") for block in BLOCK.finditer(file.read_text())]
    texts = [text for block in blocks for text in re.findall(r'description\s*=\s*"(.*)"', block)]
    assert len(texts) >= 5
    for text in texts:
        assert re.fullmatch(r"[a-zA-Z0-9. _\-:/()#,@\[\]+=&;{}!$*]{1,255}", re.sub(r"\$\{[^}]*\}", "x", text)), text
