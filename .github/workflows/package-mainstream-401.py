"""Archive the exact Windows or Linux application and helper from the native test job."""
import hashlib
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def main():
    target, app_path, helper_path, output_path = sys.argv[1:]
    app, tested_helper, output = (Path(item).resolve() for item in (app_path, helper_path, output_path))
    pack = runpy.run_path("checks/gateway-quickstart/package.py")
    revision = pack["clean_source_revision"]()
    windows = target.startswith("windows-")
    if windows:
        host = app / "BlockPost.Gateway.exe"
        if subprocess.check_output([host, "--version"], text=True).strip() != pack["RELEASE_VERSION"]:
            raise ValueError(f"Incorrect packaged Gateway version: {target}")
    native = tested_helper.parent
    ctest = native / "ctest.xml"
    pack["verify_ctest"](ctest.read_bytes(), target)
    with tempfile.TemporaryDirectory(prefix="blockpost-linux-release-", dir=output.parent) as temp:
        build = Path(temp)
        app_directory = target.replace("windows-", "win-") + "-app" if windows else "unix-app"
        shutil.copytree(app, build / app_directory)
        helper = build / "quic" / pack["TARGETS"][target].helper
        helper.parent.mkdir()
        shutil.copyfile(tested_helper, helper)
        shutil.copyfile(ctest, helper.with_name(helper.name + ".ctest.xml"))
        receipt = {
            "target": target,
            "sourceRevision": revision,
            "helperSha256": sha(tested_helper),
            "managedSha256": {name: sha(app / name) for name in pack["MANAGED_ASSEMBLIES"]},
            "helperVersion": subprocess.check_output([tested_helper, "--version"], text=True),
            "opensslProvenance": json.loads((native / "blockpost-openssl-provenance.json").read_bytes()),
            "ctestSha256": sha(ctest),
        }
        receipt_file = helper.with_name(helper.name + ".verification.json")
        receipt_file.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
        pack["package"](pack["RELEASE_VERSION"], build, output, target)
        shutil.copyfile(ctest, output / "ctest.xml")
        shutil.copyfile(receipt_file, output / "native-verification.json")


if __name__ == "__main__":
    main()
