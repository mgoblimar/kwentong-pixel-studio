"""Write cloud-init.yaml from firstboot.sh, kp-setup.sh and kp-backup.sh, so the file pasted
into Azure's Custom data box holds all three. Run after changing either: python deploy/azure/build.py"""

from pathlib import Path

HERE = Path(__file__).parent
HEAD = """#cloud-config
# Kwentong Pixel Studio VM (Ubuntu 24.04). Paste this whole file into the Azure portal:
# Create a virtual machine > Advanced > Custom data. Steps: docs/azure.md in the studio repo.
# Made by deploy/azure/build.py; edit the .sh files, not this one.
"""


def block(text: str, indent: str = "      ") -> str:
    return "\n".join(indent + line if line else "" for line in text.rstrip("\n").split("\n"))


def build(branch: str = "main") -> str:
    files = [("/etc/kpstudio-vm.env", "0644", f"# Studio branch the VM clones on first boot\nKP_STUDIO_BRANCH={branch}\n"),
             ("/usr/local/sbin/kp-firstboot", "0755", (HERE / "firstboot.sh").read_text()),
             ("/usr/local/bin/kp-setup", "0755", (HERE / "kp-setup.sh").read_text()),
             ("/usr/local/bin/kp-backup", "0755", (HERE / "kp-backup.sh").read_text())]
    out = [HEAD, "write_files:"]
    for path, mode, text in files:
        out += [f"  - path: {path}", f"    permissions: '{mode}'", "    content: |", block(text)]
    out += ["runcmd:", "  - [/usr/local/sbin/kp-firstboot]", ""]
    return "\n".join(out)


if __name__ == "__main__":
    (HERE / "cloud-init.yaml").write_text(build(), encoding="utf-8", newline="\n")
    print("wrote", HERE / "cloud-init.yaml")
