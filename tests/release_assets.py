"""Build the standalone ZIP and test the exact release files."""
from pathlib import Path
import hashlib
import subprocess
import sys
import tarfile
import tempfile
import venv
import zipfile


def main():
    dist = Path("dist").resolve()
    source, = dist.glob("codemedic-*.tar.gz")
    wheel, = dist.glob("codemedic-*.whl")
    bundle = dist / "CodeMedic-source.zip"
    with tempfile.TemporaryDirectory(prefix="codemedic-release-") as folder:
        work = Path(folder)
        with tarfile.open(source) as archive:
            archive.extractall(work, filter="data")
        unpacked, = work.glob("codemedic-*")
        with zipfile.ZipFile(bundle, "w", zipfile.ZIP_DEFLATED) as archive:
            for file in sorted(unpacked.rglob("*")):
                relative = file.relative_to(unpacked)
                if (file.is_file() and file.name not in {"PKG-INFO", "setup.cfg"}
                        and not any(part.endswith(".egg-info") for part in relative.parts)):
                    archive.write(file, "CodeMedic/" + relative.as_posix())
        with zipfile.ZipFile(bundle) as archive:
            assert archive.testzip() is None
            archive.extractall(work / "zip")
        workspace = work / "zip" / "CodeMedic"
        subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-q"],
                       cwd=workspace, check=True)
        env = work / "venv"
        venv.EnvBuilder(with_pip=True).create(env)
        python = env / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
        subprocess.run([str(python), "-m", "pip", "install", "--no-deps", str(wheel)],
                       cwd=work, check=True)
        subprocess.run([str(python), "-m", "codemedic", "demo", "capacity"],
                       cwd=work, check=True, stdout=subprocess.DEVNULL)
        subprocess.run([str(python), "-m", "codemedic", "build-demo", str(work / "site")],
                       cwd=work, check=True)
        assert (work / "site/index.html").is_file()
    hashes = {file.name: hashlib.sha256(file.read_bytes()).hexdigest()
              for file in (bundle, wheel, source)}
    (dist / "SHA256SUMS.txt").write_text(
        "".join(f"{digest}  {name}\n" for name, digest in hashes.items()), encoding="ascii"
    )
    print("Standalone ZIP, source distribution and installed wheel verified")


if __name__ == "__main__":
    main()
