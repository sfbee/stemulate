"""Build the portable, unsigned macOS GUI app bundle and ZIP (stdlib only)."""
import argparse
import hashlib
from pathlib import Path
import plistlib
import shutil
import zipfile

VERSION="0.1.11"
PRIOR="0.1.10"
HERE=Path(__file__).resolve().parent
REPO=HERE.parent.parent

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--wheel",type=Path,required=True)
    parser.add_argument("--previous-wheel",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    assert args.wheel.name==f"stemulate-{VERSION}-py3-none-any.whl"
    assert args.previous_wheel.name==f"stemulate-{PRIOR}-py3-none-any.whl"
    args.output.mkdir(parents=True,exist_ok=True)
    folder=args.output/f"Stemulate Setup {VERSION}"
    # Do not overwrite an existing build tree or user files.
    folder.mkdir()
    app=folder/"Install Stemulate.app"
    contents=app/"Contents";mac=contents/"MacOS";res=contents/"Resources"
    mac.mkdir(parents=True);res.mkdir()
    plist={"CFBundleExecutable":"StemulateSetup","CFBundleIdentifier":"org.stemulate.setup",
           "CFBundleName":"Stemulate Setup","CFBundleDisplayName":"Stemulate Setup",
           "CFBundlePackageType":"APPL","CFBundleShortVersionString":VERSION,
           "CFBundleVersion":"12","CFBundleIconFile":"setup.icns","LSMinimumSystemVersion":"12.0",
           "NSHighResolutionCapable":True}
    (contents/"Info.plist").write_bytes(plistlib.dumps(plist))
    for src,dst in (("launcher",mac/"StemulateSetup"),("setup.js",res/"setup.js"),
                    ("run-setup.sh",res/"run-setup.sh"),("homebrew-bootstrap.command",res/"homebrew-bootstrap.command"),
                    ("setup.icns",res/"setup.icns"),("recovery.sh",res/"recovery.sh"),
                    ("stop-workers.sh",res/"stop-workers.sh"),("process-targets.awk",res/"process-targets.awk")):
        shutil.copy2(HERE/src,dst)
    (mac/"StemulateSetup").chmod(0o755)
    for name in ("run-setup.sh","homebrew-bootstrap.command"):
        (res/name).chmod(0o755)
    for wheel in (args.wheel,args.previous_wheel):shutil.copy2(wheel,res/wheel.name)
    payload=res/"Stemulate-payload.zip"
    with zipfile.ZipFile(payload,"w",zipfile.ZIP_DEFLATED) as archive:
        archive.write(args.wheel,"Stemulate/"+args.wheel.name)
        req=REPO/"docs/requirements-macos-arm64.txt"
        archive.write(req,"Stemulate/"+req.name)
    for name in ("install-engine.sh","update-engine.sh"):
        script=(HERE/name).read_text().replace("@PAYLOAD_SHA256@",digest(payload)).replace(
            "@CURRENT_SHA256@",digest(args.wheel)).replace("@PREVIOUS_SHA256@",digest(args.previous_wheel))
        assert "@PAYLOAD_SHA256@" not in script and "@CURRENT_SHA256@" not in script
        (res/name).write_text(script);(res/name).chmod(0o755)
    fallback=folder/"Terminal fallback.command"
    fallback.write_text("""#!/bin/bash
set -eu
HERE="$(cd "$(dirname "$0")" && pwd -P)"
RES="$HERE/Install Stemulate.app/Contents/Resources"
printf 'Choose [g] graphical setup, [i] full Terminal install/repair, [u] quick Terminal update from 0.1.10, [f] force clean repair: '
read -r choice
case "$choice" in
 g|G) exec "$HERE/Install Stemulate.app/Contents/MacOS/StemulateSetup";;
 i|I) exec /bin/bash "$RES/install-engine.sh";;
 u|U) exec /bin/bash "$RES/update-engine.sh";;
 f|F) printf 'Force repair stops existing Stemulate jobs and discards unfinished work. Continue? [y/N] '
      read -r answer
      case "$answer" in y|Y) exec /bin/bash "$RES/install-engine.sh" --force;; *) echo "No changes made.";; esac;;
 *) echo "No changes made.";;
esac
""")
    fallback.chmod(0o755)
    shutil.copy2(HERE/"INSTALL.txt",folder/"README.txt")
    archive=args.output/f"Stemulate-{VERSION}-macOS-GUI-Installer.zip"
    if archive.exists():raise FileExistsError(archive)
    with zipfile.ZipFile(archive,"w",zipfile.ZIP_DEFLATED) as z:
        for path in sorted(folder.rglob("*")):
            z.write(path,path.relative_to(args.output))
    with zipfile.ZipFile(archive) as z:assert z.testzip() is None
    print(archive)

if __name__=="__main__":main()
