import hashlib
import shutil
from pathlib import Path


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def install(target=None):
    target = Path(target) if target else Path.home() / ".trae-cn" / "skills"
    installed = []
    for source in sorted(Path("writing_agent/skills").glob("*/SKILL.md")):
        destination = target / source.parent.name / "SKILL.md"
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)
        assert digest(source) == digest(destination)
        installed.append(str(destination))
    return installed


if __name__ == "__main__":
    print("\n".join(install()))
