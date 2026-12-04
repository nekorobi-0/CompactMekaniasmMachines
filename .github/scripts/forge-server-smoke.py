import argparse
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
from tempfile import TemporaryDirectory
import time


def download(url, destination):
    subprocess.run(
        ["curl", "--fail", "--silent", "--show-error", "--location",
         "--retry", "3", "--connect-timeout", "15", url, "--output", destination],
        check=True,
        timeout=120,
    )


def install_forge(forge, server):
    installer = f"forge-{forge}-installer.jar"
    forge_maven = "https://maven.minecraftforge.net/net/minecraftforge/forge"
    download(f"{forge_maven}/{forge}/{installer}", server / installer)
    log_path = server / "installer.log"
    try:
        with log_path.open("w") as log:
            subprocess.run(
                ["java", "-jar", installer, "--installServer"],
                cwd=server, stdout=log, stderr=subprocess.STDOUT,
                check=True, timeout=300,
            )
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        print(log_path.read_text(errors="replace")[-12000:], flush=True)
        raise
    if not (server / "run.sh").is_file():
        raise RuntimeError("Forge installer did not generate run.sh")


def verify_startup(server):
    (server / "eula.txt").write_text("eula=true\n")
    (server / "server.properties").write_text(
        "server-ip=127.0.0.1\nserver-port=0\nview-distance=3\nsimulation-distance=3\n"
    )
    (server / "user_jvm_args.txt").write_text("-Xms512M\n-Xmx2G\n")
    log_path = server / "startup.log"
    with log_path.open("w") as log, subprocess.Popen(
        ["bash", "run.sh", "nogui"], cwd=server, stdin=subprocess.PIPE,
        stdout=log, stderr=subprocess.STDOUT, start_new_session=True,
    ) as process:
        try:
            deadline = time.monotonic() + 240
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    raise RuntimeError(f"Forge exited before startup with code {process.returncode}")
                ready = re.search(
                    r'\[Server thread/INFO\].*Done \([\d.]+s\)! For help, type "help"',
                    log_path.read_text(errors="replace"),
                )
                if ready:
                    print(ready.group(), flush=True)
                    process.communicate(input=b"stop\n", timeout=45)
                    if process.returncode != 0:
                        raise RuntimeError(f"Forge shutdown failed with code {process.returncode}")
                    return
                time.sleep(1)
            raise TimeoutError("Forge did not finish startup within 240 seconds")
        except Exception:
            print(log_path.read_text(errors="replace")[-24000:], flush=True)
            raise
        finally:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGKILL)


def main(mod_jar, with_cc_tweaked):
    properties = dict(
        line.split("=", 1)
        for line in Path("gradle.properties").read_text().splitlines()
        if "=" in line and not line.lstrip().startswith("#")
    )
    minecraft = properties["minecraft_version"]
    forge = f'{minecraft}-{properties["forge_version"]}'
    mekanism = f'{minecraft}-{properties["mekanism_version"]}'
    mekanism_maven = f"https://modmaven.dev/mekanism/Mekanism/{mekanism}"
    subprocess.run(["java", "-version"], check=True)
    with TemporaryDirectory(prefix="compact-mekanism-forge-") as directory:
        server = Path(directory)
        install_forge(forge, server)
        mods = server / "mods"
        mods.mkdir()
        shutil.copy(mod_jar, mods)
        for name in (f"Mekanism-{mekanism}.jar", f"Mekanism-{mekanism}-generators.jar"):
            download(f"{mekanism_maven}/{name}", mods / name)
        if with_cc_tweaked:
            cc_module = f"cc-tweaked-{minecraft}-forge"
            cc_version = "1.117.1"
            cc_jar = f"{cc_module}-{cc_version}.jar"
            download(
                f"https://maven.squiddev.cc/cc/tweaked/{cc_module}/{cc_version}/{cc_jar}",
                mods / cc_jar,
            )
        print("Installed mods:", ", ".join(sorted(jar.name for jar in mods.glob("*.jar"))), flush=True)
        verify_startup(server)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mod_jar", type=Path)
    parser.add_argument("--cc-tweaked", action=argparse.BooleanOptionalAction, required=True)
    args = parser.parse_args()
    main(args.mod_jar, args.cc_tweaked)
